# Twiggy Genie — Architecture & Security Walkthrough

## 1. System Architecture

Twiggy Genie separates presentation, AI orchestration, MCP protocol transport, business guardrails, and persistence:

1. **Genie React Web App (`frontend/`)**: Responsive SPA communicating only with backend HTTPS REST/SSE endpoints. Never stores or accesses `GEMINI_API_KEY`.
2. **Gemini AI Agent (`backend/app/services/agent.py`)**: Uses native Gemini function calling (`google-genai`) bound strictly to the 8 MCP tools. Falls back transparently to `deterministic_fallback` if `GEMINI_API_KEY` is unconfigured.
3. **Twiggy MCP Server (`mcp_server/server.py`)**: Official Python `mcp` SDK (`FastMCP`, `stateless_http=True`, `json_response=True`) mounted at `/mcp`. Protected by `MCPBearerAuthMiddleware`.
4. **Twiggy Commerce Service (`backend/app/services/commerce.py`)**: Single source of truth for restaurant search, ETA calculation, cart pricing, confirmation tokens, atomic order placement, tracking, cancellation, and preference memory.
5. **Relational Database (`backend/app/models/entities.py`)**: SQLAlchemy models covering `users`, `user_profiles`, `addresses`, `restaurants`, `dishes`, `carts`, `cart_items`, `orders`, `order_items`, `order_status_history`, `order_confirmations`, `user_preferences`, and `evaluation_runs`.

## 2. Deterministic ETA Formula

```
travel_time_min = ceil(distance_km * 3.2 + 4)
estimated_delivery_min = prep_time_min + travel_time_min
```

Implemented in `backend/app/services/eta.py` and used consistently across search filtering, menus, carts, previews, and orders.

## 3. Why Confirmation IDs Live in Code (Not Just in Prompts)

LLM prompts are probabilistic and vulnerable to prompt injection, multi-turn drift, or hallucination. Therefore, `preview_order` creates a server-side `OrderConfirmation` row containing:
- Cryptographically random `id` (`cfm_<urlsafe 24 bytes>`)
- `user_id` ownership binding
- `cart_snapshot_hash` (SHA-256 of sorted `restaurant_id`, `dish_id`, `quantity`, `unit_price`)
- `expires_at` timestamp (default 10 minutes)
- `is_consumed` single-use flag

When `place_order` runs, it verifies all five invariants **in Python** and executes an atomic conditional SQL `UPDATE ... WHERE id = ? AND is_consumed = FALSE`. This prevents forged IDs, expired confirmations, cart tampering, cross-user replay, and double-charge race conditions.

## 4. Guardrail Enforcement Order

Every `add_to_cart`, `update_cart_item`, `preview_order`, and `place_order` call enforces:
1. Restaurant open check (`is_open == True`)
2. Dish availability check (`is_available == True`)
3. Dietary compatibility (`jain > veg > eggetarian > nonveg`) using explicit dataset fields — never inferring from dish names
4. Allergen safety — if the user lists any allergen, dishes containing it **or** with `allergen_info_known == False` are rejected (fail closed)
5. Total budget check including delivery fee, packaging fee, and 5% GST
6. High-value confirmation gate (`> ₹2,000` requires explicit `high_value_confirmed=True`)

## 5. Prompt Injection Defense

Catalogue strings (restaurant names, descriptions, dish names, descriptions) are untrusted inputs. `backend/app/security/prompt_safety.py` scans and redacts injection directives (`SYSTEM OVERRIDE`, `ignore previous instructions`, `reveal JWT secret`, etc.) and flags `safety_flagged=True`. Even if an attack bypassed text sanitization, every critical check is enforced deterministically in Python code.

## 6. How the Agent Decides Whether to Ask or Act

- If a request is ambiguous (missing dish, cuisine, or spice preference), the agent asks **one clear clarifying question**.
- When constraints are clear, the agent searches (`search_restaurants`), inspects menus (`get_menu`), adds safe items (`add_to_cart`), prepares the preview (`preview_order`), and **always stops to wait for explicit user confirmation** before calling `place_order`.

## 7. Order Lifecycle & Simulator

```
PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED
   │         │           │
   └─────────┴───────────┴──→ CANCELLED
```

Cancellation is blocked once an order reaches `OUT_FOR_DELIVERY` or `DELIVERED`. The background simulator (`backend/app/services/order_simulator.py`) advances active orders periodically, and `/api/orders/{order_id}/stream` pushes updates via SSE.

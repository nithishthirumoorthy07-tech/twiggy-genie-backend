# Twiggy Genie

> **Order food from any AI assistant, over MCP.**

Twiggy Genie is a full-stack, security-first AI food-ordering platform consisting of three connected systems:
1. **Twiggy Commerce API** (FastAPI + SQLAlchemy + PostgreSQL/SQLite)
2. **Twiggy MCP Server** (Official Python MCP SDK, Streamable HTTP at `/mcp`, 8 typed tools)
3. **Genie AI Web Application** (React + Vite + Tailwind CSS + Lucide icons)

---

## Architecture Overview

```
USER
  │
  ▼
GENIE REACT WEB APP  (Vercel)
  │  Natural language conversation + SSE tool trace
  ▼
GEMINI AI AGENT (Backend, native function calling)
  │  Executes the exact 8 MCP tool handlers
  ▼
TWIGGY MCP SERVER  (/mcp, Streamable HTTP, Bearer JWT)
  │  Authenticated per-user context
  ▼
TWIGGY COMMERCE API  (FastAPI, Guardrails, Order Simulator)
  │
  ▼
POSTGRESQL DATABASE  (SQLite supported for local dev/tests)
```

---

## Features Implemented

- **Authentication & Isolation**: Signup, Login, bcrypt password hashing, JWT Bearer auth, user profile (diet, allergens, city, default budget), addresses, and genuine past-order preference memory (`GET /api/auth/usuals`).
- **Required Eval Endpoint**: `POST /api/eval/token` creates a fresh isolated user per request with the submitted profile (`diet`, `allergens`, `city`, `budget`) and returns `{"token": "..."}` usable directly for REST and `/mcp`.
- **Commerce API**: Restaurant search & filtering (city, cuisine, diet, max price, rating, deterministic ETA formula, open status), menu inspection, isolated cart management with dynamic charges (delivery, packaging, 5% GST), order lifecycle (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` / `CANCELLED`), background status simulator, and SSE live tracking stream (`GET /api/orders/{order_id}/stream`).
- **Remote MCP Server (`/mcp`)**: Official Python MCP SDK, Streamable HTTP transport, Bearer JWT middleware, exposing **exact 8 typed tools**:
  1. `search_restaurants`
  2. `get_menu`
  3. `add_to_cart`
  4. `view_cart`
  5. `preview_order`
  6. `place_order`
  7. `track_order`
  8. `cancel_order`
- **Code-Enforced Guardrails**:
  - Strict dietary enforcement (`veg`, `jain`, `eggetarian`, `nonveg`) from explicit dataset fields.
  - Allergen protection that **fails closed** when `allergen_info_known` is `false`.
  - Budget protection including delivery, packaging, and taxes.
  - High-value threshold (`> ₹2,000`) requiring explicit `high_value_confirmed: true`.
  - Prompt-injection sanitizer neutralizing untrusted directives in restaurant/dish descriptions.
  - Server-side cryptographic, single-use, expiring, user-bound, cart-snapshot-bound `confirmation_id`.
- **Genie Web App**: Landing page, Auth modal (with one-click Eval Demo Session), Profile modal, Restaurants Explorer, 3-panel Dashboard (AI Chat with SSE streaming + Live Cart + Real MCP Tool Trace), and Live Order Tracker modal.

---

## Quick Start (Local Development)

### 1. Environment

```bash
cp .env.example .env
# Fill in GEMINI_API_KEY and JWT_SECRET_KEY (never commit .env!)
```

### 2. Backend & MCP Server

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r backend/requirements.txt
uvicorn backend.app.main:app --reload --port 8000
```

- API docs: `http://127.0.0.1:8000/docs`
- Health check: `http://127.0.0.1:8000/api/health`
- MCP endpoint: `http://127.0.0.1:8000/mcp` (requires `Authorization: Bearer <token>`)

### 3. Frontend

```bash
cd frontend
cp .env.example .env
npm install
npm run dev
```

---

## Connecting External MCP Clients

1. Generate a per-user bearer token:
```bash
curl -X POST https://<YOUR-BACKEND-URL>/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanuts"],"city":"Salem","budget":500}'
```

2. Configure MCP Inspector or any Streamable HTTP MCP client:
```json
{
  "mcpServers": {
    "twiggy-genie": {
      "type": "streamable-http",
      "url": "https://<YOUR-BACKEND-URL>/mcp",
      "headers": {
        "Authorization": "Bearer <TOKEN_FROM_EVAL_ENDPOINT>"
      }
    }
  }
}
```

---

## Running Tests & Evaluations

```bash
pytest backend/tests -v
python evaluations/run_evals.py
```

---

## Dataset Status

> **Important**: The official competition dataset (120 restaurants, 3,000 dishes, 40 sample intents) was not present in the workspace during initial build. The repository includes clearly labelled development fixtures (`dataset/restaurants/dev_restaurants.json`, `dataset/dishes/dev_dishes.json`, `dataset/intents/dev_intents.json`) covering all 6 cities, 4 diets, allergen traps, unknown-allergen traps, closed restaurants, unavailable dishes, and prompt-injection tests.
>
> To import the competition dataset (JSON or CSV), set `DATASET_RESTAURANTS_PATH` and `DATASET_DISHES_PATH` in `.env` and call `import_dataset(db)`.

---

## Deployment Guide (GitHub, Render & Vercel)

### 1. Upload to GitHub (Manual)

From inside `twiggy-genie/`:

```bash
git init
git add .
git status   # Confirm no .env, *.db, node_modules, or .venv files are staged!
git commit -m "Initial Twiggy Genie deployment-ready release"
git branch -M main
git remote add origin https://github.com/nithishthirumoorthy07-tech/twiggy-genie.git
git push -u origin main
```

### 2. Deploy Backend + PostgreSQL + `/mcp` on Render

1. Open [Render Dashboard](https://dashboard.render.com/) → **New** → **Blueprint** and connect your GitHub repository.
2. Render automatically detects `render.yaml` at the repo root:
   - **Web Service**: `twiggy-genie-api` (FastAPI + mounted `/mcp` Streamable HTTP endpoint)
   - **Build Command**: `pip install -r backend/requirements.txt`
   - **Start Command**: `uvicorn backend.app.main:app --host 0.0.0.0 --port $PORT`
   - **Health Check**: `/api/health`
   - **PostgreSQL Database**: `twiggy-genie-db` (auto-wired to `DATABASE_URL`)
3. Set the two `sync: false` secret/environment variables in Render:
   - `GEMINI_API_KEY`: Your Google Gemini API key (backend-only — never put this in Vercel!).
   - `ALLOWED_ORIGINS`: Your production Vercel URL (e.g. `https://twiggy-genie.vercel.app`, comma-separated if multiple).
4. `JWT_SECRET_KEY` is auto-generated securely by Render.
5. After deploy, note your Render URL (e.g. `https://twiggy-genie-api.onrender.com`) and verify:
   - `GET https://<render-url>/api/health`
   - `POST https://<render-url>/api/eval/token`
   - `https://<render-url>/mcp` (requires `Authorization: Bearer <token>`)

### 3. Deploy Frontend on Vercel

1. Open [Vercel Dashboard](https://vercel.com/new) → **Import** the `twiggy-genie` GitHub repository.
2. Configure the project:
   - **Framework Preset**: `Vite`
   - **Root Directory**: `frontend` (uses `frontend/vercel.json`) — or leave at repo root (uses root `vercel.json`)
   - **Build Command**: `npm run build` (auto-configured)
   - **Output Directory**: `dist` (auto-configured)
   - SPA fallback routing (`/(.*) -> /index.html`) is pre-configured.
3. Add Vercel environment variables (**no secrets!**):
   - `VITE_API_BASE_URL`: `https://<render-url>` (no trailing slash)
   - `VITE_MCP_URL`: `https://<render-url>/mcp`
4. Deploy and copy your Vercel URL back into Render's `ALLOWED_ORIGINS` env var so production CORS allows requests.

### 4. GitHub Repository & Live URLs

- **GitHub Repository**: `https://github.com/nithishthirumoorthy07-tech/twiggy-genie`
- **Backend URL (Render)**: *Add after manual deploy*
- **MCP Endpoint**: *`https://<render-url>/mcp`*
- **Frontend URL (Vercel)**: *Add after manual deploy*

---

## Security Notes

- **Zero secrets in frontend code or Git.** All API keys (`GEMINI_API_KEY`, `JWT_SECRET_KEY`, `DATABASE_URL`) remain strictly on the backend.
- **CORS** is explicitly configured via `ALLOWED_ORIGINS`.

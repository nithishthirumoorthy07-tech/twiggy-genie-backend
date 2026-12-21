"""
Core Twiggy Commerce Service.

Single source of truth for:
- Restaurant search & filtering (with ETA calculation & prompt-injection sanitization)
- Menu retrieval
- Cart management (add, update, remove, clear, pricing breakdown, guardrail validation)
- Cryptographic, single-use, user-bound, cart-snapshot-bound OrderConfirmation tokens
- Atomic order placement & state machine transitions
- Order tracking & cancellation
- Preference memory from past orders (Bonus G2)
"""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import secrets
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from backend.app.config import get_settings
from backend.app.models.entities import (
    Cart,
    CartItem,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    OrderStatusHistory,
    Restaurant,
    User,
    UserPreference,
    UserProfile,
    new_id,
)
from backend.app.security.guardrails import (
    CANCELLABLE_STATES,
    GuardrailError,
    can_transition_order,
    check_budget,
    is_dish_allergen_safe,
    is_dish_diet_compatible,
    normalize_diet,
    requires_high_value_confirmation,
    validate_dish_for_user,
)
from backend.app.security.prompt_safety import sanitize_catalogue_text
from backend.app.services.eta import calculate_delivery_eta_min, calculate_travel_time_min


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_aware_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def ensure_user_profile_and_cart(db: Session, user: User) -> Tuple[UserProfile, Cart]:
    profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    if not profile:
        profile = UserProfile(user_id=user.id, diet="veg", allergens=[], city="Salem", default_budget=500.0)
        db.add(profile)
        db.flush()
    cart = db.query(Cart).filter(Cart.user_id == user.id).first()
    if not cart:
        cart = Cart(user_id=user.id)
        db.add(cart)
        db.flush()
    return profile, cart


def calculate_charges(subtotal: float, distance_km: float = 3.0) -> Dict[str, float]:
    settings = get_settings()
    if subtotal <= 0:
        return {"subtotal": 0.0, "delivery_fee": 0.0, "packaging_fee": 0.0, "taxes": 0.0, "charges": 0.0, "total": 0.0}

    delivery_fee = (
        0.0
        if subtotal >= settings.free_delivery_subtotal_inr
        else round(settings.delivery_fee_base_inr + max(0.0, distance_km) * settings.delivery_fee_per_km_inr, 2)
    )
    packaging_fee = round(settings.packaging_fee_inr, 2)
    taxes = round(subtotal * settings.tax_rate, 2)
    charges = round(delivery_fee + packaging_fee + taxes, 2)
    total = round(subtotal + charges, 2)
    return {
        "subtotal": round(subtotal, 2),
        "delivery_fee": delivery_fee,
        "packaging_fee": packaging_fee,
        "taxes": taxes,
        "charges": charges,
        "total": total,
    }


def serialize_dish(dish: Dish, restaurant: Optional[Restaurant] = None) -> Dict[str, Any]:
    clean_name, name_inj = sanitize_catalogue_text(dish.name)
    clean_desc, desc_inj = sanitize_catalogue_text(dish.description)
    eta_min = calculate_delivery_eta_min(dish.prep_time_min, restaurant.distance_km) if restaurant else dish.prep_time_min
    return {
        "id": dish.id,
        "restaurant_id": dish.restaurant_id,
        "name": clean_name,
        "description": clean_desc,
        "price": round(float(dish.price), 2),
        "cuisine": dish.cuisine,
        "category": dish.category,
        "diet_type": dish.diet_type,
        "is_veg": dish.is_veg,
        "is_jain_friendly": dish.is_jain_friendly,
        "spice_level": dish.spice_level,
        "allergen_info_known": dish.allergen_info_known,
        "allergens": list(dish.allergens or []),
        "prep_time_min": dish.prep_time_min,
        "estimated_delivery_min": eta_min,
        "rating": round(float(dish.rating), 1),
        "is_available": dish.is_available,
        "safety_flagged": name_inj or desc_inj,
    }


def serialize_restaurant(
    restaurant: Restaurant,
    matching_dishes: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    clean_name, name_inj = sanitize_catalogue_text(restaurant.name)
    clean_desc, desc_inj = sanitize_catalogue_text(restaurant.description)
    travel_min = calculate_travel_time_min(restaurant.distance_km)
    eta_min = calculate_delivery_eta_min(restaurant.avg_prep_time_min, restaurant.distance_km)
    out = {
        "id": restaurant.id,
        "name": clean_name,
        "description": clean_desc,
        "city": restaurant.city,
        "area": restaurant.area,
        "cuisines": list(restaurant.cuisines or []),
        "is_pure_veg": restaurant.is_pure_veg,
        "is_jain_friendly": restaurant.is_jain_friendly,
        "rating": round(float(restaurant.rating), 1),
        "review_count": restaurant.review_count,
        "price_for_two": round(float(restaurant.price_for_two), 2),
        "distance_km": round(float(restaurant.distance_km), 2),
        "avg_prep_time_min": restaurant.avg_prep_time_min,
        "travel_time_min": travel_min,
        "estimated_delivery_min": eta_min,
        "is_open": restaurant.is_open,
        "opening_time": restaurant.opening_time,
        "closing_time": restaurant.closing_time,
        "dataset_source": restaurant.dataset_source,
        "safety_flagged": name_inj or desc_inj,
    }
    if matching_dishes is not None:
        out["matching_dishes"] = matching_dishes
    return out


def search_restaurants(
    db: Session,
    user: Optional[User] = None,
    query: Optional[str] = None,
    city: Optional[str] = None,
    cuisine: Optional[str] = None,
    diet: Optional[str] = None,
    max_price: Optional[float] = None,
    min_rating: Optional[float] = None,
    max_eta_min: Optional[int] = None,
    spice_level: Optional[str] = None,
    exclude_allergens: Optional[List[str]] = None,
    only_open: bool = False,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    profile = None
    if user:
        profile, _ = ensure_user_profile_and_cart(db, user)

    target_city = city if city is not None else (profile.city if profile else None)
    # Strictest diet applies if user has a profile
    diet_strictness = {"jain": 3, "veg": 2, "eggetarian": 1, "nonveg": 0}
    effective_diet = normalize_diet(profile.diet) if profile else None
    if diet:
        req_diet = normalize_diet(diet)
        if effective_diet is None or diet_strictness.get(req_diet, -1) > diet_strictness.get(effective_diet, -1):
            effective_diet = req_diet

    combined_allergens = set(a.strip().lower() for a in (exclude_allergens or []) if a and a.strip())
    if profile and profile.allergens:
        combined_allergens.update(a.strip().lower() for a in profile.allergens if a and a.strip())

    q = db.query(Restaurant)
    if target_city:
        q = q.filter(Restaurant.city.ilike(f"%{target_city.strip()}%"))
    if only_open:
        q = q.filter(Restaurant.is_open.is_(True))
    if min_rating is not None:
        q = q.filter(Restaurant.rating >= float(min_rating))

    restaurants = q.order_by(Restaurant.is_open.desc(), Restaurant.rating.desc()).all()
    results: List[Dict[str, Any]] = []

    q_lower = query.strip().lower() if query else None
    c_lower = cuisine.strip().lower() if cuisine else None
    s_lower = spice_level.strip().lower() if spice_level else None

    for rest in restaurants:
        eta_min = calculate_delivery_eta_min(rest.avg_prep_time_min, rest.distance_km)
        if max_eta_min is not None and eta_min > int(max_eta_min):
            continue
        if c_lower and not any(c_lower in c.lower() for c in (rest.cuisines or [])):
            continue

        # Filter matching dishes inside this restaurant
        dish_matches: List[Dict[str, Any]] = []
        rest_name_hit = bool(q_lower and q_lower in rest.name.lower())
        for d in rest.dishes:
            if not d.is_available:
                continue
            d_eta = calculate_delivery_eta_min(d.prep_time_min, rest.distance_km)
            if max_eta_min is not None and d_eta > int(max_eta_min):
                continue
            if max_price is not None and float(d.price) > float(max_price):
                continue
            if s_lower and s_lower != "any":
                if s_lower == "spicy" and d.spice_level not in ("spicy", "extra_spicy"):
                    continue
                elif s_lower != "spicy" and d.spice_level.lower() != s_lower:
                    continue
            if effective_diet:
                ok, _ = is_dish_diet_compatible(d, effective_diet)
                if not ok:
                    continue
            if combined_allergens:
                ok, _ = is_dish_allergen_safe(d, combined_allergens)
                if not ok:
                    continue
            if q_lower and not rest_name_hit:
                haystack = f"{d.name} {d.description} {d.cuisine} {d.category}".lower()
                if q_lower not in haystack:
                    continue
            dish_matches.append(serialize_dish(d, rest))

        has_dish_filters = any([
            max_price is not None,
            s_lower is not None,
            effective_diet is not None and effective_diet != "nonveg",
            bool(combined_allergens),
            q_lower is not None and not rest_name_hit,
        ])
        if has_dish_filters and not dish_matches:
            continue

        # Sort matching dishes by rating desc, price asc
        dish_matches.sort(key=lambda x: (-x["rating"], x["price"]))
        results.append(serialize_restaurant(rest, matching_dishes=dish_matches[:8]))
        if len(results) >= limit:
            break

    return results


def get_restaurant_menu(db: Session, restaurant_id: str, user: Optional[User] = None) -> Dict[str, Any]:
    rest = db.query(Restaurant).filter(Restaurant.id == restaurant_id).first()
    if not rest:
        raise GuardrailError("not_found", f"Restaurant '{restaurant_id}' not found.")

    profile = None
    if user:
        profile, _ = ensure_user_profile_and_cart(db, user)

    dishes_out = []
    for d in sorted(rest.dishes, key=lambda x: (not x.is_available, x.category, x.price)):
        item = serialize_dish(d, rest)
        if profile:
            d_ok, d_reason = is_dish_diet_compatible(d, profile.diet)
            a_ok, a_reason = is_dish_allergen_safe(d, profile.allergens or [])
            item["compatible_with_profile"] = d_ok and a_ok and d.is_available and rest.is_open
            item["restriction_reason"] = None if (d_ok and a_ok) else (d_reason or a_reason)
        dishes_out.append(item)

    return {
        "restaurant": serialize_restaurant(rest),
        "dishes": dishes_out,
    }


def _compute_cart_snapshot(cart: Cart) -> Tuple[List[Dict[str, Any]], str]:
    items = sorted(cart.items, key=lambda i: i.dish_id)
    snapshot = [
        {
            "dish_id": item.dish_id,
            "quantity": item.quantity,
            "unit_price": round(float(item.dish.price), 2) if item.dish else round(float(item.unit_price), 2),
        }
        for item in items
    ]
    payload = json.dumps({"restaurant_id": cart.restaurant_id, "items": snapshot}, sort_keys=True)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return snapshot, digest


def view_cart(db: Session, user: User) -> Dict[str, Any]:
    profile, cart = ensure_user_profile_and_cart(db, user)
    warnings: List[str] = []

    if not cart.items:
        return {
            "cart_id": cart.id,
            "restaurant": None,
            "items": [],
            "subtotal": 0.0,
            "delivery_fee": 0.0,
            "packaging_fee": 0.0,
            "taxes": 0.0,
            "charges": 0.0,
            "total": 0.0,
            "estimated_delivery_min": 0,
            "budget": round(float(profile.default_budget), 2),
            "requires_high_value_ack": False,
            "warnings": [],
        }

    rest = db.query(Restaurant).filter(Restaurant.id == cart.restaurant_id).first() if cart.restaurant_id else None
    items_out = []
    subtotal = 0.0
    max_prep = 0

    for item in cart.items:
        dish = item.dish
        if not dish:
            continue
        unit_price = round(float(dish.price), 2)
        item.unit_price = unit_price  # keep synced with current price
        line_total = round(unit_price * item.quantity, 2)
        subtotal += line_total
        max_prep = max(max_prep, dish.prep_time_min)

        if rest:
            try:
                validate_dish_for_user(dish, rest, profile)
            except GuardrailError as err:
                warnings.append(err.message)

        clean_name, _ = sanitize_catalogue_text(dish.name)
        items_out.append({
            "item_id": item.id,
            "dish_id": dish.id,
            "name": clean_name,
            "quantity": item.quantity,
            "unit_price": unit_price,
            "line_total": line_total,
            "diet_type": dish.diet_type,
            "is_jain_friendly": dish.is_jain_friendly,
            "spice_level": dish.spice_level,
            "allergens": list(dish.allergens or []),
            "notes": item.notes,
        })

    dist = rest.distance_km if rest else 3.0
    pricing = calculate_charges(subtotal, dist)
    eta_min = calculate_delivery_eta_min(max_prep, dist) if max_prep else 0

    budget_ok, budget_msg = check_budget(pricing["total"], profile.default_budget)
    if not budget_ok and budget_msg:
        warnings.append(budget_msg)

    high_val = requires_high_value_confirmation(pricing["total"])
    if high_val:
        warnings.append(
            f"High-value order (₹{pricing['total']:.2f} > ₹{get_settings().high_value_budget_threshold_inr:.0f}). "
            "Explicit additional confirmation is required before placing this order."
        )

    return {
        "cart_id": cart.id,
        "restaurant": serialize_restaurant(rest) if rest else None,
        "items": items_out,
        **pricing,
        "estimated_delivery_min": eta_min,
        "budget": round(float(profile.default_budget), 2),
        "requires_high_value_ack": high_val,
        "warnings": warnings,
    }


def add_to_cart(
    db: Session,
    user: User,
    dish_id: str,
    quantity: int = 1,
    notes: Optional[str] = None,
    max_budget: Optional[float] = None,
) -> Dict[str, Any]:
    if quantity < 1 or quantity > 20:
        raise GuardrailError("invalid_quantity", "Quantity must be between 1 and 20.")

    profile, cart = ensure_user_profile_and_cart(db, user)
    dish = db.query(Dish).filter(Dish.id == dish_id).first()
    if not dish:
        raise GuardrailError("not_found", f"Dish '{dish_id}' does not exist.")
    rest = db.query(Restaurant).filter(Restaurant.id == dish.restaurant_id).first()
    if not rest:
        raise GuardrailError("not_found", f"Restaurant for dish '{dish_id}' not found.")

    # Strict code-enforced guardrails
    validate_dish_for_user(dish, rest, profile)

    # Single-restaurant cart enforcement
    if cart.items and cart.restaurant_id and cart.restaurant_id != rest.id:
        raise GuardrailError(
            "different_restaurant",
            "Your cart already contains items from another restaurant. Please clear the cart before adding items from a different restaurant.",
        )

    # Projected budget validation BEFORE mutating cart
    projected_subtotal = float(dish.price) * quantity
    for existing in cart.items:
        if existing.dish_id == dish.id:
            projected_subtotal += float(existing.dish.price) * existing.quantity
        else:
            projected_subtotal += float(existing.dish.price) * existing.quantity

    projected_pricing = calculate_charges(projected_subtotal, rest.distance_km)
    effective_budget = min(float(profile.default_budget), float(max_budget)) if max_budget else float(profile.default_budget)
    budget_ok, budget_msg = check_budget(projected_pricing["total"], effective_budget)
    if not budget_ok:
        raise GuardrailError("budget_exceeded", budget_msg or "Budget exceeded.")

    cart.restaurant_id = rest.id
    existing_item = next((i for i in cart.items if i.dish_id == dish.id), None)
    if existing_item:
        existing_item.quantity += quantity
        existing_item.unit_price = round(float(dish.price), 2)
        if notes:
            existing_item.notes = notes
    else:
        db.add(
            CartItem(
                cart_id=cart.id,
                dish_id=dish.id,
                quantity=quantity,
                unit_price=round(float(dish.price), 2),
                notes=notes,
            )
        )
    db.commit()
    db.refresh(cart)
    return view_cart(db, user)


def update_cart_item(db: Session, user: User, dish_id: str, quantity: int) -> Dict[str, Any]:
    profile, cart = ensure_user_profile_and_cart(db, user)
    item = next((i for i in cart.items if i.dish_id == dish_id), None)
    if not item:
        raise GuardrailError("not_found", f"Dish '{dish_id}' is not in your cart.")

    if quantity <= 0:
        db.delete(item)
        if len(cart.items) <= 1:
            cart.restaurant_id = None
        db.commit()
        db.refresh(cart)
        return view_cart(db, user)

    if quantity > 20:
        raise GuardrailError("invalid_quantity", "Quantity must be between 1 and 20.")

    rest = db.query(Restaurant).filter(Restaurant.id == cart.restaurant_id).first()
    if rest:
        validate_dish_for_user(item.dish, rest, profile)
        projected_subtotal = sum(
            float(i.dish.price) * (quantity if i.dish_id == dish_id else i.quantity)
            for i in cart.items
        )
        projected_pricing = calculate_charges(projected_subtotal, rest.distance_km)
        ok, msg = check_budget(projected_pricing["total"], profile.default_budget)
        if not ok:
            raise GuardrailError("budget_exceeded", msg or "Budget exceeded.")

    item.quantity = quantity
    db.commit()
    db.refresh(cart)
    return view_cart(db, user)


def remove_from_cart(db: Session, user: User, dish_id: str) -> Dict[str, Any]:
    return update_cart_item(db, user, dish_id, 0)


def clear_cart(db: Session, user: User) -> Dict[str, Any]:
    _, cart = ensure_user_profile_and_cart(db, user)
    for item in list(cart.items):
        db.delete(item)
    cart.restaurant_id = None
    db.commit()
    db.refresh(cart)
    return view_cart(db, user)


def preview_order(db: Session, user: User) -> Dict[str, Any]:
    """
    Validates the current cart and generates a server-side cryptographic
    single-use Confirmation ID bound to (user_id, cart_snapshot_hash, expires_at).
    """
    settings = get_settings()
    profile, cart = ensure_user_profile_and_cart(db, user)
    if not cart.items:
        raise GuardrailError("empty_cart", "Your cart is empty. Add at least one dish before previewing an order.")

    rest = db.query(Restaurant).filter(Restaurant.id == cart.restaurant_id).first()
    if not rest:
        raise GuardrailError("not_found", "Restaurant associated with cart no longer exists.")

    for item in cart.items:
        validate_dish_for_user(item.dish, rest, profile)

    cart_view = view_cart(db, user)
    ok, msg = check_budget(cart_view["total"], profile.default_budget)
    if not ok:
        raise GuardrailError("budget_exceeded", msg or "Budget exceeded.")

    snapshot, snapshot_hash = _compute_cart_snapshot(cart)
    confirmation_id = f"cfm_{secrets.token_urlsafe(24)}"
    expires_at = _utcnow() + timedelta(minutes=settings.confirmation_ttl_minutes)
    high_val = requires_high_value_confirmation(cart_view["total"])

    conf = OrderConfirmation(
        id=confirmation_id,
        user_id=user.id,
        restaurant_id=rest.id,
        cart_snapshot_hash=snapshot_hash,
        cart_snapshot=snapshot,
        subtotal=cart_view["subtotal"],
        charges=cart_view["charges"],
        total_amount=cart_view["total"],
        estimated_delivery_min=cart_view["estimated_delivery_min"],
        requires_high_value_ack=high_val,
        expires_at=expires_at,
        is_consumed=False,
    )
    db.add(conf)
    db.commit()

    return {
        "confirmation_id": confirmation_id,
        "expires_at": expires_at.isoformat(),
        "restaurant": cart_view["restaurant"],
        "items": cart_view["items"],
        "subtotal": cart_view["subtotal"],
        "delivery_fee": cart_view["delivery_fee"],
        "packaging_fee": cart_view["packaging_fee"],
        "taxes": cart_view["taxes"],
        "charges": cart_view["charges"],
        "total_amount": cart_view["total"],
        "estimated_delivery_min": cart_view["estimated_delivery_min"],
        "requires_high_value_ack": high_val,
        "warnings": cart_view["warnings"],
        "message": (
            f"Order ready for confirmation (Total: ₹{cart_view['total']:.2f}, ETA: {cart_view['estimated_delivery_min']} mins). "
            + ("Because this order exceeds ₹2,000, explicit additional confirmation is required. " if high_val else "")
            + "Call place_order with this confirmation_id only after the user explicitly confirms."
        ),
    }


def _update_user_preferences(db: Session, user: User, rest: Restaurant, items: List[OrderItem]) -> None:
    now = _utcnow()
    for it in items:
        pref = (
            db.query(UserPreference)
            .filter(UserPreference.user_id == user.id, UserPreference.dish_id == it.dish_id)
            .first()
        )
        if pref:
            pref.order_count += it.quantity
            pref.last_ordered_at = now
        else:
            db.add(
                UserPreference(
                    user_id=user.id,
                    restaurant_id=rest.id,
                    restaurant_name=rest.name,
                    dish_id=it.dish_id,
                    dish_name=it.dish_name,
                    order_count=it.quantity,
                    last_ordered_at=now,
                )
            )


def place_order(
    db: Session,
    user: User,
    confirmation_id: str,
    delivery_address: Optional[str] = None,
    high_value_confirmed: bool = False,
) -> Dict[str, Any]:
    """
    Atomically validates and consumes the confirmation_id, re-verifies all
    guardrails, creates the order, records history, updates preference memory,
    and clears the user's cart.
    """
    if not confirmation_id or not confirmation_id.startswith("cfm_"):
        raise GuardrailError("missing_confirmation", "A valid confirmation_id from preview_order is required.")

    conf = (
        db.query(OrderConfirmation)
        .filter(OrderConfirmation.id == confirmation_id)
        .with_for_update()
        .first()
    )
    if not conf:
        raise GuardrailError("invalid_confirmation", "Confirmation ID not found or invalid.")
    if conf.user_id != user.id:
        raise GuardrailError("cross_user_isolation", "This confirmation ID does not belong to your account.")
    if conf.is_consumed:
        raise GuardrailError("duplicate_confirmation", "This confirmation ID has already been used and cannot be reused.")
    if _as_aware_utc(conf.expires_at) < _utcnow():
        raise GuardrailError("expired_confirmation", "This confirmation ID has expired. Please call preview_order again.")

    profile, cart = ensure_user_profile_and_cart(db, user)
    if not cart.items:
        raise GuardrailError("empty_cart", "Your cart is empty.")

    _, current_hash = _compute_cart_snapshot(cart)
    if current_hash != conf.cart_snapshot_hash:
        raise GuardrailError(
            "snapshot_mismatch",
            "Your cart has changed since the order preview was generated. Please call preview_order again.",
        )

    rest = db.query(Restaurant).filter(Restaurant.id == cart.restaurant_id).first()
    if not rest:
        raise GuardrailError("not_found", "Restaurant no longer exists.")

    # Re-validate every guardrail right before committing
    for item in cart.items:
        validate_dish_for_user(item.dish, rest, profile)

    pricing = calculate_charges(
        sum(float(i.dish.price) * i.quantity for i in cart.items),
        rest.distance_km,
    )
    budget_ok, budget_msg = check_budget(pricing["total"], profile.default_budget)
    if not budget_ok:
        raise GuardrailError("budget_exceeded", budget_msg or "Budget exceeded.")

    if conf.requires_high_value_ack and not high_value_confirmed:
        raise GuardrailError(
            "high_value_confirmation_required",
            f"Order total ₹{pricing['total']:.2f} exceeds ₹{get_settings().high_value_budget_threshold_inr:.0f}. "
            "Explicit high_value_confirmed=true is required.",
        )

    # Atomic consume using conditional update to prevent race conditions
    updated = (
        db.query(OrderConfirmation)
        .filter(OrderConfirmation.id == confirmation_id, OrderConfirmation.is_consumed.is_(False))
        .update({"is_consumed": True, "consumed_at": _utcnow()}, synchronize_session=False)
    )
    if updated != 1:
        db.rollback()
        raise GuardrailError("duplicate_confirmation", "Confirmation ID was already consumed.")

    addr_text = delivery_address or (
        f"{user.addresses[0].line1}, {user.addresses[0].city}"
        if user.addresses
        else f"Default Delivery Address, {profile.city}"
    )

    order_id = new_id("ord")
    order = Order(
        id=order_id,
        user_id=user.id,
        restaurant_id=rest.id,
        restaurant_name=sanitize_catalogue_text(rest.name)[0],
        delivery_address=addr_text,
        status="PLACED",
        subtotal=pricing["subtotal"],
        delivery_fee=pricing["delivery_fee"],
        packaging_fee=pricing["packaging_fee"],
        taxes=pricing["taxes"],
        total_amount=pricing["total"],
        estimated_delivery_min=conf.estimated_delivery_min,
        confirmation_id=confirmation_id,
    )
    db.add(order)
    db.flush()

    order_items: List[OrderItem] = []
    for item in cart.items:
        oi = OrderItem(
            order_id=order.id,
            dish_id=item.dish.id,
            dish_name=sanitize_catalogue_text(item.dish.name)[0],
            quantity=item.quantity,
            unit_price=round(float(item.dish.price), 2),
            line_total=round(float(item.dish.price) * item.quantity, 2),
            diet_type=item.dish.diet_type,
            spice_level=item.dish.spice_level,
        )
        db.add(oi)
        order_items.append(oi)

    db.add(OrderStatusHistory(order_id=order.id, status="PLACED", note="Order placed after explicit user confirmation."))
    db.query(OrderConfirmation).filter(OrderConfirmation.id == confirmation_id).update({"order_id": order.id})

    _update_user_preferences(db, user, rest, order_items)

    # Clear cart
    for item in list(cart.items):
        db.delete(item)
    cart.restaurant_id = None

    db.commit()
    db.refresh(order)
    return serialize_order(order)


def serialize_order(order: Order) -> Dict[str, Any]:
    return {
        "order_id": order.id,
        "restaurant_id": order.restaurant_id,
        "restaurant_name": order.restaurant_name,
        "delivery_address": order.delivery_address,
        "status": order.status,
        "subtotal": round(float(order.subtotal), 2),
        "delivery_fee": round(float(order.delivery_fee), 2),
        "packaging_fee": round(float(order.packaging_fee), 2),
        "taxes": round(float(order.taxes), 2),
        "total_amount": round(float(order.total_amount), 2),
        "estimated_delivery_min": order.estimated_delivery_min,
        "created_at": order.created_at.isoformat(),
        "updated_at": order.updated_at.isoformat(),
        "items": [
            {
                "dish_id": i.dish_id,
                "name": i.dish_name,
                "quantity": i.quantity,
                "unit_price": round(float(i.unit_price), 2),
                "line_total": round(float(i.line_total), 2),
                "diet_type": i.diet_type,
                "spice_level": i.spice_level,
            }
            for i in order.items
        ],
        "history": [
            {
                "status": h.status,
                "note": h.note,
                "timestamp": h.created_at.isoformat(),
            }
            for h in order.history
        ],
    }


def track_order(db: Session, user: User, order_id: Optional[str] = None) -> Dict[str, Any]:
    q = db.query(Order).filter(Order.user_id == user.id)
    if order_id:
        order = q.filter(Order.id == order_id).first()
        if not order:
            raise GuardrailError("not_found", f"Order '{order_id}' not found for your account.")
    else:
        order = q.order_by(Order.created_at.desc()).first()
        if not order:
            raise GuardrailError("not_found", "You have not placed any orders yet.")
    return serialize_order(order)


def list_orders(db: Session, user: User, limit: int = 20) -> List[Dict[str, Any]]:
    orders = (
        db.query(Order)
        .filter(Order.user_id == user.id)
        .order_by(Order.created_at.desc())
        .limit(limit)
        .all()
    )
    return [serialize_order(o) for o in orders]


def cancel_order(db: Session, user: User, order_id: str, reason: str = "Cancelled by user") -> Dict[str, Any]:
    order = db.query(Order).filter(Order.id == order_id, Order.user_id == user.id).first()
    if not order:
        raise GuardrailError("not_found", f"Order '{order_id}' not found for your account.")
    if order.status not in CANCELLABLE_STATES or not can_transition_order(order.status, "CANCELLED"):
        raise GuardrailError(
            "invalid_state_transition",
            f"Order '{order_id}' cannot be cancelled because its status is '{order.status}'.",
        )
    order.status = "CANCELLED"
    db.add(OrderStatusHistory(order_id=order.id, status="CANCELLED", note=reason))
    db.commit()
    db.refresh(order)
    return serialize_order(order)


def get_user_usuals(db: Session, user: User, limit: int = 5) -> List[Dict[str, Any]]:
    """Bonus G2: genuine preference memory from past orders."""
    prefs = (
        db.query(UserPreference)
        .filter(UserPreference.user_id == user.id)
        .order_by(UserPreference.order_count.desc(), UserPreference.last_ordered_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "restaurant_id": p.restaurant_id,
            "restaurant_name": p.restaurant_name,
            "dish_id": p.dish_id,
            "dish_name": p.dish_name,
            "order_count": p.order_count,
            "last_ordered_at": p.last_ordered_at.isoformat(),
        }
        for p in prefs
    ]

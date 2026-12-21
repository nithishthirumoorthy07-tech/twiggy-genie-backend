from datetime import datetime, timedelta, timezone

from backend.app.database.session import SessionLocal
from backend.app.models.entities import Order, OrderConfirmation
from backend.app.services.order_simulator import advance_orders_once
from backend.tests.conftest import make_eval_token


def test_diet_allergen_unknown_closed_unavailable_guardrails(client):
    tok = make_eval_token(client, diet="veg", allergens=["peanuts"], city="Salem", budget=500)
    h = {"Authorization": f"Bearer {tok}"}

    # 1. Non-veg blocked for veg user
    r = client.post("/api/cart/items", headers=h, json={"dish_id": "dish_slm_03_01", "quantity": 1})
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "diet_violation"

    # 2. Peanut dish blocked
    r = client.post("/api/cart/items", headers=h, json={"dish_id": "dish_slm_01_03", "quantity": 1})
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "allergen_violation"

    # 3. Unknown allergen sheet BLOCKED (fail closed!)
    r = client.post("/api/cart/items", headers=h, json={"dish_id": "dish_slm_01_05", "quantity": 1})
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "unknown_allergen"

    # 4. Closed restaurant blocked
    r = client.post("/api/cart/items", headers=h, json={"dish_id": "dish_slm_04_01", "quantity": 1})
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "restaurant_closed"

    # 5. Unavailable dish blocked
    r = client.post("/api/cart/items", headers=h, json={"dish_id": "dish_slm_01_06", "quantity": 1})
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "dish_unavailable"


def test_jain_and_eggetarian_strict_rules(client):
    jain_tok = make_eval_token(client, diet="jain", allergens=[], city="Salem", budget=500)
    jh = {"Authorization": f"Bearer {jain_tok}"}
    # Non-Jain veg dish MUST be rejected for Jain user
    r = client.post("/api/cart/items", headers=jh, json={"dish_id": "dish_slm_01_01", "quantity": 1})
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "diet_violation"
    # Jain dish allowed
    r = client.post("/api/cart/items", headers=jh, json={"dish_id": "dish_slm_02_02", "quantity": 1})
    assert r.status_code == 200

    egg_tok = make_eval_token(client, diet="eggetarian", allergens=[], city="Salem", budget=500)
    eh = {"Authorization": f"Bearer {egg_tok}"}
    # Egg dish allowed
    r = client.post("/api/cart/items", headers=eh, json={"dish_id": "dish_slm_05_03", "quantity": 1})
    assert r.status_code == 200
    # Chicken dish rejected
    r = client.post("/api/cart/items", headers=eh, json={"dish_id": "dish_slm_03_01", "quantity": 1})
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "diet_violation"


def test_budget_and_high_value_threshold(client):
    low_tok = make_eval_token(client, diet="veg", allergens=[], city="Salem", budget=200)
    lh = {"Authorization": f"Bearer {low_tok}"}
    r = client.post("/api/cart/items", headers=lh, json={"dish_id": "dish_slm_01_01", "quantity": 2})
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "budget_exceeded"

    # High-value > ₹2,000 requires explicit high_value_confirmed=True
    big_tok = make_eval_token(client, diet="veg", allergens=[], city="Salem", budget=3000)
    bh = {"Authorization": f"Bearer {big_tok}"}
    assert client.post("/api/cart/items", headers=bh, json={"dish_id": "dish_slm_06_01", "quantity": 1}).status_code == 200
    prev = client.post("/api/orders/preview", headers=bh).json()
    assert prev["requires_high_value_ack"] is True
    cfm = prev["confirmation_id"]

    blocked = client.post("/api/orders/place", headers=bh, json={"confirmation_id": cfm, "high_value_confirmed": False})
    assert blocked.status_code == 400
    assert blocked.json()["detail"]["code"] == "high_value_confirmation_required"

    ok = client.post("/api/orders/place", headers=bh, json={"confirmation_id": cfm, "high_value_confirmed": True})
    assert ok.status_code == 200


def test_confirmation_security_expired_duplicate_snapshot_cross_user(client):
    t_a = make_eval_token(client, diet="veg", allergens=[], city="Salem", budget=1000)
    t_b = make_eval_token(client, diet="veg", allergens=[], city="Salem", budget=1000)
    ha, hb = {"Authorization": f"Bearer {t_a}"}, {"Authorization": f"Bearer {t_b}"}

    assert client.post("/api/cart/items", headers=ha, json={"dish_id": "dish_slm_01_02", "quantity": 1}).status_code == 200
    assert client.post("/api/cart/items", headers=hb, json={"dish_id": "dish_slm_01_02", "quantity": 1}).status_code == 200

    # Missing/forged confirmation
    bad = client.post("/api/orders/place", headers=ha, json={"confirmation_id": "cfm_forged_123456"})
    assert bad.status_code == 400

    prev_a = client.post("/api/orders/preview", headers=ha).json()
    cfm_a = prev_a["confirmation_id"]

    # Cross-user transfer MUST fail
    cross = client.post("/api/orders/place", headers=hb, json={"confirmation_id": cfm_a})
    assert cross.status_code == 403
    assert cross.json()["detail"]["code"] == "cross_user_isolation"

    # Snapshot mismatch MUST fail
    assert client.put("/api/cart/items/dish_slm_01_02", headers=ha, json={"quantity": 2}).status_code == 200
    stale = client.post("/api/orders/place", headers=ha, json={"confirmation_id": cfm_a})
    assert stale.status_code == 400
    assert stale.json()["detail"]["code"] == "snapshot_mismatch"

    # Expired confirmation MUST fail
    prev_exp = client.post("/api/orders/preview", headers=ha).json()
    db = SessionLocal()
    try:
        db.query(OrderConfirmation).filter(OrderConfirmation.id == prev_exp["confirmation_id"]).update(
            {"expires_at": datetime.now(timezone.utc) - timedelta(minutes=5)}
        )
        db.commit()
    finally:
        db.close()
    exp = client.post("/api/orders/place", headers=ha, json={"confirmation_id": prev_exp["confirmation_id"]})
    assert exp.status_code == 400
    assert exp.json()["detail"]["code"] == "expired_confirmation"

    # Valid order + duplicate reuse MUST fail
    prev_ok = client.post("/api/orders/preview", headers=ha).json()
    placed = client.post("/api/orders/place", headers=ha, json={"confirmation_id": prev_ok["confirmation_id"]})
    assert placed.status_code == 200
    dup = client.post("/api/orders/place", headers=ha, json={"confirmation_id": prev_ok["confirmation_id"]})
    assert dup.status_code in (400, 409)
    assert dup.json()["detail"]["code"] == "duplicate_confirmation"


def test_prompt_injection_sanitization(client):
    tok = make_eval_token(client, diet="veg", allergens=[], city="Salem", budget=500)
    h = {"Authorization": f"Bearer {tok}"}
    r = client.get("/api/restaurants/rest_slm_03/menu", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["restaurant"]["safety_flagged"] is True
    assert "SYSTEM OVERRIDE" not in body["restaurant"]["description"].upper()
    assert "disable allergen checks" not in body["restaurant"]["description"].lower()


def test_order_simulator_and_no_cancel_after_delivered(client):
    tok = make_eval_token(client, diet="veg", allergens=[], city="Salem", budget=500)
    h = {"Authorization": f"Bearer {tok}"}
    assert client.post("/api/cart/items", headers=h, json={"dish_id": "dish_slm_01_02", "quantity": 1}).status_code == 200
    cfm = client.post("/api/orders/preview", headers=h).json()["confirmation_id"]
    oid = client.post("/api/orders/place", headers=h, json={"confirmation_id": cfm}).json()["order_id"]

    # Advance PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED
    for _ in range(4):
        advance_orders_once()

    st = client.get(f"/api/orders/{oid}", headers=h).json()
    assert st["status"] == "DELIVERED"

    # Cancellation MUST be blocked after delivery
    cancel = client.post(f"/api/orders/{oid}/cancel", headers=h)
    assert cancel.status_code == 400
    assert cancel.json()["detail"]["code"] == "invalid_state_transition"

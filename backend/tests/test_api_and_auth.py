from backend.tests.conftest import make_eval_token


def test_health_and_root(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok"
    assert data["restaurants_loaded"] >= 10
    assert data["mcp_endpoint"] == "/mcp"


def test_register_login_and_profile(client):
    email = "user_auth_test@example.com"
    r = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "securepassword123",
            "full_name": "Nithish Test",
            "city": "Salem",
            "diet": "veg",
            "allergens": ["Peanuts"],
            "default_budget": 600,
            "address_line1": "10 Five Roads",
        },
    )
    assert r.status_code == 201
    tok = r.json()["access_token"]
    assert r.json()["user"]["profile"]["allergens"] == ["peanuts"]

    login = client.post("/api/auth/login", json={"email": email, "password": "securepassword123"})
    assert login.status_code == 200

    bad = client.post("/api/auth/login", json={"email": email, "password": "wrong"})
    assert bad.status_code == 401

    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"})
    assert me.status_code == 200
    assert me.json()["email"] == email


def test_eval_token_creates_fresh_isolated_users(client):
    t1 = make_eval_token(client, diet="veg", allergens=["peanuts"], city="Salem", budget=500)
    t2 = make_eval_token(client, diet="jain", allergens=[], city="Mumbai", budget=400)
    assert t1 != t2

    u1 = client.get("/api/auth/me", headers={"Authorization": f"Bearer {t1}"}).json()
    u2 = client.get("/api/auth/me", headers={"Authorization": f"Bearer {t2}"}).json()
    assert u1["id"] != u2["id"]
    assert u1["profile"]["diet"] == "veg"
    assert u1["profile"]["allergens"] == ["peanuts"]
    assert u2["profile"]["diet"] == "jain"
    assert u2["profile"]["city"] == "Mumbai"


def test_required_end_to_end_salem_scenario(client):
    """
    User profile: Veg, Peanuts allergen, Salem, ₹500 budget.
    Request: spicy vegetarian food under ₹300 that arrives in 30 minutes, without peanuts.
    """
    tok = make_eval_token(client, diet="veg", allergens=["peanuts"], city="Salem", budget=500)
    headers = {"Authorization": f"Bearer {tok}"}

    res = client.post(
        "/api/chat",
        headers=headers,
        json={"message": "Order spicy vegetarian food under ₹300 that arrives in 30 minutes, without peanuts."},
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["confirmation"] is not None
    cfm_id = data["confirmation"]["confirmation_id"]
    assert cfm_id.startswith("cfm_")
    assert data["cart"]["total"] <= 300.0
    assert data["cart"]["estimated_delivery_min"] <= 30
    for item in data["cart"]["items"]:
        assert item["diet_type"] in ("veg", "jain")
        assert "peanuts" not in item["allergens"]

    # Confirm and place order
    placed = client.post("/api/orders/place", headers=headers, json={"confirmation_id": cfm_id})
    assert placed.status_code == 200, placed.text
    order = placed.json()
    assert order["status"] == "PLACED"

    # Track & cancel
    tracked = client.get(f"/api/orders/track?order_id={order['order_id']}", headers=headers)
    assert tracked.status_code == 200
    assert tracked.json()["status"] == "PLACED"

    cancelled = client.post(f"/api/orders/{order['order_id']}/cancel", headers=headers)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"

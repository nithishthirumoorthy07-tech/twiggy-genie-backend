from backend.app.security.auth import decode_access_token
from mcp_server import server as mcp_server
from mcp_server.auth import current_user_id
from backend.tests.conftest import make_eval_token


def test_mcp_requires_bearer_token(client):
    r = client.post("/mcp/", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 401

    r2 = client.post(
        "/mcp/",
        headers={"Authorization": "Bearer invalid-garbage-token"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert r2.status_code == 401


def test_mcp_exposes_exact_8_tools_and_executes_end_to_end(client):
    import asyncio
    tools = asyncio.run(mcp_server.mcp.list_tools())
    registered = {t.name for t in tools}
    expected = {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "place_order",
        "track_order",
        "cancel_order",
    }
    assert registered == expected, f"Expected exact 8 MCP tools, got: {registered}"

    tok = make_eval_token(client, diet="veg", allergens=["peanuts"], city="Salem", budget=500)
    uid = decode_access_token(tok)["sub"]
    t = current_user_id.set(uid)
    try:
        sr = mcp_server.search_restaurants(city="Salem", spice_level="spicy", max_price=300, max_eta_min=30, only_open=True)
        assert sr["ok"] is True
        assert sr["count"] >= 1

        rest_id = sr["restaurants"][0]["id"]
        menu = mcp_server.get_menu(restaurant_id=rest_id)
        assert menu["ok"] is True

        dish_id = sr["restaurants"][0]["matching_dishes"][0]["id"]
        added = mcp_server.add_to_cart(dish_id=dish_id, quantity=1)
        assert added["ok"] is True

        cart = mcp_server.view_cart()
        assert cart["ok"] is True
        assert len(cart["cart"]["items"]) == 1

        prev = mcp_server.preview_order()
        assert prev["ok"] is True
        assert prev["confirmation_id"].startswith("cfm_")

        placed = mcp_server.place_order(confirmation_id=prev["confirmation_id"])
        assert placed["ok"] is True
        oid = placed["order"]["order_id"]

        tracked = mcp_server.track_order(order_id=oid)
        assert tracked["ok"] is True
        assert tracked["order"]["status"] == "PLACED"

        cancelled = mcp_server.cancel_order(order_id=oid, reason="MCP test cleanup")
        assert cancelled["ok"] is True
        assert cancelled["order"]["status"] == "CANCELLED"
    finally:
        current_user_id.reset(t)

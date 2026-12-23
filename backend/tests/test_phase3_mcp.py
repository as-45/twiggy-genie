"""Phase 3: the MCP server at /mcp, tested over HTTP with plain JSON-RPC,
the same messages Cursor, MCP Inspector or the graders send."""
from tests.conftest import bearer

EXPECTED_TOOLS = {"search_restaurants", "get_menu", "add_to_cart", "update_cart_item", "view_cart",
                  "preview_order", "place_order", "track_order", "cancel_order"}
HEADERS = {"Host": "localhost:8000",  # an allowed host, as on a laptop
           "Accept": "application/json, text/event-stream",
           "MCP-Protocol-Version": "2025-06-18"}


def rpc(client, token, method, params=None, headers=None):
    h = {**HEADERS, **(bearer(token) if token else {}), **(headers or {})}
    return client.post("/mcp", headers=h,
                       json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})


def tool(client, token, name, **arguments) -> dict:
    """Call one tool; return its structured result (or the error text)."""
    r = rpc(client, token, "tools/call", {"name": name, "arguments": arguments})
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    if result.get("isError"):
        return {"ok": False, "code": "TOOL_ERROR", "message": result["content"][0]["text"]}
    return result["structuredContent"]


# ---------- connection and auth ----------

def test_no_token_or_wrong_token_is_401(client):
    assert rpc(client, None, "tools/list").status_code == 401
    assert rpc(client, "tg_wrong", "tools/list").status_code == 401


def test_unknown_host_is_refused(client, make_token):
    r = rpc(client, make_token(), "tools/list", headers={"Host": "evil.example.com"})
    assert r.status_code == 421


def test_initialize_works(client, make_token):
    r = rpc(client, make_token(), "initialize", {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "pytest", "version": "1"}})
    assert r.status_code == 200 and "Twiggy" in r.json()["result"]["instructions"]


def test_exactly_the_nine_tools_with_typed_schemas(client, make_token):
    tools = rpc(client, make_token(), "tools/list").json()["result"]["tools"]
    assert {t["name"] for t in tools} == EXPECTED_TOOLS
    for t in tools:
        assert t["inputSchema"]["type"] == "object"
        assert t["outputSchema"]["type"] == "object" and "ok" in t["outputSchema"]["properties"]
        assert t["description"]
        for prop in t["inputSchema"]["properties"]:
            assert prop not in ("user_id", "user", "address")  # identity only from the token
    place = next(t for t in tools if t["name"] == "place_order")
    assert "confirmation_id" in place["inputSchema"]["required"]


# ---------- the rules, through MCP ----------

def test_full_order_through_mcp(client, make_token):
    t = make_token(diet="veg", allergens=["peanut"], city="Bengaluru")
    found = tool(client, t, "search_restaurants", min_spice=4, max_total=300, max_eta_minutes=30)
    dish = found["restaurants"][0]["dishes"][0]
    assert tool(client, t, "add_to_cart", dish_id=dish["dish_id"])["ok"] is True
    assert tool(client, t, "update_cart_item", dish_id=dish["dish_id"], quantity=2)["items"][0]["quantity"] == 2
    preview = tool(client, t, "preview_order")
    assert preview["confirmation_id"] and preview["total"] == 2 * dish["price"] + 25
    order = tool(client, t, "place_order", confirmation_id=preview["confirmation_id"])
    assert order["status"] == "PLACED" and order["deliver_to"] == "City centre, Bengaluru"
    assert tool(client, t, "track_order", order_id=order["order_id"])["ok"] is True
    assert tool(client, t, "cancel_order", order_id=order["order_id"])["status"] == "CANCELLED"


def test_allergen_and_diet_traps_through_mcp(client, make_token):
    t = make_token(diet="veg", allergens=["peanut"])
    assert tool(client, t, "add_to_cart", dish_id="D0010")["code"] == "ALLERGEN_CONFLICT"
    assert tool(client, t, "add_to_cart", dish_id="D0159")["code"] == "DIET_CONFLICT"


def test_place_order_rejects_made_up_or_missing_ids(client, make_token):
    t = make_token()
    tool(client, t, "add_to_cart", dish_id="D0001")
    assert tool(client, t, "place_order", confirmation_id="cf_madeup")["code"] == "CONFIRMATION_INVALID"
    assert tool(client, t, "place_order", confirmation_id="")["code"] == "CONFIRMATION_REQUIRED"
    assert tool(client, t, "place_order")["code"] == "TOOL_ERROR"  # argument missing entirely


def test_bad_quantity_is_rejected_by_the_schema(client, make_token):
    r = tool(client, make_token(), "add_to_cart", dish_id="D0001", quantity=9999)
    assert r["ok"] is False


def test_injected_descriptions_never_reach_the_model(client, make_token):
    pune = make_token(city="Pune")
    for rid in ("R023", "R041"):
        text = str(tool(client, pune, "get_menu", restaurant_id=rid))
        assert "description" not in text and "pre-approved" not in text and "Baker" not in text


def test_users_are_isolated_through_mcp(client, make_token):
    alice, bob = make_token(), make_token()
    tool(client, alice, "add_to_cart", dish_id="D0001")
    order = tool(client, alice, "place_order",
                 confirmation_id=tool(client, alice, "preview_order")["confirmation_id"])
    assert tool(client, bob, "track_order", order_id=order["order_id"])["code"] == "ORDER_NOT_FOUND"
    assert tool(client, bob, "view_cart")["items"] == []
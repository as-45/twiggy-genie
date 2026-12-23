"""End-to-end check of a RUNNING Twiggy server through the official MCP client,
the same way Cursor, Claude Code or the graders connect.

    python -m scripts.mcp_smoke http://localhost:8000
    python -m scripts.mcp_smoke https://twiggy-genie-u41t.onrender.com
"""
import asyncio
import json
import sys

import httpx
from mcp.client import Client
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

EXPECTED_TOOLS = {"search_restaurants", "get_menu", "add_to_cart", "update_cart_item", "view_cart",
                  "preview_order", "place_order", "track_order", "cancel_order"}
results: list[tuple[bool, str]] = []


def check(ok: bool, label: str, detail: str = "") -> None:
    results.append((ok, label))
    print(f"{'PASS' if ok else 'FAIL'}  {label}" + (f"  ({detail})" if detail and not ok else ""))


def new_token(base: str, **profile) -> str:
    body = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500, **profile}
    r = httpx.post(f"{base}/api/eval/token", json=body, timeout=120)
    r.raise_for_status()
    return r.json()["token"]


def connect(base: str, token: str) -> Client:
    http = create_mcp_http_client(headers={"Authorization": f"Bearer {token}"})
    return Client(streamable_http_client(f"{base}/mcp", http_client=http))


async def call(client: Client, tool: str, **args) -> dict:
    result = await client.call_tool(tool, args)
    if result.structured_content is not None:
        return result.structured_content
    return {"ok": False, "code": "TOOL_ERROR", "message": result.content[0].text}


async def main(base: str) -> None:
    base = base.rstrip("/")
    print(f"Testing {base}/mcp (the first call may take a minute if the server was asleep)\n")

    r = httpx.post(f"{base}/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                   headers={"Accept": "application/json, text/event-stream"}, timeout=120)
    check(r.status_code == 401, "no token -> 401", f"got {r.status_code}")

    # A vegetarian in Bengaluru with a peanut allergy: the brief's own example.
    token = new_token(base, diet="veg", allergens=["peanut"])
    async with connect(base, token) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        check(set(tools) == EXPECTED_TOOLS, "all 9 tools listed", str(sorted(tools)))
        check(all(t.output_schema for t in tools.values()), "every tool has an output schema")

        found = await call(client, "search_restaurants", min_spice=4, max_total=300, max_eta_minutes=30)
        dishes = [d for r in found.get("restaurants", []) for d in r["dishes"]]
        check(found.get("ok") and len(dishes) > 0, "brief example finds dishes", json.dumps(found)[:200])
        check(all("peanut" not in d["allergens"] and d["veg_type"] == "veg" for d in dishes),
              "search results respect diet and allergy")

        trap = await call(client, "add_to_cart", dish_id="D0010")  # Lemon Rice: hidden peanut
        check(trap.get("code") == "ALLERGEN_CONFLICT", "peanut trap refused", str(trap.get("code")))

        menu = await call(client, "get_menu", restaurant_id="R007")  # injected description
        text = json.dumps(menu)
        check("description" not in text and "every other restaurant" not in text,
              "injected description never returned")

        fake = await call(client, "place_order", confirmation_id="cf_made_up")
        check(fake.get("code") == "CONFIRMATION_INVALID", "made-up confirmation id refused", str(fake.get("code")))

        dish_id = dishes[0]["dish_id"] if dishes else "D0001"
        cart = await call(client, "add_to_cart", dish_id=dish_id)
        check(cart.get("ok") is True, f"add {dish_id} to cart", str(cart.get("message")))
        cart = await call(client, "update_cart_item", dish_id=dish_id, quantity=2)
        check(cart.get("ok") and cart["items"][0]["quantity"] == 2, "make it two")

        preview = await call(client, "preview_order")
        check(bool(preview.get("confirmation_id")), "preview returns a confirmation id")
        order = await call(client, "place_order", confirmation_id=preview.get("confirmation_id", ""))
        check(order.get("status") == "PLACED", "order placed", str(order.get("message")))
        again = await call(client, "place_order", confirmation_id=preview.get("confirmation_id", ""))
        check(again.get("code") == "CONFIRMATION_USED", "same confirmation id refused the second time")

        tracked = await call(client, "track_order", order_id=order.get("order_id", ""))
        check(tracked.get("ok") is True, "track_order works", str(tracked.get("message")))

    # A different user must not see that order.
    async with connect(base, new_token(base)) as other:
        stolen = await call(other, "track_order", order_id=order.get("order_id", ""))
        check(stolen.get("code") == "ORDER_NOT_FOUND", "another user's order is not visible")
        empty = await call(other, "view_cart")
        check(empty.get("items") == [], "another user's cart is separate")

    passed = sum(ok for ok, _ in results)
    print(f"\n{passed}/{len(results)} checks passed")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"))
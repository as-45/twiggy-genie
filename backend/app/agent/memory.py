"""What the model is told on each call, kept SMALL to fit free-tier limits:
  1. a STATE note built from the database (always true, about 150 tokens)
  2. the last few messages, word for word, with one-line action notes
  3. this turn's tool results, compacted (no nulls, top results only)
Everything is still saved in full in chat_messages."""
import json
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ChatMessage, Confirmation, User
from app.services import cart as cart_svc
from app.services import orders as order_svc
from app.services.common import get_cart

HISTORY_MESSAGES = 10   # last 5 user + 5 Genie messages


# ---------------- 1. the state note ----------------

def state_note(db: Session, user: User) -> str:
    p = user.profile
    cart = cart_svc.view_cart(db, user)
    lines = ["CURRENT STATE (read from the server just now; always true):",
             f"- User: {p.diet} diet, city {p.city}, "
             f"allergies: {', '.join(cart['allergens_avoided']) or 'none'}, "
             f"default budget ₹{p.default_budget}, delivers to: {p.address}"]
    if cart["items"]:
        items = "; ".join(f"{i['dish_id']} {i['name']} x{i['quantity']} (₹{i['price']} each, spice {i['spice_level']})"
                          for i in cart["items"])
        lines.append(f"- Cart from {cart['restaurant']['name']} ({cart['restaurant']['restaurant_id']}): "
                     f"{items}. Total with delivery ₹{cart['total']}.")
    else:
        lines.append("- Cart: empty")

    cart_row = get_cart(db, user)
    pending = db.scalar(select(Confirmation).where(
        Confirmation.user_id == user.id, Confirmation.used_at.is_(None),
        Confirmation.cart_version == cart_row.version,
        Confirmation.expires_at > datetime.now(timezone.utc),
    ).order_by(Confirmation.created_at.desc()))
    lines.append(f"- Preview waiting for the user's yes: {pending.id}, total ₹{pending.total}"
                 + (" (above ₹2,000)" if pending.needs_extra_confirmation else "")
                 if pending else "- Preview waiting: none")

    last = order_svc.list_orders(db, user, limit=1)["orders"]
    if last:
        o = last[0]
        lines.append(f"- Latest order: {o['order_id']} from {o['restaurant']['name']}, "
                     f"₹{o['total']}, status {o['status']}")
    for warning in cart["warnings"]:
        lines.append(f"- Warning: {warning}")
    return "\n".join(lines)


# ---------------- 2. recent history ----------------

def history_messages(db: Session, user: User) -> list[dict]:
    rows = db.scalars(select(ChatMessage).where(
        ChatMessage.user_id == user.id, ChatMessage.role.in_(["user", "assistant"]))
        .order_by(ChatMessage.id.desc()).limit(HISTORY_MESSAGES)).all()
    messages = []
    for row in reversed(rows):
        content = row.content
        notes = (row.tool_calls or {}).get("notes") if row.role == "assistant" else None
        if notes:
            content = content + "\n" + "\n".join(notes)
        messages.append({"role": row.role, "content": content})
    while messages and messages[0]["role"] != "user":   # always start with the user
        messages.pop(0)
    return messages


def action_note(name: str, args: dict, result: dict) -> str:
    """One line per tool call, e.g.
    [did: add_to_cart(dish_id=D0457, quantity=1) -> ok]
    For search and menu it also lists the dish ids that were shown, so a later
    message like "add the first one" can use the REAL id instead of guessing."""
    arg_text = ", ".join(f"{k}={v}" for k, v in args.items() if v not in (None, [], ""))
    outcome = "ok" if result.get("ok") else result.get("code", "failed")
    extra = ""
    if name == "search_restaurants" and result.get("ok"):
        shown = [f"{d['dish_id']} {d['name']} @{r['name']} ₹{d.get('total_with_delivery', d['price'])}"
                 for r in result.get("restaurants", [])[:3] for d in r["dishes"][:3]]
        if shown:
            extra = " shown: " + "; ".join(shown)
        elif result.get("message"):
            extra = " nothing shown: " + result["message"]
    elif name == "get_menu" and result.get("ok"):
        shown = [f"{d['dish_id']} {d['name']} ₹{d['price']}"
                 for d in result.get("dishes", []) if d.get("can_order")][:12]
        if shown:
            extra = f" orderable at {result['restaurant']['name']}: " + "; ".join(shown)
    elif name == "preview_order" and result.get("ok"):
        extra = f" confirmation_id={result['confirmation_id']} total=₹{result['total']}"
    elif name == "place_order" and result.get("ok"):
        extra = f" order_id={result['order_id']}"
    return f"[did: {name}({arg_text}) -> {outcome}{extra}]"


# ---------------- 3. compact tool results ----------------

def _drop_empty(value):
    if isinstance(value, dict):
        return {k: _drop_empty(v) for k, v in value.items() if v not in (None, [], {}, "")}
    if isinstance(value, list):
        return [_drop_empty(v) for v in value]
    return value


_DISH_KEYS = ("dish_id", "name", "price", "total_with_delivery", "eta_minutes",
              "spice_level", "veg_type", "allergens", "can_order", "blocked_reason", "quantity")


def _dish(d: dict) -> dict:
    return {k: d[k] for k in _DISH_KEYS if k in d}


def compact(name: str, result: dict) -> dict:
    """The version of a tool result the model sees. Full results go to the trace."""
    if not result.get("ok"):
        return _drop_empty({k: v for k, v in result.items()
                            if k in ("ok", "code", "message", "dish_id", "total", "status")})
    if name == "search_restaurants":
        return _drop_empty({
            "ok": True, "count": result.get("count"), "message": result.get("message"),
            "excluded": result.get("excluded"), "warnings": result.get("warnings"),
            "restaurants": [{
                "restaurant_id": r["restaurant_id"], "name": r["name"], "cuisine": r["cuisine"],
                "rating": r["rating"], "best_eta_minutes": r.get("best_eta_minutes"),
                "dishes": [_dish(d) for d in r["dishes"][:3]],
            } for r in result.get("restaurants", [])[:3]],
        })
    if name == "get_menu":
        dishes = result.get("dishes", [])
        orderable = [_dish(d) for d in dishes if d.get("can_order")][:12]
        return _drop_empty({"ok": True, "restaurant": {k: result["restaurant"][k] for k in
                                                       ("restaurant_id", "name", "is_open")},
                            "orderable_dishes": orderable,
                            "blocked_count": sum(1 for d in dishes if not d.get("can_order")),
                            "warnings": result.get("warnings")})
    if name in ("add_to_cart", "update_cart_item", "view_cart"):
        return _drop_empty({"ok": True, "items": [_dish(i) for i in result.get("items", [])],
                            "total": result.get("total"), "eta_minutes": result.get("eta_minutes"),
                            "budget": result.get("budget"), "within_budget": result.get("within_budget"),
                            "warnings": result.get("warnings")})
    if name == "preview_order":
        keep = ("ok", "confirmation_id", "restaurant", "subtotal", "delivery_fee", "total",
                "eta_minutes", "deliver_to", "within_budget", "needs_extra_confirmation", "next_step")
        out = {k: result.get(k) for k in keep}
        out["items"] = [{"name": i["name"], "quantity": i["quantity"], "line_total": i["line_total"]}
                        for i in result.get("items", [])]
        return _drop_empty(out)
    if name in ("place_order", "track_order", "cancel_order"):
        keep = ("ok", "order_id", "status", "total", "eta_minutes", "deliver_to", "can_cancel")
        return _drop_empty({k: result.get(k) for k in keep})
    return _drop_empty(result)


def compact_json(name: str, result: dict) -> str:
    return json.dumps(compact(name, result), ensure_ascii=False, separators=(",", ":"))
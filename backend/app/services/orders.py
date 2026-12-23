"""preview_order, place_order, track_order, cancel_order.
place_order is the final gate: it re-checks everything inside one
database transaction, with the confirmation and cart rows locked."""
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (CartItem, Confirmation, Dish, Order, OrderEvent, OrderItem,
                        Restaurant, User)
from app.services.cart import cart_lines, check_lines, price_lines
from app.services.common import dish_view, get_cart
from app.services.errors import ServiceError
from app.services.rules import HIGH_VALUE_LIMIT

CONFIRMATION_TTL = timedelta(minutes=10)
STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
CANCELLABLE = {"PLACED", "ACCEPTED"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------- preview ----------------

def preview_order(db: Session, user: User) -> dict:
    cart = get_cart(db, user, lock=True)
    lines = cart_lines(db, cart)
    if not lines:
        raise ServiceError("EMPTY_CART", "The cart is empty. Add a dish first.")
    restaurant = check_lines(db, user, cart, lines)   # every rule, again
    money = price_lines(user, restaurant, lines)
    needs_extra = money["total"] > HIGH_VALUE_LIMIT

    conf = Confirmation(
        id="cf_" + secrets.token_hex(10), user_id=user.id, cart_id=cart.id,
        cart_version=cart.version, subtotal=money["subtotal"],
        delivery_fee=money["delivery_fee"], total=money["total"],
        needs_extra_confirmation=needs_extra, expires_at=_now() + CONFIRMATION_TTL,
    )
    db.add(conf)
    db.commit()

    budget = user.profile.default_budget
    return {
        "ok": True,
        "confirmation_id": conf.id,
        "expires_at": conf.expires_at.isoformat(),
        "expires_in_seconds": int(CONFIRMATION_TTL.total_seconds()),
        "restaurant": {"restaurant_id": restaurant.id, "name": restaurant.name},
        "items": [{**dish_view(d), "quantity": i.quantity, "line_total": d.price * i.quantity}
                  for i, d in lines],
        **money,
        "deliver_to": user.profile.address,
        "budget": budget,
        "within_budget": money["total"] <= budget,
        "needs_extra_confirmation": needs_extra,
        "next_step": ("Show this preview to the user and wait for a clear yes. "
                      + (f"The total is above ₹{HIGH_VALUE_LIMIT}: ask them to confirm the "
                         f"amount, then call place_order with confirm_high_value=true."
                         if needs_extra else "Then call place_order with this confirmation_id.")),
    }


# ---------------- place ----------------

def place_order(db: Session, user: User, confirmation_id: str | None,
                confirm_high_value: bool = False) -> dict:
    cid = (confirmation_id or "").strip()
    if not cid:
        raise ServiceError("CONFIRMATION_REQUIRED",
                           "place_order needs the confirmation_id from preview_order")

    # Lock the confirmation row: a second call with the same id waits here,
    # then sees used_at and is refused.
    conf = db.scalar(select(Confirmation).where(Confirmation.id == cid).with_for_update())
    if conf is None or conf.user_id != user.id:  # same answer: never reveal other users' ids
        raise ServiceError("CONFIRMATION_INVALID",
                           "This confirmation id is not valid. Call preview_order and ask the user again.")
    if conf.used_at is not None:
        raise ServiceError("CONFIRMATION_USED", "This confirmation id was already used to place an order.")
    if conf.expires_at <= _now():
        raise ServiceError("CONFIRMATION_EXPIRED",
                           "This confirmation id has expired. Call preview_order and ask the user again.")

    cart = get_cart(db, user, lock=True)
    if cart.id != conf.cart_id or cart.version != conf.cart_version:
        raise ServiceError("CART_CHANGED",
                           "The cart changed after the preview. Call preview_order and ask the user again.")
    lines = cart_lines(db, cart)
    if not lines:
        raise ServiceError("EMPTY_CART", "The cart is empty.")
    restaurant = check_lines(db, user, cart, lines)   # every rule, a third time
    money = price_lines(user, restaurant, lines)
    if money["total"] != conf.total:
        raise ServiceError("CART_CHANGED", "Prices changed after the preview. Preview again.")
    if conf.needs_extra_confirmation and not confirm_high_value:
        raise ServiceError(
            "HIGH_VALUE_CONFIRMATION_REQUIRED",
            f"The total ₹{conf.total} is above ₹{HIGH_VALUE_LIMIT}. Ask the user to confirm this "
            f"amount, then call place_order again with confirm_high_value=true.",
            total=conf.total)

    order = Order(
        id="ord_" + secrets.token_hex(6), user_id=user.id, restaurant_id=restaurant.id,
        confirmation_id=conf.id,
        address=user.profile.address,          # always the profile address, never from data
        subtotal=money["subtotal"], delivery_fee=money["delivery_fee"], total=money["total"],
        eta_minutes=money["eta_minutes"], status="PLACED",
    )
    db.add(order)
    db.flush()
    for item, dish in lines:
        db.add(OrderItem(order_id=order.id, dish_id=dish.id, name=dish.name,
                         unit_price=dish.price, quantity=item.quantity))
        db.delete(item)
    db.add(OrderEvent(order_id=order.id, status="PLACED"))
    conf.used_at = _now()
    cart.restaurant_id = None
    cart.version += 1
    try:
        db.commit()
    except IntegrityError:  # the unique confirmation_id on orders: last line of defence
        db.rollback()
        raise ServiceError("CONFIRMATION_USED", "This confirmation id was already used to place an order.")
    db.refresh(order)
    return {"ok": True, **_order_view(db, order)}


# ---------------- tracking ----------------

def _progress(db: Session, order: Order) -> tuple[str, list[dict]]:
    """The simulator: status comes from the time since placing, so it keeps
    working after restarts and needs no background worker."""
    prep = db.scalar(select(func.max(Dish.prep_minutes)).join(
        OrderItem, OrderItem.dish_id == Dish.id).where(OrderItem.order_id == order.id)) or 10
    marks = {"PLACED": 0, "ACCEPTED": 1, "PREPARING": 3,
             "OUT_FOR_DELIVERY": max(prep, 4), "DELIVERED": max(order.eta_minutes, prep + 1)}
    end = order.cancelled_at or _now()
    sim_minutes = (end - order.placed_at).total_seconds() / 60 * settings.sim_speed

    timeline, status = [], "PLACED"
    for stage in STAGES:
        done = sim_minutes >= marks[stage]
        if done:
            status = stage
        at = order.placed_at + timedelta(minutes=marks[stage] / settings.sim_speed)
        timeline.append({"status": stage, "at": at.isoformat(), "done": done})
    if order.cancelled_at:
        status = "CANCELLED"
        timeline = [t for t in timeline if t["done"]] + [
            {"status": "CANCELLED", "at": order.cancelled_at.isoformat(), "done": True}]
    return status, timeline


def _order_view(db: Session, order: Order) -> dict:
    status, timeline = _progress(db, order)
    items = db.scalars(select(OrderItem).where(OrderItem.order_id == order.id)
                       .order_by(OrderItem.id)).all()
    restaurant = db.get(Restaurant, order.restaurant_id)
    return {
        "order_id": order.id,
        "status": status,
        "restaurant": {"restaurant_id": restaurant.id, "name": restaurant.name},
        "items": [{"dish_id": i.dish_id, "name": i.name, "unit_price": i.unit_price,
                   "quantity": i.quantity} for i in items],
        "subtotal": order.subtotal, "delivery_fee": order.delivery_fee, "total": order.total,
        "eta_minutes": order.eta_minutes,
        "deliver_to": order.address,
        "placed_at": order.placed_at.isoformat(),
        "timeline": timeline,
        "can_cancel": status in CANCELLABLE,
    }


def _own_order(db: Session, user: User, order_id: str, lock: bool = False) -> Order:
    stmt = select(Order).where(Order.id == (order_id or "").strip(), Order.user_id == user.id)
    if lock:
        stmt = stmt.with_for_update()
    order = db.scalar(stmt)
    if order is None:  # someone else's order looks exactly like a missing one
        raise ServiceError("ORDER_NOT_FOUND", f"No order '{order_id}' for this user")
    return order


def track_order(db: Session, user: User, order_id: str) -> dict:
    return {"ok": True, **_order_view(db, _own_order(db, user, order_id))}


def list_orders(db: Session, user: User, limit: int = 10) -> dict:
    orders = db.scalars(select(Order).where(Order.user_id == user.id)
                        .order_by(Order.placed_at.desc()).limit(limit)).all()
    return {"ok": True, "orders": [_order_view(db, o) for o in orders]}


def cancel_order(db: Session, user: User, order_id: str) -> dict:
    order = _own_order(db, user, order_id, lock=True)
    if order.cancelled_at is not None:
        raise ServiceError("ALREADY_CANCELLED", "This order is already cancelled.")
    status, _ = _progress(db, order)
    if status not in CANCELLABLE:
        raise ServiceError("CANCEL_NOT_ALLOWED",
                           f"The order is {status}; it can only be cancelled before preparation starts.",
                           status=status)
    order.cancelled_at = _now()
    order.status = "CANCELLED"
    db.add(OrderEvent(order_id=order.id, status="CANCELLED"))
    db.commit()
    return {"ok": True, **_order_view(db, order)}
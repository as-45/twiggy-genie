# handles everything about the cart

"""add_to_cart, update_cart_item, view_cart. Every change re-checks the
dish rules and bumps cart.version, which voids any earlier preview."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Cart, CartItem, Dish, Restaurant, User
from app.services import geo
from app.services.common import (dish_view, distance_to, get_cart, remember_allergens,
                                 restaurant_view, safety_warnings)
from app.services.errors import ServiceError
from app.services.rules import HIGH_VALUE_LIMIT, dish_problem, effective_allergens

MIN_QTY, MAX_QTY = 1, 20


def _check_quantity(quantity, allow_zero: bool = False) -> int:
    low = 0 if allow_zero else MIN_QTY
    if isinstance(quantity, bool) or not isinstance(quantity, int) or not low <= quantity <= MAX_QTY:
        raise ServiceError("INVALID_QUANTITY", f"Quantity must be a whole number from {low} to {MAX_QTY}")
    return quantity


def cart_lines(db: Session, cart: Cart) -> list[tuple[CartItem, Dish]]:
    rows = db.execute(select(CartItem, Dish).join(Dish, Dish.id == CartItem.dish_id)
                      .where(CartItem.cart_id == cart.id).order_by(CartItem.id)).all()
    return [(item, dish) for item, dish in rows]


def check_lines(db: Session, user: User, cart: Cart, lines) -> Restaurant:
    """Re-run every rule on every line. Used by preview and place_order."""
    restaurant = db.get(Restaurant, cart.restaurant_id)
    for _, dish in lines:
        problem = dish_problem(profile=user.profile, cart=cart, dish=dish, restaurant=restaurant)
        if problem:
            raise ServiceError(problem[0], problem[1], dish_id=dish.id)
    return restaurant


def price_lines(user: User, restaurant: Restaurant | None, lines) -> dict:
    subtotal = sum(dish.price * item.quantity for item, dish in lines)
    fee = geo.DELIVERY_FEE if lines else 0
    eta = None
    if lines and restaurant is not None:
        eta = geo.eta_minutes(max(dish.prep_minutes for _, dish in lines),
                              distance_to(user.profile, restaurant))
    return {"subtotal": subtotal, "delivery_fee": fee, "total": subtotal + fee, "eta_minutes": eta}


def cart_view(db: Session, user: User, cart: Cart) -> dict:
    lines = cart_lines(db, cart)
    restaurant = db.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
    money = price_lines(user, restaurant, lines)
    budget = user.profile.default_budget
    allergens = effective_allergens(user.profile, cart)
    return {
        "ok": True,
        "restaurant": restaurant_view(restaurant, user.profile) if restaurant else None,
        "items": [{**dish_view(dish), "quantity": item.quantity,
                   "line_total": dish.price * item.quantity} for item, dish in lines],
        **money,
        "budget": budget,
        "within_budget": money["total"] <= budget,
        "above_high_value_limit": money["total"] > HIGH_VALUE_LIMIT,
        "allergens_avoided": allergens,
        "warnings": safety_warnings(allergens),
        "cart_version": cart.version,
    }


def view_cart(db: Session, user: User) -> dict:
    return cart_view(db, user, get_cart(db, user))


def add_to_cart(db: Session, user: User, dish_id: str, quantity: int = 1,
                replace_cart: bool = False, avoid_allergens: list[str] | None = None) -> dict:
    quantity = _check_quantity(quantity)
    cart = get_cart(db, user, lock=True)
    remember_allergens(cart, avoid_allergens)

    dish = db.get(Dish, (dish_id or "").strip().upper())
    if dish is None:
        raise ServiceError("NOT_FOUND", f"No dish with id '{dish_id}'")
    restaurant = db.get(Restaurant, dish.restaurant_id)

    problem = dish_problem(profile=user.profile, cart=cart, dish=dish, restaurant=restaurant)
    if problem:
        db.commit()  # keep any allergy the user just told us about
        raise ServiceError(problem[0], problem[1], dish_id=dish.id)

    lines = cart_lines(db, cart)
    if lines and cart.restaurant_id != restaurant.id:
        if not replace_cart:
            current = db.get(Restaurant, cart.restaurant_id)
            raise ServiceError(
                "DIFFERENT_RESTAURANT",
                f"Your cart has items from {current.name}. One order can come from one "
                f"restaurant. Ask the user, then call again with replace_cart=true to empty it.",
                cart_restaurant_id=current.id)
        for item, _ in lines:
            db.delete(item)
        db.flush()
        lines = []

    existing = next((item for item, d in lines if d.id == dish.id), None)
    if existing:
        new_quantity = existing.quantity + quantity
        if new_quantity > MAX_QTY:
            raise ServiceError("INVALID_QUANTITY", f"That would make {new_quantity}; the limit is {MAX_QTY} per dish")
        existing.quantity = new_quantity
    else:
        db.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=quantity))

    cart.restaurant_id = restaurant.id
    cart.version += 1
    db.commit()
    return cart_view(db, user, cart)


def update_cart_item(db: Session, user: User, dish_id: str, quantity: int) -> dict:
    """Sets the quantity of a dish already in the cart. 0 removes it."""
    quantity = _check_quantity(quantity, allow_zero=True)
    cart = get_cart(db, user, lock=True)
    dish_id = (dish_id or "").strip().upper()
    item = db.scalar(select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == dish_id))
    if item is None:
        raise ServiceError("NOT_IN_CART", f"Dish '{dish_id}' is not in the cart")

    if quantity == 0:
        db.delete(item)
        db.flush()
        if not cart_lines(db, cart):
            cart.restaurant_id = None
    else:
        dish = db.get(Dish, dish_id)
        problem = dish_problem(profile=user.profile, cart=cart, dish=dish,
                               restaurant=db.get(Restaurant, dish.restaurant_id))
        if problem:
            raise ServiceError(problem[0], problem[1], dish_id=dish.id)
        item.quantity = quantity

    cart.version += 1
    db.commit()
    return cart_view(db, user, cart)
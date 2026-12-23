# it contains shared helpers , and also the resturant_view leaves resturant description , which acts as protection against prompt injection attacks.



"""Small helpers shared by catalog, cart and orders."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Cart, Dish, Profile, Restaurant, User
from app.services import geo
from app.services.normalize import normalize_allergens, unknown_allergens


def get_cart(db: Session, user: User, lock: bool = False) -> Cart:
    """The user's one cart. lock=True holds the row until commit, so two
    requests can't change the same cart at the same moment."""
    stmt = select(Cart).where(Cart.user_id == user.id)
    if lock:
        stmt = stmt.with_for_update()
    cart = db.scalar(stmt)
    if cart is None:
        cart = Cart(user_id=user.id, extra_allergens=[], version=0)
        db.add(cart)
        db.flush()
    return cart


def remember_allergens(cart: Cart, extra: list[str] | None) -> None:
    """Allergies said only in chat ("no peanuts") are saved on the cart and
    stay in force. A new one invalidates any earlier preview."""
    new = set(normalize_allergens(extra or [])) - set(cart.extra_allergens or [])
    if new:
        cart.extra_allergens = sorted(set(cart.extra_allergens or []) | new)
        cart.version += 1


def distance_to(profile: Profile, r: Restaurant) -> float:
    return geo.distance_km(profile.lat, profile.lng, r.lat, r.lng)


def restaurant_view(r: Restaurant, profile: Profile) -> dict:
    # r.description is deliberately NOT included: it is untrusted text and
    # some descriptions contain prompt injections.
    return {
        "restaurant_id": r.id,
        "name": r.name,
        "city": r.city,
        "cuisine": r.cuisine,
        "rating": r.rating,
        "price_band": r.price_band,
        "is_open": r.is_open,
        "open_hours": r.open_hours,
        "distance_km": round(distance_to(profile, r), 1),
        "delivers_to_you": r.city == profile.city,
    }


def dish_view(d: Dish, eta: int | None = None) -> dict:
    view = {
        "dish_id": d.id,
        "name": d.name,
        "price": d.price,
        "veg_type": d.veg_type,
        "jain_friendly": d.jain_friendly,
        "spice_level": d.spice_level,
        "allergens": list(d.allergens or []),
        "prep_minutes": d.prep_minutes,
        "rating": d.rating,
    }
    if eta is not None:
        view["eta_minutes"] = eta
        view["total_with_delivery"] = d.price + geo.DELIVERY_FEE
    return view


def safety_warnings(allergens: list[str]) -> list[str]:
    return [
        f"'{a}' is not labelled in our dish data. Dishes named after it are blocked, "
        f"but others may still contain it. Please check with the restaurant."
        for a in unknown_allergens(allergens)
    ]
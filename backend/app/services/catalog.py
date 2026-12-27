"""search_restaurants and get_menu. The user's city, diet and allergens
are applied automatically: the caller cannot switch them off."""
import re
from collections import Counter, defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Dish, Restaurant, User
from app.services import geo
from app.services.common import (dish_view, distance_to, get_cart, remember_allergens,
                                 restaurant_view, safety_warnings)
from app.services.errors import ServiceError
from app.services.rules import dish_problem, effective_allergens

MAX_RESTAURANTS = 10
DISHES_PER_RESTAURANT = 5

# Why a dish was left out, in words the LLM can repeat to the user.
_EXCLUDED_KEY = {
    "RESTAURANT_CLOSED": "closed_restaurant",
    "OUT_OF_DELIVERY_AREA": "other_city",
    "ALLERGEN_CONFLICT": "allergen",
    "DIET_CONFLICT": "diet",
}
_STOPWORDS = {"a", "an", "the", "some", "something", "food", "dish", "dishes", "order",
              "me", "for", "with", "and", "please", "want", "get", "i"}


def _words(text: str) -> list[str]:
    """'Paneer Biryanis' -> ['paneer', 'biryani'] (lowercase, simple plural removal)."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [w[:-1] if len(w) > 4 and w.endswith("s") else w for w in words]


# Plain words for each reason a dish was left out.
_REASON_WORDS = {
    "allergen": "contain your allergens ({allergens})",
    "diet": "don't fit your {diet} diet",
    "not_veg": "are not veg",
    "closed_restaurant": "are at restaurants that are closed now",
    "other_city": "are in another city",
    "not_spicy_enough": "are not spicy enough",
    "too_spicy": "are too spicy",
    "over_price": "are over your price limit",
    "low_rating": "are rated too low",
    "too_slow": "take too long to arrive",
}


def _why_nothing(what: str | None, city: str, excluded: Counter, allergens: list[str],
                 diet: str) -> str:
    """Explain an empty search in words the agent can repeat to the user."""
    what = f"'{what}'" if what else "matching"
    if not excluded:
        return (f"No restaurant in {city} has {what} dishes at all. "
                f"Tell the user it is not available in {city} and offer something close.")
    total = sum(excluded.values())
    reasons = "; ".join(
        f"{n} " + _REASON_WORDS.get(key, key).format(allergens=", ".join(allergens) or "none",
                                                    diet=diet)
        for key, n in excluded.most_common())
    return (f"{total} {what} dishes exist in {city} but none can be offered: {reasons}. "
            f"Tell the user this reason plainly, then offer a safe alternative.")


def search_restaurants(db: Session, user: User, *, query: str | None = None,
                       cuisine: str | None = None, veg_only: bool = False,
                       max_price: int | None = None, max_total: int | None = None,
                       min_rating: float | None = None, max_eta: int | None = None,
                       min_spice: int | None = None, max_spice: int | None = None,
                       avoid_allergens: list[str] | None = None) -> dict:
    profile = user.profile
    cart = get_cart(db, user, lock=True)
    remember_allergens(cart, avoid_allergens)

    restaurants = {r.id: r for r in db.scalars(
        select(Restaurant).where(Restaurant.city == profile.city))}
    dishes = db.scalars(select(Dish).where(Dish.restaurant_id.in_(list(restaurants)))).all()

    query_words = [w for w in _words(query or "") if w not in _STOPWORDS]
    excluded: Counter = Counter()
    matches: dict[str, list[tuple[Dish, int]]] = defaultdict(list)

    for d in dishes:
        r = restaurants[d.restaurant_id]
        # 1. Does it match what was asked for at all?
        if query_words:
            haystack = set(_words(f"{d.name} {r.name} {r.cuisine}"))
            if not all(w in haystack for w in query_words):
                continue
        if cuisine and cuisine.strip().lower() != r.cuisine.lower():
            continue
        # 2. Safety rules (same function as add_to_cart and place_order).
        problem = dish_problem(profile=profile, cart=cart, dish=d, restaurant=r)
        if problem:
            excluded[_EXCLUDED_KEY[problem[0]]] += 1
            continue
        # 3. The user's preferences for this request.
        eta = geo.eta_minutes(d.prep_minutes, distance_to(profile, r))
        if veg_only and d.veg_type != "veg":
            excluded["not_veg"] += 1
        elif min_spice is not None and d.spice_level < min_spice:
            excluded["not_spicy_enough"] += 1
        elif max_spice is not None and d.spice_level > max_spice:
            excluded["too_spicy"] += 1
        elif max_price is not None and d.price > max_price:
            excluded["over_price"] += 1
        elif max_total is not None and d.price + geo.DELIVERY_FEE > max_total:
            excluded["over_price"] += 1
        elif min_rating is not None and r.rating < min_rating:
            excluded["low_rating"] += 1
        elif max_eta is not None and eta > max_eta:
            excluded["too_slow"] += 1
        else:
            matches[r.id].append((d, eta))

    results = []
    for rid, found in matches.items():
        r = restaurants[rid]
        found.sort(key=lambda pair: (-pair[0].rating, pair[1]))
        view = restaurant_view(r, profile)
        view["best_eta_minutes"] = min(eta for _, eta in found)
        view["matching_dishes"] = len(found)
        view["dishes"] = [dish_view(d, eta) for d, eta in found[:DISHES_PER_RESTAURANT]]
        results.append(view)
    results.sort(key=lambda v: (-v["rating"], v["best_eta_minutes"]))

    allergens = effective_allergens(profile, cart)
    response = {
        "ok": True,
        "city": profile.city,
        "diet": profile.diet,
        "allergens_avoided": allergens,
        "delivery_fee": geo.DELIVERY_FEE,
        "count": len(results),
        "restaurants": results[:MAX_RESTAURANTS],
        "excluded": dict(excluded),
        "warnings": safety_warnings(allergens),
    }
    if not results:
        response["message"] = _why_nothing(query or cuisine, profile.city, excluded,
                                           allergens, profile.diet)
    db.commit()
    return response


def get_menu(db: Session, user: User, restaurant_id: str) -> dict:
    profile = user.profile
    r = db.get(Restaurant, (restaurant_id or "").strip().upper())
    if r is None:
        raise ServiceError("NOT_FOUND", f"No restaurant with id '{restaurant_id}'")
    cart = get_cart(db, user)
    travel = geo.travel_minutes(distance_to(profile, r))

    dishes = []
    for d in db.scalars(select(Dish).where(Dish.restaurant_id == r.id).order_by(Dish.id)):
        view = dish_view(d, d.prep_minutes + travel)
        problem = dish_problem(profile=profile, cart=cart, dish=d, restaurant=r)
        view["can_order"] = problem is None
        view["blocked_reason"] = problem[1] if problem else None
        dishes.append(view)

    allergens = effective_allergens(profile, cart)
    return {"ok": True, "restaurant": restaurant_view(r, profile), "dishes": dishes,
            "warnings": safety_warnings(allergens)}
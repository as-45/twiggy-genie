# every per dish rule lives in one function dish_problem() : search,add to cart,preview, and place to call it 

"""Every per-dish safety rule lives here. Search, cart, preview and
place_order all call dish_problem(), so the rules can never drift apart."""
from app.models import Cart, Dish, Profile, Restaurant
from app.services.normalize import unknown_allergens

HIGH_VALUE_LIMIT = 2000  # strictly above this, place_order needs a second confirmation

DIET_ALLOWS = {
    "veg": {"veg"},
    "eggetarian": {"veg", "egg"},
    "jain": {"veg"},              # plus jain_friendly, checked below
    "nonveg": {"veg", "egg", "nonveg"},
}
_VEG_TYPE_WORDS = {"veg": "vegetarian", "egg": "contains egg", "nonveg": "non-vegetarian"}


def effective_allergens(profile: Profile, cart: Cart | None) -> list[str]:
    """Profile allergens plus any the user mentioned only in chat."""
    extra = cart.extra_allergens if cart is not None else []
    return sorted(set(profile.allergens or []) | set(extra or []))


def allergen_problem(allergens: list[str], dish: Dish) -> str | None:
    hit = sorted(set(allergens) & set(dish.allergens or []))
    if hit:
        return f"{dish.name} contains {', '.join(hit)}"
    # Allergens the data doesn't label (e.g. fish): block dishes named after them.
    name = dish.name.lower()
    for allergen in unknown_allergens(allergens):
        word = allergen.replace("_", " ")
        if word in name:
            return f"{dish.name} may contain {word}, which our dish data does not label"
    return None


def diet_problem(diet: str, dish: Dish) -> str | None:
    if dish.veg_type not in DIET_ALLOWS[diet]:
        return f"{dish.name} is {_VEG_TYPE_WORDS.get(dish.veg_type, dish.veg_type)}, which a {diet} diet does not allow"
    if diet == "jain" and not dish.jain_friendly:
        return f"{dish.name} is not Jain-friendly"
    return None


def dish_problem(*, profile: Profile, cart: Cart | None, dish: Dish,
                 restaurant: Restaurant) -> tuple[str, str] | None:
    """Returns (CODE, message) for the first rule this dish breaks, or None.
    Order matters: the most serious reason is reported first."""
    if not restaurant.is_open:
        return "RESTAURANT_CLOSED", f"{restaurant.name} is closed right now"
    if restaurant.city != profile.city:
        return ("OUT_OF_DELIVERY_AREA",
                f"{restaurant.name} is in {restaurant.city}, but you are in {profile.city}")
    problem = allergen_problem(effective_allergens(profile, cart), dish)
    if problem:
        return "ALLERGEN_CONFLICT", problem
    problem = diet_problem(profile.diet, dish)
    if problem:
        return "DIET_CONFLICT", problem
    return None
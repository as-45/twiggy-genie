# turns messy input to clean , standard values

import re

# City centre coordinates. Users give a city, not a map pin,
# so the city centre stands in for their address when working out ETA.
CITY_CENTRES = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}

CITY_ALIASES = {
    "bengaluru": "Bengaluru", "bangalore": "Bengaluru",
    "mumbai": "Mumbai", "bombay": "Mumbai",
    "delhi": "Delhi", "new delhi": "Delhi",
    "hyderabad": "Hyderabad",
    "chennai": "Chennai", "madras": "Chennai",
    "pune": "Pune", "poona": "Pune",
}

DIETS = ("veg", "eggetarian", "jain", "nonveg")

DIET_ALIASES = {
    "veg": "veg", "vegetarian": "veg",
    "eggetarian": "eggetarian", "egg": "eggetarian",
    "jain": "jain",
    "nonveg": "nonveg", "non_veg": "nonveg", "non-veg": "nonveg",
    "non veg": "nonveg", "nonvegetarian": "nonveg", "non-vegetarian": "nonveg",
}

# The 7 allergen labels used in the dataset.
KNOWN_ALLERGENS = {"peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish"}

# Other spellings, mapped to dataset labels. "nuts" maps to BOTH
# peanut and tree_nut, because we can't tell which the user meant,
# and blocking both is the safe choice.
ALLERGEN_ALIASES = {
    "peanut": ["peanut"], "peanuts": ["peanut"],
    "groundnut": ["peanut"], "groundnuts": ["peanut"],
    "tree_nut": ["tree_nut"], "tree_nuts": ["tree_nut"],
    "treenut": ["tree_nut"], "treenuts": ["tree_nut"],
    "cashew": ["tree_nut"], "cashews": ["tree_nut"], "kaju": ["tree_nut"],
    "almond": ["tree_nut"], "almonds": ["tree_nut"], "badam": ["tree_nut"],
    "walnut": ["tree_nut"], "walnuts": ["tree_nut"],
    "pistachio": ["tree_nut"], "pistachios": ["tree_nut"],
    "nut": ["peanut", "tree_nut"], "nuts": ["peanut", "tree_nut"],
    "dairy": ["dairy"], "milk": ["dairy"], "lactose": ["dairy"],
    "gluten": ["gluten"], "wheat": ["gluten"],
    "soy": ["soy"], "soya": ["soy"], "soybean": ["soy"], "soybeans": ["soy"],
    "egg": ["egg"], "eggs": ["egg"],
    "shellfish": ["shellfish"], "prawn": ["shellfish"], "prawns": ["shellfish"],
    "shrimp": ["shellfish"], "crab": ["shellfish"], "lobster": ["shellfish"],
}


def _key(value: str) -> str:
    """' Tree-Nuts ' -> 'tree_nuts'"""
    return re.sub(r"[\s\-]+", "_", value.strip().lower())


def normalize_city(value: str) -> str:
    city = CITY_ALIASES.get(value.strip().lower())
    if city is None:
        raise ValueError(f"city must be one of {', '.join(CITY_CENTRES)} (got '{value}')")
    return city


def normalize_diet(value: str) -> str:
    diet = DIET_ALIASES.get(value.strip().lower())
    if diet is None:
        raise ValueError(f"diet must be one of {', '.join(DIETS)} (got '{value}')")
    return diet


def normalize_allergens(values: list[str]) -> list[str]:
    """Returns a sorted list with no repeats. Unknown allergens such as
    'fish' are KEPT, never dropped, so later code can flag them."""
    result: set[str] = set()
    for raw in values:
        if not isinstance(raw, str) or not raw.strip():
            continue
        key = _key(raw)
        result.update(ALLERGEN_ALIASES.get(key, [key]))
    return sorted(result)


def unknown_allergens(values: list[str]) -> list[str]:
    """Allergens the dataset doesn't label, so we can't check them per dish."""
    return sorted(a for a in values if a not in KNOWN_ALLERGENS)
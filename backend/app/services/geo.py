#has the distance,travel time,eta, and delivery fee

import math

DELIVERY_FEE = 25        # flat, in rupees
ROAD_FACTOR = 1.3        # roads are longer than a straight line
AVG_SPEED_KMPH = 25      # city traffic


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Straight-line distance on the Earth's surface (haversine formula)."""
    p = math.pi / 180
    a = (math.sin((lat2 - lat1) * p / 2) ** 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lng2 - lng1) * p / 2) ** 2)
    return 6371 * 2 * math.asin(math.sqrt(a))


def travel_minutes(km: float) -> int:
    return max(1, math.ceil(km * ROAD_FACTOR / AVG_SPEED_KMPH * 60))


def eta_minutes(prep_minutes: int, km: float) -> int:
    """The brief's rule: delivery ETA = prep time + distance-based travel time."""
    return prep_minutes + travel_minutes(km)
"""
ETA calculation service.
Formula (documented & deterministic):
    estimated_delivery_min = prep_time_min + ceil(distance_km * MINUTES_PER_KM + TRAFFIC_BUFFER_MIN)
"""
import math

MINUTES_PER_KM = 3.2
TRAFFIC_BUFFER_MIN = 4


def calculate_travel_time_min(distance_km: float) -> int:
    dist = max(0.0, float(distance_km))
    return int(math.ceil(dist * MINUTES_PER_KM + TRAFFIC_BUFFER_MIN))


def calculate_delivery_eta_min(prep_time_min: int, distance_km: float) -> int:
    prep = max(0, int(prep_time_min))
    return prep + calculate_travel_time_min(distance_km)

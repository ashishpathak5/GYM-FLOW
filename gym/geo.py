"""Pure-Python geographic distance helpers for geofence attendance."""

import math

# === GEOFENCE DISTANCE (HAVERSINE) ===
# Earth radius in meters (6,371,000 m); the final multiplication returns meters.
EARTH_RADIUS_METERS = 6_371_000.0


# --- Convert GPS coordinates, apply the Haversine formula, and return meters ---
def haversine_distance(lat1, lon1, lat2, lon2):
    """Calculate great-circle distance in meters between two WGS84 coordinates."""
    # Trigonometry uses radians, so convert each latitude and longitude first.
    lat1_rad = math.radians(float(lat1))
    lon1_rad = math.radians(float(lon1))
    lat2_rad = math.radians(float(lat2))
    lon2_rad = math.radians(float(lon2))

    delta_lat = lat2_rad - lat1_rad
    delta_lon = lon2_rad - lon1_rad

    sin_half_lat = math.sin(delta_lat / 2.0)
    sin_half_lon = math.sin(delta_lon / 2.0)
    # Calculate "a", the squared half-chord length in the Haversine formula.
    a = (
        sin_half_lat * sin_half_lat
        + math.cos(lat1_rad) * math.cos(lat2_rad) * sin_half_lon * sin_half_lon
    )
    # Clamp "a" to [0.0, 1.0] before taking square roots.
    a = min(1.0, max(0.0, a))
    # Calculate "c", the central angle between the two points.
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    # Multiply the angle by Earth's radius to return the distance in meters.
    return EARTH_RADIUS_METERS * c

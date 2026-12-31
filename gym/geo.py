"""Pure-Python geographic distance helpers for geofence attendance."""

import math

# === GEOFENCE DISTANCE (HAVERSINE) ===
# Mean radius of Earth in meters. Change unit scaling here if km/miles are ever needed.
EARTH_RADIUS_METERS = 6_371_000.0


# Computes great-circle distance in meters between GPS point (lat1, lon1) and gym (lat2, lon2).
def haversine_distance(lat1, lon1, lat2, lon2):
    """Calculate great-circle distance in meters between two WGS84 coordinates."""
    lat1_rad = math.radians(float(lat1))
    lon1_rad = math.radians(float(lon1))
    lat2_rad = math.radians(float(lat2))
    lon2_rad = math.radians(float(lon2))

    delta_lat = lat2_rad - lat1_rad
    delta_lon = lon2_rad - lon1_rad

    sin_half_lat = math.sin(delta_lat / 2.0)
    sin_half_lon = math.sin(delta_lon / 2.0)
    # Haversine formula: a = sin²(Δlat/2) + cos(lat1)·cos(lat2)·sin²(Δlon/2)
    a = (
        sin_half_lat * sin_half_lat
        + math.cos(lat1_rad) * math.cos(lat2_rad) * sin_half_lon * sin_half_lon
    )
    # Clamp floating-point rounding drift into [0, 1] before sqrt.
    a = min(1.0, max(0.0, a))
    central_angle = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return EARTH_RADIUS_METERS * central_angle

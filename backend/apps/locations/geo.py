import math

# Haversine great-circle distance — server-side mirror of
# frontend/student-app/src/lib/geo.ts's haversineDistanceMeters(), kept
# deliberately simple (no geopy/GDAL dependency) since this is only ever
# used over campus-scale (few-km) distances where the spherical-earth
# approximation is more than accurate enough. No external routing API,
# consistent with this project's Leaflet/OSM-over-Google-Maps precedent.
EARTH_RADIUS_KM = 6371


def haversine_km(a, b):
    """a, b are (lat, lng) tuples/pairs of floats or Decimals."""
    lat1, lng1 = float(a[0]), float(a[1])
    lat2, lng2 = float(b[0]), float(b[1])
    to_rad = math.radians
    d_lat = to_rad(lat2 - lat1)
    d_lng = to_rad(lng2 - lng1)
    sin_d_lat = math.sin(d_lat / 2)
    sin_d_lng = math.sin(d_lng / 2)
    h = sin_d_lat ** 2 + math.cos(to_rad(lat1)) * math.cos(to_rad(lat2)) * sin_d_lng ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))

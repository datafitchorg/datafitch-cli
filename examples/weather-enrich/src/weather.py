"""The Open-Meteo archive API: building requests, reading answers, and a stand-in for tests.

Keeping the parsing here, separate from the call, means tests exercise the same parsing code as a
real run: only where the answer comes from differs.
"""
import datetime

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
DAILY = ["temperature_2m_max", "temperature_2m_min", "precipitation_sum"]
COLUMNS = ["temp_max_c", "temp_min_c", "precipitation_mm"]


def query(lat, lon, start, end):
    return {
        "latitude": lat,
        "longitude": lon,
        "start_date": start,
        "end_date": end,
        "daily": ",".join(DAILY),
        "timezone": "UTC",
    }


def daily_values(lat, lon, answer):
    """{(lat, lon, 'YYYY-MM-DD'): (max, min, precipitation)} from one API answer."""
    daily = (answer or {}).get("daily") or {}
    days = daily.get("time") or []
    series = [daily.get(name) or [None] * len(days) for name in DAILY]
    return {(lat, lon, d): tuple(s[i] for s in series) for i, d in enumerate(days)}


def sample_response(lat, lon, start, end):
    """An answer shaped like the API's, with made-up values that depend only on the inputs."""
    first = datetime.date.fromisoformat(start)
    count = (datetime.date.fromisoformat(end) - first).days + 1
    days = [(first + datetime.timedelta(days=i)).isoformat() for i in range(count)]
    base = round(30 - abs(lat) / 3, 1)
    return {
        "daily": {
            "time": days,
            "temperature_2m_max": [round(base + i, 1) for i in range(count)],
            "temperature_2m_min": [round(base - 8 + i, 1) for i in range(count)],
            "precipitation_sum": [round((i * 1.5) % 4, 1) for i in range(count)],
        }
    }

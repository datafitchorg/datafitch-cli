"""Daily weather: adds temperature and rainfall for each place and date.

Shows a block that calls an HTTPS API through ctx.http (only to the host in permissions.network),
batches its calls, and answers from fixed data in tests, which run without the network.
"""
import pandas as pd
from datafitch_sdk import Context, PluginError

import weather  # src/weather.py: a second module of this plugin


def run(inputs: dict, config: dict, ctx: Context) -> pd.DataFrame:
    df = inputs["rows"].copy()
    lat = pd.to_numeric(df["latitude"], errors="coerce").round(2)
    lon = pd.to_numeric(df["longitude"], errors="coerce").round(2)
    day = pd.to_datetime(df["date"], errors="coerce").dt.strftime("%Y-%m-%d")

    bad = lat.isna() | lon.isna() | day.isna()
    if bad.any():
        ctx.log.warning("%d rows have no usable latitude, longitude or date; they get empty weather", int(bad.sum()))

    # One call per place, covering every date that place needs.
    places = pd.DataFrame({"lat": lat, "lon": lon, "day": day})[~bad].groupby(["lat", "lon"])["day"].agg(["min", "max"])
    limit = int(config.get("maxPlaces", 50))
    if len(places) > limit:
        raise PluginError("The input has %d places; this block is set to call the API for at most %d." % (len(places), limit))

    found = {}
    for (place_lat, place_lon), span in places.iterrows():
        if ctx.test_run:
            answer = weather.sample_response(place_lat, place_lon, span["min"], span["max"])
        else:
            answer = ctx.http.get_json(weather.ARCHIVE_URL, params=weather.query(place_lat, place_lon, span["min"], span["max"]))
        found.update(weather.daily_values(place_lat, place_lon, answer))
    ctx.log.info("looked up %d places, %d place-days", len(places), len(found))

    keys = list(zip(lat, lon, day))
    for i, column in enumerate(weather.COLUMNS):
        df[column] = [found.get(k, (None, None, None))[i] for k in keys]
    return df

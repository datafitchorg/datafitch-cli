# Daily weather

Adds the day's highest and lowest temperature (°C) and total rainfall (mm) for each place and date,
from the [Open-Meteo](https://open-meteo.com) historical weather archive. No API key is needed.

Places are rounded to two decimal places (about 1 km), and the block makes one call per place, for
all of that place's dates at once.

## Input

`latitude`, `longitude` and `date`, plus any other columns, which are passed through. Rows with a
missing or unreadable value get empty weather and a warning in the log.

## Settings

| Setting | |
|---|---|
| Most places per run | Stops the run when the input has more distinct places than this (default 50), to keep the number of API calls in check. |

## Network

This block calls `archive-api.open-meteo.com` only. Open-Meteo's free API is for non-commercial use;
see their terms before using it in production.

## Tests

Tests run without the network, so the block answers from made-up values in tests
(`ctx.test_run`). Try real values with:

    datafitch plugin run --input rows=tests/fixtures/basic/inputs/rows.csv

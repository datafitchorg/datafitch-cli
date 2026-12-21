"""Keep latest per key: one row per key, chosen by a date or number column.

Typical use: an export or change feed that repeats a record each time it changes.
"""
import pandas as pd
from datafitch_sdk import Context, PluginError


def run(inputs: dict, config: dict, ctx: Context) -> pd.DataFrame:
    df = inputs["rows"]
    keys = list(config.get("keys") or [])
    order = list(config.get("orderBy") or [])
    if len(order) != 1:
        raise PluginError("Pick exactly one 'Order by' column (got %d)." % len(order))
    missing = [c for c in keys + order if c not in df.columns]
    if missing:
        raise PluginError("The input has no column(s): %s" % ", ".join(missing))

    # CSV inputs arrive as text; compare dates as dates and numbers as numbers, not as strings,
    # so that "2024-10-02" > "2024-9-30" and 10 > 9.
    sort_key = _comparable(df[order[0]])

    # A stable sort keeps the input order among equal values, so ties are decided by position.
    ordered = df.assign(_df_sort=sort_key).sort_values("_df_sort", kind="mergesort", na_position="first")
    keep = "first" if config.get("keep") == "earliest" else "last"
    result = ordered.drop_duplicates(subset=keys, keep=keep).sort_index().drop(columns="_df_sort")

    ctx.log.info("kept %d of %d rows (%d duplicates removed)", len(result), len(df), len(df) - len(result))
    return result


def _comparable(column: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(column) or pd.api.types.is_datetime64_any_dtype(column):
        return column
    as_number = pd.to_numeric(column, errors="coerce")
    if as_number.notna().sum() == column.notna().sum():
        return as_number
    as_date = pd.to_datetime(column, errors="coerce", utc=True)
    if as_date.notna().sum() == column.notna().sum():
        return as_date
    return column.astype(str)

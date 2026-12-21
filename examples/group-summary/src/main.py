"""Group summary: one row per group with count, total and average.

Shows a block whose output has its own fixed columns (outputs.schema.columns) instead of passing
the input's through: later blocks can rely on the same four columns whatever the input looks like.
"""
import pandas as pd
from datafitch_sdk import Context, PluginError

OUTPUT = ["group_name", "row_count", "total", "average"]


def run(inputs: dict, config: dict, ctx: Context) -> pd.DataFrame:
    df = inputs["rows"]
    groups = list(config.get("groupBy") or [])
    value = list(config.get("value") or [])
    if not groups:
        raise PluginError("Pick at least one 'Group by' column.")
    if len(value) != 1:
        raise PluginError("Pick exactly one value column (got %d)." % len(value))
    value = value[0]
    missing = [c for c in groups + [value] if c not in df.columns]
    if missing:
        raise PluginError("The input has no column(s): %s" % ", ".join(missing))

    numbers = pd.to_numeric(df[value], errors="coerce")
    unreadable = int((numbers.isna() & df[value].notna()).sum())
    if unreadable:
        ctx.log.warning("%d values in '%s' are not numbers and are left out of the totals", unreadable, value)

    # Built column by column: DataFrame.agg(" / ".join, axis=1) returns a frame, not a series, on an
    # empty input. Empty cells become "", not "nan".
    names = df[groups[0]].fillna("").astype(str)
    for column in groups[1:]:
        names = names + " / " + df[column].fillna("").astype(str)
    summary = (
        pd.DataFrame({"group_name": names, "v": numbers})
        .groupby("group_name", sort=True)["v"]
        .agg(row_count="size", total="sum", average="mean")
        .reset_index()
    )
    if config.get("includeTotal") and len(df):
        summary.loc[len(summary)] = ["(all)", len(df), numbers.sum(), numbers.mean()]

    # Fix the types explicitly: an empty input would otherwise come back with object columns.
    return summary.astype({"group_name": "string", "row_count": "int64", "total": "float64", "average": "float64"})[OUTPUT]

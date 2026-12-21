"""Email check: marks or drops rows whose e-mail address is malformed.

A "quality" block: it never changes values, only adds a flag (or removes rows), so it is safe to put
in front of anything that sends e-mail.
"""
import re

import pandas as pd
from datafitch_sdk import Context, PluginError

# Deliberately simple: one "@", something before it, and a dot in the domain. Strict RFC 5322
# checking rejects addresses that real mail servers accept; this catches typos and junk.
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s.]+$")


def run(inputs: dict, config: dict, ctx: Context) -> pd.DataFrame:
    df = inputs["rows"].copy()
    column = _one_column(config.get("column"))
    if column not in df.columns:
        raise PluginError("The input has no column '%s'. Pick the e-mail column in the settings." % column)

    # Empty cells arrive as NaN: treat them as "no address", which is not valid.
    addresses = df[column].fillna("").astype(str).str.strip()
    df["valid_email"] = addresses.map(lambda a: bool(EMAIL.match(a)))

    bad = int((~df["valid_email"]).sum())
    ctx.log.info("%d of %d rows have a malformed e-mail address", bad, len(df))

    if config.get("onInvalid") == "drop":
        df = df[df["valid_email"]]
    return df


def _one_column(value):
    """A `columns` setting arrives as a list of names; this block needs exactly one."""
    names = value if isinstance(value, list) else [value] if value else []
    if len(names) != 1:
        raise PluginError("Pick exactly one e-mail column (got %d)." % len(names))
    return names[0]

"""Currency convert: amounts in many currencies to one, with rates from a second input.

Shows a block with two inputs, a pipeline variable as a fallback setting, and a choice between
warning and failing on bad data.
"""
import pandas as pd
from datafitch_sdk import Context, PluginError


def run(inputs: dict, config: dict, ctx: Context) -> pd.DataFrame:
    df = inputs["rows"].copy()
    target = (config.get("target") or ctx.variable("Reporting currency") or "USD").strip().upper()

    rates = _rate_table(inputs["rates"])
    rates[target] = 1.0  # converting a currency to itself needs no rate

    codes = df["currency"].fillna("").astype(str).str.strip().str.upper()
    rate = codes.map(rates)

    missing = sorted(set(codes[rate.isna()]))
    if missing:
        message = "No rate to %s for: %s" % (target, ", ".join(c or "(empty)" for c in missing))
        if config.get("onMissingRate") == "fail":
            raise PluginError(message)
        ctx.log.warning("%s. Those rows get an empty amount_converted.", message)

    amount = pd.to_numeric(df["amount"], errors="coerce")
    df["amount_converted"] = (amount * rate).round(int(config.get("decimals", 2)))
    df["target_currency"] = target
    return df


def _rate_table(rates: pd.DataFrame) -> dict:
    codes = rates["currency"].astype(str).str.strip().str.upper()
    values = pd.to_numeric(rates["rate"], errors="coerce")
    duplicated = sorted(set(codes[codes.duplicated()]))
    if duplicated:
        raise PluginError("The rates input lists these currencies more than once: %s" % ", ".join(duplicated))
    return dict(zip(codes, values))

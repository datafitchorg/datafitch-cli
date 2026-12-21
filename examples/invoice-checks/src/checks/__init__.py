"""The checks, one class each. To add one: subclass Check in a module here, and list it below."""
from .amounts import AmountLimit, PositiveAmount
from .base import Check
from .dates import DueAfterIssued
from .currency import KnownCurrency

__all__ = ["Check", "checks_for"]


def checks_for(config: dict) -> list:
    """Every check, set up from the block's settings. Raises ValueError for a setting that makes no sense."""
    limit = float(config.get("maxAmount", 10000))
    if limit <= 0:
        raise ValueError("'Largest normal amount' must be more than 0, not %g." % limit)
    codes = [c.strip().upper() for c in str(config.get("currencies") or "").split(",") if c.strip()]
    if not codes:
        raise ValueError("List at least one accepted currency, e.g. USD,EUR.")
    return [PositiveAmount(), AmountLimit(limit), KnownCurrency(codes), DueAfterIssued()]

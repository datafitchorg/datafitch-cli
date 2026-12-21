import pandas as pd

from .base import Check


def numbers(column: pd.Series) -> pd.Series:
    """Amounts as numbers; text that is not a number becomes NaN."""
    return pd.to_numeric(column, errors="coerce")


class PositiveAmount(Check):
    name = "positive amount"

    def problems(self, invoices):
        amount = numbers(invoices["amount"])
        return self.where(amount.isna(), "amount is missing or not a number").combine_first(
            self.where(amount <= 0, "amount is not positive"))


class AmountLimit(Check):
    name = "amount limit"

    def __init__(self, limit: float):
        self.limit = limit

    def problems(self, invoices):
        return self.where(numbers(invoices["amount"]) > self.limit, "amount is over %g" % self.limit)

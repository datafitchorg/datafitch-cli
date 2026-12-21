import pandas as pd

from .base import Check


class DueAfterIssued(Check):
    name = "dates"

    def problems(self, invoices):
        issued = pd.to_datetime(invoices["issued_date"], errors="coerce")
        due = pd.to_datetime(invoices["due_date"], errors="coerce")
        return self.where(issued.isna() | due.isna(), "a date is missing or unreadable").combine_first(
            self.where(due < issued, "due before it was issued"))

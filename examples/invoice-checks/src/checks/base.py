"""What every check provides."""
from abc import ABC, abstractmethod

import pandas as pd


class Check(ABC):
    #: Short name, shown in the run log.
    name = "check"

    @abstractmethod
    def problems(self, invoices: pd.DataFrame) -> pd.Series:
        """One entry per invoice: a description of the problem, or None when there is none."""

    @staticmethod
    def where(mask: pd.Series, message) -> pd.Series:
        """`message` (a string, or a series of strings) where mask is True, None elsewhere."""
        return pd.Series(message, index=mask.index).where(mask.fillna(False).astype(bool), None)

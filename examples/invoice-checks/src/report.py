"""Collects each check's findings and turns them into the output columns."""
import pandas as pd

from checks.base import Check  # a module importing from a package: any order works


class IssueReport:
    def __init__(self, index: pd.Index):
        self.issues = pd.Series([[] for _ in range(len(index))], index=index, dtype=object)
        self.counts = {}

    def add(self, check: Check, problems: pd.Series) -> None:
        found = problems.dropna()
        self.counts[check.name] = len(found)
        for i, message in found.items():
            self.issues[i].append(message)

    def summary(self) -> str:
        return ", ".join("%s: %d" % (name, n) for name, n in self.counts.items())

    def attach(self, invoices: pd.DataFrame) -> pd.DataFrame:
        out = invoices.copy()
        out["issue_count"] = self.issues.map(len).astype("int64")
        out["issues"] = self.issues.map("; ".join)
        return out

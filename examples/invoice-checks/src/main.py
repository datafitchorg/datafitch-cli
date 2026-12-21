"""Invoice checks: runs a set of checks on each invoice and lists the problems.

Shows a plugin split across several files: a package of check classes (src/checks/), a separate
report module (src/report.py), and modules that import each other.
"""
import pandas as pd
from datafitch_sdk import Context, PluginError

from checks import checks_for
from report import IssueReport


def run(inputs: dict, config: dict, ctx: Context) -> pd.DataFrame:
    invoices = inputs["invoices"]
    try:
        checks = checks_for(config)
    except ValueError as e:
        raise PluginError(str(e)) from None  # a setting the user can fix: say which and why

    report = IssueReport(invoices.index)
    for check in checks:
        report.add(check, check.problems(invoices))
    ctx.log.info("%s", report.summary())

    result = report.attach(invoices)
    if config.get("onlyProblems"):
        result = result[result["issue_count"] > 0]
    return result

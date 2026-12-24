"""
A check run's results, shaped like the server's conformance report so the two read the same.

A report is a list of checks, each ``{"id", "level", "status", "message"}`` plus ``file``,
``line`` or ``fixture`` where they apply. ``status`` is PASS, WARN, FAIL or SKIPPED. A level
passed when none of its checks failed.
"""
from .rules import L1, L2, L3

PASS, WARN, FAIL, SKIPPED = "PASS", "WARN", "FAIL", "SKIPPED"


class Report(object):
    def __init__(self):
        self.levels = []
        self.checks = []
        #: One entry per test case run: name, passed, error, columns, rows, totalRows, logs, differences;
        #: with several outputs also "outputs", one {name, label, columns, rows, totalRows, passed, differences} each.
        self.fixtures = []

    def add(self, level, check_id, status, message, file=None, line=None, fixture=None):
        check = {"id": check_id, "level": level, "status": status, "message": message}
        if file:
            check["file"] = file
        if line:
            check["line"] = line
        if fixture:
            check["fixture"] = fixture
        self.checks.append(check)
        return self

    def passes(self, level, check_id, message):
        return self.add(level, check_id, PASS, message)

    def fails(self, level, check_id, message):
        return self.add(level, check_id, FAIL, message)

    def warns(self, level, check_id, message):
        return self.add(level, check_id, WARN, message)

    def passed(self, level=None):
        """True when nothing failed (at ``level``, or anywhere)."""
        return not any(c["status"] == FAIL and (level is None or c["level"] == level) for c in self.checks)

    def count(self, status):
        return sum(1 for c in self.checks if c["status"] == status)

    def as_dict(self):
        return {
            "levels": list(self.levels),
            "checks": list(self.checks),
            "fixtures": list(self.fixtures),
            "passed": self.passed(),
            "failCount": self.count(FAIL),
            "warnCount": self.count(WARN),
            "passCount": self.count(PASS),
        }


LEVEL_NAMES = {L1: "plugin.yaml", L2: "Code", L3: "Tests"}

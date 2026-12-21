"""
Level 2: the code parses, defines its entry function, imports and calls only what is allowed, and
requirements.txt pins only packages the plugin runtime provides.

The code checks are lint_plugin.py, the same file the server runs (copied verbatim from the
platform). It runs in a child Python with -I, isolated mode, so nothing next to the plugin or on
PYTHONPATH is imported by the linter.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from importlib import resources

from . import rules
from .report import FAIL, Report
from .rules import L2

_PIN = re.compile(r"^([A-Za-z0-9_.-]+)\s*==\s*([0-9][0-9A-Za-z.]*)$")


def check(manifest, files, report=None, python=None):
    """Runs both level-2 checks and returns the report it added to."""
    r = report if report is not None else Report()
    requirements((files or {}).get("requirements.txt"), r)
    lint(manifest, files or {}, r, python=python)
    return r


def requirements(text, r):
    if not text or not text.strip():
        return
    ok = True
    for line_no, raw in enumerate(text.splitlines(), start=1):
        s = re.sub(r"#.*$", "", raw).strip()
        if not s:
            continue
        m = _PIN.match(s)
        if not m:
            r.add(L2, "requirements", FAIL, "'%s' is not pinned. Write name==version, e.g. pandas==2.2.2." % s, "requirements.txt", line_no)
            ok = False
            continue
        name = m.group(1).lower().replace("_", "-")
        if name not in rules.ALLOWED_PACKAGES:
            r.add(L2, "requirements", FAIL,
                  "'%s' is not available in the plugin runtime. Available: [%s]." % (name, ", ".join(sorted(rules.ALLOWED_PACKAGES))),
                  "requirements.txt", line_no)
            ok = False
    if ok:
        r.passes(L2, "requirements", "requirements.txt pins only packages the runtime provides.")


def lint(manifest, files, r, python=None):
    request = {
        "files": {k: v for k, v in files.items() if k.endswith(".py")},
        "entryFile": rules.entry_file(manifest),
        "entryFunction": rules.entry_function(manifest),
        "allowedModules": sorted(rules.ALLOWED_MODULES),
    }
    with tempfile.TemporaryDirectory(prefix="datafitch_lint_") as tmp:
        script = os.path.join(tmp, "lint_plugin.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write(resources.files("datafitch_cli").joinpath("lint_plugin.py").read_text(encoding="utf-8"))
        request_file = os.path.join(tmp, "request.json")
        with open(request_file, "w", encoding="utf-8") as f:
            json.dump(request, f)
        try:
            done = subprocess.run(
                [python or sys.executable, "-I", script, request_file],
                cwd=tmp,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=rules.LINT_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            r.fails(L2, "lint", "The static check could not run: %s" % e)
            return
    out = done.stdout.decode("utf-8", "replace").strip()
    if done.returncode != 0:
        r.fails(L2, "lint", "The static check could not run: %s" % out[:400])
        return
    # The JSON is the last line; anything before it is interpreter noise.
    try:
        findings = json.loads(out.splitlines()[-1])
    except (ValueError, IndexError):
        r.fails(L2, "lint", "The static check could not run: %s" % out[:400])
        return
    for f in findings:
        r.add(L2, f.get("id"), f.get("status"), f.get("message"), f.get("file"), f.get("line"))

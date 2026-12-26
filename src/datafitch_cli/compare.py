"""
Level 3: every test case is run and its output compared with the expected rows, and with the
output schema plugin.yaml declares.

A port of the server's fixture runner, with the same rules and messages:

- the returned columns must match outputs.schema (passthrough keeps every input column);
- a column's pandas dtype must fit its declared type, where pandas says enough to tell;
- values compare as text, except that empty, NaN and null are the same, numbers are equal within
  the tolerance (default 1e-9), true/false compare by value and a date equals the same date at
  midnight;
- at most 200 expected rows, and at most 10 differences are reported.
"""
import csv
import io
import json
import math
import re
from decimal import Decimal, InvalidOperation

from . import manifest as manifest_rules
from . import rules
from .report import FAIL, PASS, SKIPPED
from .rules import L3
from .runner import OUTPUTS_SCHEMA_MARKER, SCHEMA_MARKER, run

DEFAULT_TOLERANCE = 1e-9


def java_value(v):
    """A JSON value as the server's Java side turns it into text, so messages read the same."""
    if v is None:
        return None
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return _java_double(v)
    return str(v)


def _java_double(v):
    """Java's Double.toString: plain between 0.001 and 10^7, else d.dddE<n>; always a fraction digit."""
    if math.isnan(v):
        return "NaN"
    if math.isinf(v):
        return "Infinity" if v > 0 else "-Infinity"
    if v == 0:
        return "-0.0" if math.copysign(1.0, v) < 0 else "0.0"
    if 1e-3 <= abs(v) < 1e7:
        text = repr(v)
        return text if "." in text else text + ".0"
    # repr gives the shortest digits that round-trip, as Java does; only the layout differs.
    sign, digit_tuple, exponent = Decimal(repr(v)).as_tuple()
    all_digits = "".join(str(d) for d in digit_tuple)
    scientific = len(all_digits) + exponent - 1
    digits = all_digits.rstrip("0") or "0"
    return "%s%s.%sE%d" % ("-" if sign else "", digits[0], digits[1:] or "0", scientific)


def run_all(plugin_key, manifest, files, fixtures, report, python=None, only=None):
    """Runs every test case (or those named in ``only``) and adds a check for each."""
    selected = [f for f in fixtures or [] if not only or f.get("name") in only]
    if not selected:
        report.add(L3, "fixtures", SKIPPED, "No fixtures to run.")
        return
    for fixture in selected:
        report.fixtures.append(run_fixture(plugin_key, manifest, files, fixture, report, python=python))


def run_fixture(plugin_key, manifest, files, fixture, report, python=None):
    from .runner import with_column_names
    from . import rowcolumns
    # The output columns as this fixture's settings name them; rows of a list naming one column twice
    # are a difference of their own, said before the run's.
    clashes = rowcolumns.clashes(manifest, with_settings(manifest, fixture))
    manifest = with_column_names(manifest, with_settings(manifest, fixture))
    """Runs one test case and records a check for it; returns the case's result."""
    result = run(manifest, files, fixture.get("config") or {}, fixture.get("inputs") or {}, report_schema=True, python=python)
    out = {"name": fixture.get("name"), "passed": False}
    logs = []
    dtypes = None
    output_dtypes = {}
    for log in result.logs:
        kept = []
        for line in log.splitlines():
            if line.startswith(SCHEMA_MARKER):
                try:
                    dtypes = json.loads(line[len(SCHEMA_MARKER):])
                except ValueError:
                    kept.append(line)  # a malformed marker line is the plugin printing it
            elif line.startswith(OUTPUTS_SCHEMA_MARKER) and result.outputs is not None:
                try:
                    output_dtypes = json.loads(line[len(OUTPUTS_SCHEMA_MARKER):])
                except ValueError:
                    kept.append(line)
            else:
                kept.append(line)
        text = "\n".join(kept).strip()
        if text:
            logs.append(text)
    out.update({"logs": logs, "columns": result.columns, "rows": result.rows, "totalRows": result.total_rows, "actualSchema": dtypes})

    options = fixture.get("options") or {}
    expect_error = options.get("expectError")
    error_text = ((result.error or "") + "\n" + "\n".join(logs)).strip()
    name = fixture.get("name")
    if expect_error and str(expect_error).strip():
        if result.success:
            return _fail(report, out, name, "The run succeeded, but the fixture expects an error containing \"%s\"." % expect_error)
        if expect_error.lower() not in error_text.lower():
            return _fail(report, out, name, "The run failed, but not with an error containing \"%s\": %s" % (expect_error, last_line(error_text)))
        return _pass(report, out, name, "Failed as expected.")
    if not result.success:
        out["error"] = error_text
        return _fail(report, out, name, "The run failed: " + last_line(error_text))
    if result.no_result or (result.columns is None and not result.outputs):
        return _fail(report, out, name, "The run returned nothing.")

    if result.outputs is not None:
        return _compare_outputs(manifest, fixture, result, output_dtypes, report, out, name)
    differences = list(clashes)
    schema(manifest, fixture, result.columns, dtypes, differences)
    compare(fixture, result.columns, result.rows, result.total_rows, differences)
    if differences:
        out["differences"] = differences[: rules.MAX_DIFFERENCES]
        more = " (and %d more)" % (len(differences) - 1) if len(differences) > 1 else ""
        return _fail(report, out, name, "Output differs from expected: " + differences[0] + more)
    return _pass(report, out, name, "Output matches expected (%d rows)." % result.total_rows)


def _compare_outputs(manifest, fixture, result, output_dtypes, report, out, name):
    """mode: multiple. Each output against its own expected CSV and schema; differences start with the output's label."""
    resolved = {o["name"]: o for o in manifest_rules.declared_outputs(manifest, with_settings(manifest, fixture))}
    expected_outputs = fixture.get("expectedOutputs") or {}
    differences, summary, per_output = [], [], []
    for o in result.outputs:
        declared = resolved.get(o["name"]) or {"name": o["name"], "label": o["label"], "dynamic": o["dynamic"], "schema": None}
        key = manifest_rules.find_expected(expected_outputs, declared)
        mine = []
        dtypes = output_dtypes.get(o["name"]) if isinstance(output_dtypes, dict) else None
        schema(manifest, fixture, o["columns"], dtypes, mine, declared_schema=declared.get("schema"))
        if key is None:
            mine.append("no expected/%s.csv to compare with" % (o["label"] if o["dynamic"] else o["name"]))
        else:
            compare(fixture, o["columns"], o["rows"], o["totalRows"], mine, expected=expected_outputs[key])
        per_output.append({"name": o["name"], "label": o["label"], "columns": o["columns"], "rows": o["rows"],
                           "totalRows": o["totalRows"], "actualSchema": dtypes, "passed": not mine, "differences": mine[: rules.MAX_DIFFERENCES]})
        differences.extend("%s: %s" % (o["label"], d) for d in mine)
        summary.append("%s %d row%s" % (o["label"], o["totalRows"], "" if o["totalRows"] == 1 else "s"))
    out["outputs"] = per_output
    if differences:
        out["differences"] = differences[: rules.MAX_DIFFERENCES]
        more = " (and %d more)" % (len(differences) - 1) if len(differences) > 1 else ""
        return _fail(report, out, name, "Output differs from expected: " + differences[0] + more)
    return _pass(report, out, name, "Every output matches expected (%s)." % ", ".join(summary))


def with_settings(manifest, fixture):
    """A test case's settings with the declared defaults filled in, as the run used them."""
    from .runner import with_defaults

    return with_defaults(manifest, fixture.get("config") or {})


def schema(manifest, fixture, columns, dtypes, differences, declared_schema=None):
    """The returned columns against the declared ones; dtypes against declared types where pandas says enough.

    ``declared_schema`` is one output's own schema, with several outputs; otherwise outputs.schema.
    """
    s = ((manifest.get("outputs") or {}).get("schema")) if isinstance(manifest.get("outputs"), dict) else None
    if declared_schema is not None:
        s = declared_schema
    if not isinstance(s, dict):
        return
    returned = {c.lower() for c in columns}
    passthrough = s.get("passthrough")
    passthrough = passthrough if passthrough and str(passthrough).strip() else None
    declared = (s.get("add") if passthrough else s.get("columns")) or []
    for c in declared:
        if not isinstance(c, dict) or c.get("name") is None:
            continue
        if c["name"].lower() not in returned:
            differences.append("declared output column '%s' was not returned" % c["name"])
            continue
        dtype = _lookup(dtypes, c["name"]) if dtypes else None
        problem = type_problem(c.get("type"), dtype)
        if problem is not None:
            differences.append("column '%s' is declared %s but came back as pandas %s%s" % (c["name"], c.get("type"), dtype, problem))
    if passthrough:
        csv_text = (fixture.get("inputs") or {}).get(passthrough)
        for col in header(csv_text):
            if col.lower() not in returned:
                differences.append("input column '%s' of '%s' was not passed through" % (col, passthrough))
    else:
        allowed = {str(c.get("name")).lower() for c in declared if isinstance(c, dict)}
        for col in columns:
            if col.lower() not in allowed:
                differences.append("returned column '%s' is not in outputs.schema.columns and would be dropped" % col)


def type_problem(declared, dtype):
    """None when the dtype fits the declared type (or says too little to tell)."""
    if declared is None or dtype is None or dtype == "object":
        return None
    d = dtype.lower()
    is_int = d.startswith("int") or d.startswith("uint")
    is_float = d.startswith("float")
    is_bool = d.startswith("bool")
    is_time = d.startswith("datetime")
    kind = declared.upper()
    if kind in ("INTEGER", "LONG"):
        return None if (is_int or is_float) else " (expected an integer)"
    if kind == "DECIMAL":
        return None if (is_int or is_float) else " (expected a number)"
    if kind == "BOOLEAN":
        return None if is_bool else " (expected true/false)"
    if kind in ("DATE", "TIMESTAMP"):
        return None if is_time else " (expected a date/time)"
    return None


_FROM_FIXTURE = object()


def compare(fixture, columns, rows, total_rows, differences, expected=_FROM_FIXTURE):
    """The rows against the fixture's expected CSV, or against ``expected`` (one output's CSV) when given."""
    expected_text = fixture.get("expected") if expected is _FROM_FIXTURE else expected
    expected = parse_rows(expected_text)
    if len(expected) > rules.MAX_COMPARED_ROWS:
        differences.append("expected.csv has %d rows; fixtures are limited to %d" % (len(expected), rules.MAX_COMPARED_ROWS))
        return
    if total_rows != len(expected):
        differences.append("expected %d rows, got %d" % (len(expected), total_rows))
        return
    options = fixture.get("options") or {}
    tolerance = options.get("tolerance")
    tolerance = DEFAULT_TOLERANCE if tolerance is None else float(tolerance)
    ignored = {c.lower() for c in options.get("ignoreColumns") or []}

    expected_cols = header(expected_text) if not expected else list(expected[0].keys())
    actual_index = {c.lower(): i for i, c in enumerate(columns)}
    compared = []
    for col in expected_cols:
        if col.lower() in ignored:
            continue
        if col.lower() not in actual_index:
            differences.append("expected column '%s' is missing from the output" % col)
        else:
            compared.append(col)
    if differences:
        return

    want = [[row.get(col) for col in compared] for row in expected]
    got = [[java_value(row[actual_index[col.lower()]]) for col in compared] for row in rows or []]
    if options.get("ignoreOrder") is True:
        remaining = list(got)
        for i, w in enumerate(want):
            if len(differences) >= rules.MAX_DIFFERENCES:
                break
            match = next((j for j, g in enumerate(remaining) if row_equals(w, g, tolerance)), -1)
            if match < 0:
                differences.append("expected row %d %s has no match in the output" % (i + 1, _describe(compared, w)))
            else:
                remaining.pop(match)
        return
    for i, w in enumerate(want):
        if len(differences) >= rules.MAX_DIFFERENCES:
            break
        for c, col in enumerate(compared):
            if not value_equals(w[c], got[i][c], tolerance):
                differences.append("row %d, column '%s': expected %s, got %s" % (i + 1, col, show(w[c]), show(got[i][c])))


def row_equals(want, got, tolerance):
    return all(value_equals(w, g, tolerance) for w, g in zip(want, got))


def value_equals(expected, actual, tolerance):
    """Empty and null are the same (CSV cannot tell them apart); numbers within tolerance; booleans by value."""
    e = _blank_to_none(expected)
    a = _blank_to_none(actual)
    if e is None or a is None:
        return e is None and a is None
    if e == a:
        return True
    en, an = _number(e), _number(a)
    if en is not None and an is not None:
        return float(abs(en - an)) <= tolerance
    if _is_bool(e) and _is_bool(a):
        return e.lower() == a.lower()
    # A date the output wrote with a time of midnight (pandas Timestamp) still equals a bare date.
    if a.startswith(e) and re.fullmatch(r"[ T]00:00(:00(\.0+)?)?", a[len(e):]):
        return True
    return False


def _blank_to_none(s):
    if s is None:
        return None
    t = str(s).strip()
    return None if (not t or t.lower() in ("nan", "none", "null")) else t


def _number(s):
    # Java's BigDecimal reads plain and scientific numbers, not "Infinity" or "NaN".
    if s.lower() in ("infinity", "-infinity", "+infinity", "inf", "-inf", "+inf", "nan", "snan"):
        return None
    try:
        return Decimal(s)
    except (InvalidOperation, ValueError):
        return None


def _is_bool(s):
    return s.lower() in ("true", "false")


def parse_rows(text):
    """CSV text with a header row -> one dict per row; a missing trailing field is None."""
    if not text or not text.strip():
        return []
    reader = csv.reader(io.StringIO(text))
    try:
        names = next(reader)
    except StopIteration:
        return []
    out = []
    for record in reader:
        if not record:
            continue  # a blank line is no record, as the server's CSV reader treats it
        out.append({h: (record[i] if i < len(record) else None) for i, h in enumerate(names)})
    return out


def header(text):
    if not text or not text.strip():
        return []
    try:
        return next(csv.reader(io.StringIO(text)))
    except StopIteration:
        return []


def _lookup(dtypes, column):
    for k, v in dtypes.items():
        if k.lower() == column.lower():
            return v
    return None


def _describe(cols, vals):
    return "{" + ", ".join("%s=%s" % (c, show(v)) for c, v in zip(cols, vals)) + "}"


def show(v):
    if v is None:
        return "(empty)"
    return "'" + (v if len(v) <= 60 else v[:57] + "...") + "'"


def last_line(text):
    for line in reversed((text or "").strip().splitlines()):
        if line.strip():
            line = line.strip()
            return line if len(line) <= 300 else line[:297] + "..."
    return "(no output)"


def _pass(report, out, name, message):
    report.add(L3, "fixture", PASS, "Fixture '%s': %s" % (name, message), fixture=name)
    out["passed"] = True
    return out


def _fail(report, out, name, message):
    report.add(L3, "fixture", FAIL, "Fixture '%s': %s" % (name, message), fixture=name)
    out["passed"] = False
    return out

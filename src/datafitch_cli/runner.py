"""
Runs a plugin on CSV inputs, the way the DataFitch server runs a test case.

The server does not import a plugin: it writes one Python script that defines the SDK and the
plugin's modules in memory, reads each input with ``pandas.read_csv``, builds ``ctx``, checks the
declared inputs and columns, calls the entry function, and writes the first 200 rows as JSON. This
module writes that same script (a port of the server's plugin harness and capsule test runner) and
runs it in a child Python, in an empty temporary folder. Keeping the script identical is what makes
"passes locally" mean "passes on the server".

Two kinds of run:

- a **test run** (``datafitch plugin test``): exactly what the server does, including
  ``ctx.test_run`` being True, no variables and settings taken from the test case as written;
- a **local run** (``datafitch plugin run``): the same script, with ``ctx.test_run`` False, pipeline
  variables from a file you pass, and secrets from environment variables, so you can try a plugin
  against a real API from your machine.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from importlib import resources

from . import manifest as manifest_rules
from . import rowcolumns
from . import rules

SCHEMA_MARKER = "__DF_PLUGIN_SCHEMA__"
#: With several outputs: a line of {output name: {column: dtype}}, after the main output's SCHEMA_MARKER line.
OUTPUTS_SCHEMA_MARKER = "__DF_PLUGIN_OUTPUT_SCHEMAS__"


class RunResult(object):
    """What one run produced. Mirrors the server's capsule test result."""

    def __init__(self, success, error=None, logs=None, columns=None, rows=None, total_rows=0, no_result=False, outputs=None):
        self.success = success
        self.error = error
        self.logs = logs or []
        self.columns = columns
        self.rows = rows
        self.total_rows = total_rows
        self.no_result = no_result
        #: With several outputs: one {"name", "label", "dynamic", "columns", "rows", "totalRows"} per
        #: output, in order. columns/rows/total_rows above are then the main output's. None otherwise.
        self.outputs = outputs


def literal(text):
    """A Python string literal. JSON's string syntax is a subset of Python's."""
    return json.dumps("" if text is None else text)


def with_defaults(manifest, settings):
    """The settings with every declared default filled in where the setting is unset or empty."""
    merged = {}
    for f in manifest.get("config") or []:
        if isinstance(f, dict) and f.get("key") is not None and f.get("default") is not None:
            merged[f["key"]] = f["default"]
    for k, v in (settings or {}).items():
        if v is not None and v != "":
            merged[k] = v
    # Each row of a list setting gets its fields' defaults the same way.
    for f in manifest.get("config") or []:
        if isinstance(f, dict) and f.get("type") == "list" and isinstance(merged.get(f.get("key")), list):
            row = {"config": f.get("fields") or []}
            merged[f["key"]] = [with_defaults(row, r if isinstance(r, dict) else {}) for r in merged[f["key"]]]
    return merged


def with_column_names(manifest, settings):
    """
    The manifest with each output column that takes its name from a setting (``nameFrom``) named as
    the settings say; the manifest itself when none does. As the platform's
    PluginManifest.withColumnNames.
    """
    out = manifest.get("outputs") if isinstance(manifest.get("outputs"), dict) else None
    if not out:
        return manifest
    import copy

    def schemas(o):
        yield o.get("schema")
        for p in o.get("ports") or []:
            if isinstance(p, dict):
                yield p.get("schema")

    named = any(isinstance(c, dict) and (c.get("nameFrom") or c.get("forEach"))
                for s in schemas(out) if isinstance(s, dict)
                for c in (s.get("add") or []) + (s.get("columns") or []))
    if not named:
        return manifest
    m = copy.deepcopy(manifest)
    by_key = {f.get("key"): f for f in m.get("config") or [] if isinstance(f, dict)}
    for s in schemas(m["outputs"]):
        if not isinstance(s, dict):
            continue
        for part in ("add", "columns"):
            if not isinstance(s.get(part), list):
                continue
            cols = []
            for c in s[part]:
                if isinstance(c, dict) and c.get("forEach"):
                    # Once per row of the list setting, named by its pattern (rowcolumns.py).
                    cols.extend(rowcolumns.expand(c, by_key.get(c["forEach"]), settings))
                    continue
                if isinstance(c, dict) and c.get("nameFrom"):
                    v = (settings or {}).get(c["nameFrom"])
                    text = "" if v is None else str(v).strip()
                    if text:
                        c["name"] = text
                cols.append(c)
            s[part] = cols
    return m


def sdk_source():
    return resources.files("datafitch_sdk").joinpath("__init__.py").read_text(encoding="utf-8")


_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def plugin_modules(entry, files):
    """{module name: (path, source, is_package)} of the plugin's importable modules.

    A file's name is its path from the entry file's folder: with the entry in src/, src/money.py is
    `money`, src/pricing/rules.py is `pricing.rules`, and src/pricing/ (with or without an
    __init__.py) is the package `pricing`. A .py file outside that folder is importable by its file
    name alone; the entry file is not importable. A port of the server's
    PluginHarness.pluginModules, which the linter's plugin_modules matches too.
    """
    entry_dir = entry[: entry.rfind("/") + 1] if entry and "/" in entry else ""
    modules = {}
    for path in sorted(files or {}):
        if not path.endswith(".py") or path == entry:
            continue
        rel = path[len(entry_dir):] if path.startswith(entry_dir) else path.rsplit("/", 1)[-1]
        parts = rel[: -len(".py")].split("/")
        is_package = parts[-1] == "__init__"
        if is_package:
            parts = parts[:-1]
        if not parts or not all(_IDENTIFIER.match(p) for p in parts):
            continue  # not importable by any name: src/__init__.py, my-file.py
        modules[".".join(parts)] = (path, files[path] or "", is_package)
        for i in range(1, len(parts)):
            parent = ".".join(parts[:i])
            modules.setdefault(parent, (entry_dir + parent.replace(".", "/") + "/", "", True))
    return dict(sorted(modules.items()))


def prefix(manifest, files):
    """Loads the SDK, makes the plugin's modules importable from memory, then finds the entry function."""
    out = [
        "import sys as _df_sys",
        "import types as _df_types",
        "import importlib.abc as _df_abc",
        "import importlib.util as _df_iu",
        "",
        "def _df_module(_df_name, _df_path, _df_source):",
        "    _df_mod = _df_types.ModuleType(_df_name)",
        "    _df_mod.__file__ = _df_path",
        "    _df_sys.modules[_df_name] = _df_mod",
        "    exec(compile(_df_source, _df_path, 'exec'), _df_mod.__dict__)",
        "    return _df_mod",
        "",
        # The plugin's own modules are compiled from memory when first imported, so they can import
        # each other in any order, and folders are packages (relative imports included).
        "class _DfPluginModules(_df_abc.MetaPathFinder, _df_abc.Loader):",
        "    def __init__(self, modules):",
        "        self.modules = modules",
        "    def find_spec(self, name, path=None, target=None):",
        "        found = self.modules.get(name)",
        "        return None if found is None else _df_iu.spec_from_loader(name, self, origin=found[0], is_package=found[2])",
        "    def create_module(self, spec):",
        "        return None",
        "    def exec_module(self, module):",
        "        path, source, _ = self.modules[module.__name__]",
        "        module.__file__ = path",
        "        exec(compile(source, path, 'exec'), module.__dict__)",
        "",
        "_df_sdk = _df_module('datafitch_sdk', 'datafitch_sdk.py', %s)" % literal(sdk_source()),
    ]
    entry = rules.entry_file(manifest)
    table = ",".join(
        "\n    %s: (%s, %s, %s)" % (literal(name), literal(path), literal(source), "True" if is_package else "False")
        for name, (path, source, is_package) in plugin_modules(entry, files).items()
    )
    out.append("_df_sys.meta_path.insert(0, _DfPluginModules({%s}))" % table)
    out.append("_df_entry_module = _df_module('_df_plugin_entry', %s, %s)" % (literal(entry), literal((files or {}).get(entry) or "")))
    out.append("_df_entry = getattr(_df_entry_module, %s, None)" % literal(rules.entry_function(manifest)))
    out.append("if _df_entry is None:")
    out.append("    raise RuntimeError(%s)" % literal("%s does not define %s(inputs, config, ctx)" % (entry, rules.entry_function(manifest))))
    return "\n".join(out) + "\n"


def body(manifest, settings, report_schema):
    """Builds ctx, checks the declared inputs and columns, calls the plugin, checks it returned a DataFrame."""
    permissions = manifest.get("permissions") or {}
    spec = {
        "pluginId": manifest.get("id"),
        "version": manifest.get("version"),
        "network": list(permissions.get("network") or []),
        "secretKeys": [f["key"] for f in manifest.get("config") or [] if isinstance(f, dict) and f.get("type") == "secret"],
        # Columns repeated for each row of a list setting, by list and row: ctx.row_columns("rules").
        "rowColumns": rowcolumns.by_row(manifest),
    }
    required = {}
    required_inputs = []
    for spec_in in manifest.get("inputs") or []:
        if not isinstance(spec_in, dict) or spec_in.get("alias") is None:
            continue
        required[spec_in["alias"]] = [c["name"] for c in spec_in.get("requiredColumns") or [] if isinstance(c, dict) and c.get("name")]
        if spec_in.get("required") is not False:
            required_inputs.append(spec_in["alias"])
    fn = rules.entry_function(manifest)
    out = [
        "config = json.loads(%s)" % literal(json.dumps(settings)),
        "_df_spec = json.loads(%s)" % literal(json.dumps(spec)),
        "ctx = _df_sdk._make_context(executionContext, _df_spec, config)",
        "for _df_alias in json.loads(%s):" % literal(json.dumps(required_inputs)),
        "    if _df_alias not in inputs:",
        "        raise _df_sdk.PluginError('No input is connected for %r. Map it in the block\\'s Inputs.' % _df_alias)",
        "for _df_alias, _df_cols in json.loads(%s).items():" % literal(json.dumps(required)),
        "    if _df_alias in inputs:",
        "        _df_have = {str(c).lower() for c in inputs[_df_alias].columns}",
        "        _df_missing = [c for c in _df_cols if c.lower() not in _df_have]",
        "        if _df_missing:",
        "            raise _df_sdk.PluginError('Input %r is missing required column(s): %s' % (_df_alias, ', '.join(_df_missing)))",
        "result = _df_entry(inputs, config, ctx)",
    ]
    if manifest_rules.is_multiple(manifest):
        out.extend(_multiple_outputs(manifest, settings, fn))
    else:
        out.extend([
            "if not isinstance(result, pd.DataFrame):",
            "    raise TypeError(%s + type(result).__name__)" % literal(fn + "() must return a pandas DataFrame, not "),
        ])
    if report_schema and manifest_rules.is_multiple(manifest):
        out.append("if result is not None:")
        out.append("    print(%s + json.dumps({str(_c): str(_t) for _c, _t in result.dtypes.items()}), flush=True)" % literal(SCHEMA_MARKER))
        out.append("print(%s + json.dumps({_n: {str(_c): str(_t) for _c, _t in _f.dtypes.items()} for _n, _f in _df_results.items()}), flush=True)"
                   % literal(OUTPUTS_SCHEMA_MARKER))
    elif report_schema:
        out.append("print(%s + json.dumps({str(_c): str(_t) for _c, _t in result.dtypes.items()}), flush=True)" % literal(SCHEMA_MARKER))
    return "\n".join(out) + "\n"


def _empty_columns(schema):
    """How an output the plugin did not return is filled: the passthrough input's columns (or the declared columns) plus 'add'."""
    schema = schema or {}
    passthrough = schema.get("passthrough")
    passthrough = passthrough if passthrough and str(passthrough).strip() else None
    names = lambda cols: [c["name"] for c in cols or [] if isinstance(c, dict) and c.get("name")]  # noqa: E731
    return {"passthrough": passthrough, "columns": [] if passthrough else names(schema.get("columns")), "add": names(schema.get("add"))}


def _multiple_outputs(manifest, settings, fn):
    """
    mode: multiple. run() returns {output: DataFrame}, keyed by fixed port names and the setting
    entries' ids (or their labels); a plain DataFrame is the main output. Leaves the outputs, in
    declared order, in _df_results and the main one in result.
    """
    resolved = manifest_rules.declared_outputs(manifest, settings)
    main = manifest_rules.main_output(manifest, resolved)
    spec = [{"name": o["name"], "label": o["label"], "dynamic": o["dynamic"], "empty": _empty_columns(o["schema"])} for o in resolved]
    return [
        "_df_outs = json.loads(%s)" % literal(json.dumps(spec)),
        "_df_main = %s" % literal(main["name"] if main else ""),
        "_df_names = [_o['name'] for _o in _df_outs]",
        "_df_known = ', '.join(_o['name'] if not _o['dynamic'] else '%s (%s)' % (_o['label'], _o['name']) for _o in _df_outs) or 'none'",
        "def _df_output_name(_k):",
        "    if _k in _df_names:",
        "        return _k",
        "    for _o in _df_outs:",
        "        if _o['dynamic'] and isinstance(_k, str) and _o['label'] == _k:",
        "            return _o['name']",
        "    for _o in _df_outs:",
        "        if _o['dynamic'] and isinstance(_k, str) and _o['label'].strip().lower() == _k.strip().lower():",
        "            return _o['name']",
        "    return None",
        "if isinstance(result, pd.DataFrame):",
        "    if not _df_outs:",
        "        raise _df_sdk.PluginError('This block has no outputs to return rows to. Add one in its settings.')",
        "    result = {_df_main: result}",
        "if not isinstance(result, dict):",
        "    raise TypeError(%s + type(result).__name__)"
        % literal(fn + "() must return a dict of output name to pandas DataFrame, or one DataFrame for the main output, not "),
        "_df_results = {}",
        "for _df_key, _df_frame in result.items():",
        "    _df_name = _df_output_name(_df_key)",
        "    if _df_name is None:",
        "        raise _df_sdk.PluginError('%s() returned the output %r, which this block does not have. Its outputs are: %s'"
        " % (" + literal(fn) + ", _df_key, _df_known))",
        "    if not isinstance(_df_frame, pd.DataFrame):",
        "        raise TypeError('%s() returned %s for the output %r; each output must be a pandas DataFrame'"
        " % (" + literal(fn) + ", type(_df_frame).__name__, _df_key))",
        "    if _df_name in _df_results:",
        "        raise _df_sdk.PluginError('%s() returned the output %r twice (by its id and by its label)' % (" + literal(fn) + ", _df_name))",
        "    _df_results[_df_name] = _df_frame",
        "for _o in _df_outs:",
        "    if _o['name'] not in _df_results:",
        "        _e = _o['empty']",
        "        _cols = [str(_c) for _c in inputs[_e['passthrough']].columns] if _e['passthrough'] in inputs else list(_e['columns'])",
        "        _cols += [_c for _c in _e['add'] if _c not in _cols]",
        "        _df_results[_o['name']] = pd.DataFrame(columns=_cols)",
        "_df_results = {_o['name']: _df_results[_o['name']] for _o in _df_outs}",
        "result = _df_results[_df_main] if _df_outs else None",
    ]


def context_preamble(execution_context):
    """Puts executionContext and executionBlock in the script's scope, readable by attribute or key."""
    context = {"executionContext": execution_context, "executionBlock": {"testRun": bool(execution_context.get("testRun"))}}
    return "\n".join([
        "class _CapsuleContext(dict):",
        "    \"\"\"The pipeline's values, by attribute or by key.\"\"\"",
        "    def __getattr__(self, name):",
        "        try:",
        "            return self[name]",
        "        except KeyError:",
        "            raise AttributeError(name) from None",
        "",
        "def _capsule_wrap(value):",
        "    if isinstance(value, dict):",
        "        return _CapsuleContext({k: _capsule_wrap(v) for k, v in value.items()})",
        "    if isinstance(value, list):",
        "        return [_capsule_wrap(v) for v in value]",
        "    return value",
        "",
        "_capsule_context = json.loads(%s)" % literal(json.dumps(context)),
        "executionContext = _capsule_wrap(_capsule_context[\"executionContext\"])",
        "executionBlock = _capsule_wrap(_capsule_context[\"executionBlock\"])",
        "",
    ]) + "\n"


def script(manifest, files, settings, input_paths, output_path, execution_context, report_schema, full_output_path=None):
    """The whole script, in the order the server writes it."""
    parts = [
        "import pandas as pd\nimport json\nimport os\n\n",
        prefix(manifest, files) + "\n\n",
        context_preamble(execution_context),
        "inputs = {}\n",
    ]
    for alias, path in input_paths.items():
        parts.append("inputs[%s] = pd.read_csv(%s)\n" % (json.dumps(alias), literal(path)))
    parts.append("\nresult = None\n\n")
    parts.append("# --- user code ---\n")
    parts.append(body(manifest, with_defaults(manifest, settings), report_schema))
    parts.append("# --- end user code ---\n\n")
    lines = [
        "if result is not None:",
        "    import math",
        "    def _safe(v):",
        "        # pandas' own missing values (NA in nullable columns, NaT in dates) are not floats:",
        "        # default=str would write them as the text \"<NA>\" and \"NaT\". The platform's runner agrees.",
        "        if v is None or v is pd.NA or v is pd.NaT:",
        "            return None",
        "        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):",
        "            return None",
        "        if hasattr(v, 'item'):",
        "            v = v.item()",
        "            if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):",
        "                return None",
        "        return v",
        "    preview = result.head(200)",
        "    output = {",
        "        \"columns\": list(preview.columns),",
        "        \"rows\": [[_safe(v) for v in row] for row in preview.values.tolist()],",
        "        \"totalRows\": len(result)",
        "    }",
    ]
    if manifest_rules.is_multiple(manifest):
        # Each output previewed the same way as the main one, in declared order.
        lines.extend([
            "    output[\"outputs\"] = []",
            "    for _o in _df_outs:",
            "        _of = _df_results[_o['name']]",
            "        _op = _of.head(200)",
            "        output[\"outputs\"].append({\"name\": _o['name'], \"label\": _o['label'], \"dynamic\": _o['dynamic'],",
            "            \"columns\": list(_op.columns), \"rows\": [[_safe(v) for v in row] for row in _op.values.tolist()], \"totalRows\": len(_of)})",
        ])
    lines.extend([
        "    with open(%s, \"w\") as _f:" % literal(output_path),
        "        json.dump(output, _f, default=str)",
    ])
    parts.append("\n".join(lines) + "\n")
    if full_output_path:
        # Local runs only: the whole result as CSV, for a closer look than the 200-row preview.
        parts.append("if result is not None:\n    result.to_csv(%s, index=False)\n" % literal(full_output_path))
        if manifest_rules.is_multiple(manifest):
            # And every other output beside it: out.csv -> out.<output>.csv.
            stem, ext = os.path.splitext(full_output_path)
            parts.append("if result is not None:\n    for _n, _f in _df_results.items():\n        if _n != _df_main:\n"
                         "            _f.to_csv(%s + '.' + _n + %s, index=False)\n" % (literal(stem), literal(ext or ".csv")))
    return "".join(parts)


def run(manifest, files, settings, inputs_csv, execution_context=None, report_schema=False,
        python=None, timeout=None, full_output_path=None):
    """
    Runs the plugin once.

    :param inputs_csv: alias -> CSV text with a header row.
    :param execution_context: what the server would pass about the run. Defaults to a test run.
    :param python: the interpreter to run in; it needs pandas. Defaults to the one running the CLI.
    """
    execution_context = execution_context if execution_context is not None else {"testRun": True}
    manifest = with_column_names(manifest, with_defaults(manifest, settings))
    work = tempfile.mkdtemp(prefix="datafitch_run_")
    try:
        input_paths = {}
        for alias, text in (inputs_csv or {}).items():
            safe = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in alias)
            path = os.path.join(work, "input_%s.csv" % safe)
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text or "")
            input_paths[alias] = path
        output_path = os.path.join(work, "output.json")
        script_path = os.path.join(work, "capsule_test.py")
        with open(script_path, "w", encoding="utf-8") as f:
            f.write(script(manifest, files, settings, input_paths, output_path, execution_context, report_schema, full_output_path))
        limit = timeout or rules.RUN_TIMEOUT_SECONDS
        try:
            done = subprocess.run(
                [python or sys.executable, script_path],
                cwd=work,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=limit,
                check=False,
            )
        except subprocess.TimeoutExpired as e:
            text = (e.output or b"").decode("utf-8", "replace")
            return RunResult(False, error="Test timed out after %d seconds" % limit, logs=[text])
        except OSError as e:
            return RunResult(False, error="Could not start Python (%s): %s" % (python or sys.executable, e))
        text = done.stdout.decode("utf-8", "replace")
        if done.returncode != 0:
            return RunResult(False, error="Execution failed (exit %d)" % done.returncode, logs=[text.strip()])
        if not os.path.exists(output_path):
            return RunResult(True, logs=[text.strip()] if text.strip() else [], no_result=True)
        with open(output_path, encoding="utf-8") as f:
            output = json.load(f)
        rows = output.get("rows") or []
        return RunResult(
            True,
            logs=[text.strip()] if text.strip() else [],
            columns=[str(c) for c in output.get("columns") or []],
            rows=rows,
            total_rows=int(output.get("totalRows", len(rows))),
            outputs=_outputs(output.get("outputs")),
        )
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _outputs(previews):
    if previews is None:
        return None
    return [{
        "name": p.get("name"),
        "label": p.get("label"),
        "dynamic": bool(p.get("dynamic")),
        "columns": [str(c) for c in p.get("columns") or []],
        "rows": p.get("rows") or [],
        "totalRows": int(p.get("totalRows", len(p.get("rows") or []))),
    } for p in previews]

"""
Starting points for ``datafitch plugin init``, the same as the browser wizard's.

Each is a complete plugin that passes its own test cases, so you start from green and change one
thing at a time.
"""
from . import rules


def _manifest(plugin_id, name, description, category):
    return {
        "apiVersion": rules.API_VERSION,
        "id": plugin_id,
        "name": name,
        "version": "1.0.0",
        "description": description,
        "category": category,
        "runtime": "python3.11",
        "entrypoint": "src/main.py:run",
        "inputs": [{"alias": "rows", "required": True, "requiredColumns": []}],
        "config": [],
        "outputs": {"mode": "single", "schema": {"passthrough": "rows", "add": []}},
        "permissions": {"network": [], "connectors": "none", "secrets": "none"},
    }


def _docs(name, description):
    return {
        "README.md": "# %s\n\n%s\n\n## Settings\n\nDescribe each setting here.\n" % (name, description),
        "CHANGELOG.md": "## 1.0.0\n\n- First version.\n",
        "requirements.txt": "",
    }


def _code(*lines):
    return "\n".join(lines) + "\n"


def blank(plugin_id, name):
    files = {
        "src/main.py": _code(
            "import pandas as pd",
            "from datafitch_sdk import Context, PluginError",
            "",
            "",
            "def run(inputs: dict, config: dict, ctx: Context) -> pd.DataFrame:",
            '    df = inputs["rows"]',
            '    ctx.log.info("rows in: %d", len(df))',
            "    return df",
        ),
    }
    files.update(_docs(name, "Describe what this block does."))
    return {
        "manifest": _manifest(plugin_id, name, "Describe what this block does in one sentence.", "transform"),
        "files": files,
        "fixtures": [{"name": "basic", "inputs": {"rows": "id,value\n1,10\n2,20\n"}, "config": {}, "expected": "id,value\n1,10\n2,20\n"}],
    }


def row_transform(plugin_id, name):
    m = _manifest(plugin_id, name, "Multiplies a numeric column by a factor and adds the result.", "transform")
    m["inputs"][0]["requiredColumns"] = [{"name": "amount", "type": "DECIMAL"}]
    m["config"] = [{"key": "factor", "label": "Factor", "type": "number", "default": 1, "description": "What to multiply amount by."}]
    m["outputs"]["schema"]["add"] = [{"name": "amount_scaled", "type": "DECIMAL"}]
    files = {
        "src/main.py": _code(
            "import pandas as pd",
            "from datafitch_sdk import Context, PluginError",
            "",
            "",
            "def run(inputs: dict, config: dict, ctx: Context) -> pd.DataFrame:",
            '    df = inputs["rows"].copy()',
            '    factor = float(config.get("factor", 1))',
            "    if factor < 0:",
            '        raise PluginError("factor must not be negative")',
            '    df["amount_scaled"] = df["amount"] * factor',
            "    return df",
        ),
    }
    files.update(_docs(name, "Multiplies amount by a factor."))
    return {
        "manifest": m,
        "files": files,
        "fixtures": [
            {"name": "basic", "inputs": {"rows": "id,amount\n1,10\n2,2.5\n"}, "config": {"factor": 3},
             "expected": "id,amount,amount_scaled\n1,10,30\n2,2.5,7.5\n"},
            {"name": "empty-input", "inputs": {"rows": "id,amount\n"}, "config": {"factor": 3}, "expected": "id,amount,amount_scaled\n"},
            {"name": "negative-factor", "inputs": {"rows": "id,amount\n1,10\n"}, "config": {"factor": -1},
             "options": {"expectError": "must not be negative"}},
        ],
    }


def enrich_api(plugin_id, name):
    m = _manifest(plugin_id, name, "Adds a looked-up value for each key from an HTTPS API.", "enrich")
    m["inputs"][0]["requiredColumns"] = [{"name": "key", "type": "STRING"}]
    m["config"] = [
        {"key": "baseUrl", "label": "API URL", "type": "string", "required": True, "default": "https://api.example.com/lookup"},
        {"key": "apiKey", "label": "API key", "type": "secret",
         "description": "Keep the key in a variable and give its reference, e.g. {{Lookup API Key}}."},
    ]
    m["outputs"]["schema"]["add"] = [{"name": "looked_up", "type": "STRING"}]
    m["permissions"] = {"network": ["api.example.com"], "connectors": "none", "secrets": "config"}
    files = {
        "src/main.py": _code(
            "import pandas as pd",
            "from datafitch_sdk import Context, PluginError",
            "",
            "",
            "def run(inputs: dict, config: dict, ctx: Context) -> pd.DataFrame:",
            '    df = inputs["rows"].copy()',
            "    if ctx.test_run:",
            "        # Fixtures run without the network: answer from a fixed table.",
            '        lookup = {k: "value-" + str(k) for k in df["key"].unique()}',
            "    else:",
            '        headers = {"Authorization": "Bearer " + ctx.secret("apiKey")} if config.get("apiKey") else {}',
            '        keys = [str(k) for k in df["key"].unique()]',
            '        answer = ctx.http.post_json(config["baseUrl"], {"keys": keys}, headers=headers)',
            '        lookup = answer.get("values", {})',
            '    df["looked_up"] = df["key"].map(lookup)',
            "    return df",
        ),
    }
    files.update(_docs(name, "Adds a looked-up value for each key from an HTTPS API."))
    return {
        "manifest": m,
        "files": files,
        "fixtures": [{"name": "basic", "inputs": {"rows": "key\na\nb\n"}, "config": {}, "expected": "key,looked_up\na,value-a\nb,value-b\n"}],
    }


def route_by_value(plugin_id, name):
    m = _manifest(plugin_id, name, "Sends each row to the route whose value its chosen column equals; the rest go to Unmatched.", "transform")
    m["config"] = [
        {"key": "column", "label": "Column", "type": "columns", "input": "rows", "required": True,
         "description": "The column whose value picks the route."},
        {"key": "routes", "label": "Routes", "type": "outputs", "valueLabel": "Matches", "max": 8, "required": True,
         "description": "One output per route: rows whose column equals Matches go to it. The first matching route wins."},
    ]
    m["outputs"] = {
        "mode": "multiple",
        "schema": {"passthrough": "rows", "add": []},
        "ports": [{"name": "unmatched", "label": "Unmatched", "description": "Rows that match no route."}],
        "from": "routes",
    }
    files = {
        "src/main.py": _code(
            "import pandas as pd",
            "from datafitch_sdk import Context, PluginError",
            "",
            "",
            "def run(inputs: dict, config: dict, ctx: Context) -> dict:",
            '    df = inputs["rows"]',
            '    column = config.get("column")',
            "    if isinstance(column, list):",
            "        column = column[0] if column else None",
            "    if not column:",
            '        raise PluginError("Pick the column to route by.")',
            "    if column not in df.columns:",
            '        raise PluginError("The input has no column %r." % column)',
            "    # Compare as text, so 1 matches '1'; an empty cell matches an empty value.",
            '    values = df[column].where(df[column].notna(), "").astype(str).str.strip()',
            "    taken = pd.Series(False, index=df.index)",
            "    outputs = {}",
            '    for route in config.get("routes") or []:',
            '        match = (values == str(route.get("value") or "").strip()) & ~taken',
            '        outputs[route["id"]] = df[match]',
            "        taken |= match",
            '    outputs["unmatched"] = df[~taken]',
            '    ctx.log.info("rows in: %d, unmatched: %d", len(df), int((~taken).sum()))',
            "    # One DataFrame per output: the fixed port by its name, each route by its id (or its label).",
            "    return outputs",
        ),
    }
    files.update(_docs(name, "Sends each row to the route whose value its chosen column equals. Rows that match no route go to "
                             "Unmatched. Add a route per value; each becomes an output of the block, with its own link."))
    routes = [{"id": "o_gold01", "label": "Gold", "value": "gold"}, {"id": "o_silv01", "label": "Silver", "value": "silver"}]
    return {
        "manifest": m,
        "files": files,
        "fixtures": [
            {"name": "basic", "inputs": {"rows": "id,tier\n1,gold\n2,silver\n3,gold\n4,bronze\n"},
             "config": {"column": ["tier"], "routes": routes},
             "expectedOutputs": {"unmatched": "id,tier\n4,bronze\n", "Gold": "id,tier\n1,gold\n3,gold\n", "Silver": "id,tier\n2,silver\n"}},
            {"name": "nothing-matches", "inputs": {"rows": "id,tier\n1,bronze\n"},
             "config": {"column": ["tier"], "routes": routes[:1]},
             "expectedOutputs": {"unmatched": "id,tier\n1,bronze\n", "Gold": "id,tier\n"}},
            {"name": "unknown-column", "inputs": {"rows": "id,tier\n1,gold\n"},
             "config": {"column": ["level"], "routes": routes[:1]},
             "options": {"expectError": "has no column"}},
        ],
    }


#: key -> (one-line description, builder)
TEMPLATES = {
    "blank": ("One input, passed through unchanged. Start here when nothing else fits.", blank),
    "row-transform": ("Adds a column computed from others, with a setting. The most common kind.", row_transform),
    "enrich-api": ("Looks values up from an HTTPS API through ctx.http, with a secret setting.", enrich_api),
    "route-by-value": ("Several outputs: sends rows to the route whose value a column equals, the rest to Unmatched.", route_by_value),
}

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


#: key -> (one-line description, builder)
TEMPLATES = {
    "blank": ("One input, passed through unchanged. Start here when nothing else fits.", blank),
    "row-transform": ("Adds a column computed from others, with a setting. The most common kind.", row_transform),
    "enrich-api": ("Looks values up from an HTTPS API through ctx.http, with a secret setting.", enrich_api),
}

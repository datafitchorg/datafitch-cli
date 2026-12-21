# Troubleshooting

### `datafitch: command not found`

The folder pip or pipx installs scripts into is not on your PATH. Run `python3 -m pipx ensurepath`
and open a new terminal, or use `python3 -m datafitch_cli` in place of `datafitch`.

### `pandas is not installed for ...`

The Python that runs your plugin has no pandas. Install it there (`python -m pip install pandas`), or
pass `--python` with an interpreter that has it.

### `plugin.yaml is not valid YAML`

Usually indentation (YAML uses spaces, not tabs) or a value with a `:` that needs quotes:
`description: "Ratio: a over b"`. An editor with the YAML extension shows the exact spot (see
[Set up your editor](editor-setup.md)).

### `import of 'os' is not allowed`

Plugins may not reach the host machine. Read inputs from `inputs`, settings from `config`, and call
APIs with `ctx.http`. The allowed modules are listed in the error message.

### `ModuleNotFoundError: No module named 'pricing'`

The module is not where the import says. Modules are named by their path from the entry file's
folder: `src/pricing/rules.py` is imported as `pricing.rules`, not `src.pricing.rules`. Names must be
valid Python names (`my_helper.py`, not `my-helper.py`), and the entry file (`main.py`) cannot be
imported by other files. See [More than one file](plugin-folder.md#more-than-one-file).

### `src/json.py has the same name as the 'json' module and would hide it`

A plugin module may not share a name with a library plugins can import. Rename the file
(`json_tools.py`) and its imports.

### `Input 'rows' is missing required column(s): country`

A test case's `inputs/rows.csv` lacks a column plugin.yaml lists under that input's
`requiredColumns`. Add the column to the CSV, or remove it from `requiredColumns` if the plugin does
not need it.

### `Output differs from expected: row 2, column 'total': expected '7.5', got '7.499999'`

Floating-point arithmetic. Round in the plugin when the value is shown to people, or set a
`tolerance` in the case's `case.yaml`.

### `input column 'x' of 'rows' was not passed through`

plugin.yaml says the output keeps the input's columns (`passthrough: rows`), but `run` returned a
frame without `x`. Return the whole input frame with your columns added (`df = inputs["rows"].copy()`,
then `df["new"] = ...`).

### `ctx.http cannot call api.other.com: it is not in this plugin's permissions.network`

Add the exact host to `permissions.network` in plugin.yaml. Users see the list before they add the
block, so keep it to what the plugin needs.

### `The plugin was saved in the browser by ... since your last pull or push`

Someone changed the draft in DataFitch after you pulled. Keep their work with
`datafitch plugin pull --force` (after committing or copying yours), or replace it with
`datafitch plugin push --force`. `datafitch plugin status` shows what changed where.

### `already exists on ..., and this folder was not pulled from it`

A plugin with this id is already in the namespace. If it is yours, `datafitch plugin pull <id>` into a
new folder and move your changes across. If it is a different plugin, choose another id.

### `This key does not have the 'plugins:write' scope`

Issue a key with **Edit plugins** (and **Publish plugins** to publish) under **Settings > API Keys**,
and `datafitch login` again.

### `The server did not accept the API key`

The key was mistyped, revoked or has expired. `datafitch whoami` shows which key is in use. Create a
new one and log in again.

### `Could not reach https://...: CERTIFICATE_VERIFY_FAILED`

Your network uses its own certificate authority. Set `DF_CA_BUNDLE` to its PEM file (ask your IT
team for it).

### `... can be read by other users. Run: chmod 600 ...`

The credentials file's permissions were widened. Run the command shown.

### Tests pass locally but fail on push

See [Local runs and the server](local-and-server.md). Most often the pandas versions differ: run
`datafitch plugin test --python` with an interpreter that matches the server's.

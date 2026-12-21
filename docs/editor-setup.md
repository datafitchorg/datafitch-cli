# Set up your editor

Three things make writing plugins comfortable: completions for pandas and `ctx`, checking of
plugin.yaml as you type, and a debugger.

## Completions for pandas and ctx

Your editor completes what is installed in the Python environment it uses. Install the CLI (which
brings the SDK and pandas) in that environment:

```console
$ cd my-plugin
$ python3 -m venv .venv
$ source .venv/bin/activate           # Windows: .venv\Scripts\activate
$ python -m pip install datafitch-cli
```

`.venv` is in the plugin's `.gitignore` and is never pushed.

Then point the editor at `.venv`:

- **VS Code**: *Python: Select Interpreter* in the command palette, pick `.venv`. With the Python
  extension (Pylance), `from datafitch_sdk import Context` resolves, and `ctx.` completes with each
  method's description.
- **PyCharm**: *Settings > Project > Python Interpreter > Add Interpreter > Existing*, pick
  `.venv/bin/python`.

For the best checks, annotate `run` as the templates do:

```python
import pandas as pd
from datafitch_sdk import Context, PluginError


def run(inputs: dict, config: dict, ctx: Context) -> pd.DataFrame:
    df = inputs["rows"]
    ...
```

## Checking plugin.yaml as you type

`init` and `pull` write the plugin.yaml schema to `.datafitch/plugin.schema.json` and put this line
at the top of plugin.yaml:

```yaml
# yaml-language-server: $schema=.datafitch/plugin.schema.json
```

- **VS Code**: install the *YAML* extension (Red Hat). It reads that line and marks unknown keys,
  wrong types and missing fields, with completions for every field.
- **PyCharm**: *Settings > Languages & Frameworks > Schemas and DTDs > JSON Schema Mappings*, add
  `.datafitch/plugin.schema.json` for the file `plugin.yaml`.

`.datafitch/` is not committed. After a fresh `git clone` of a plugin, run any command that reads
the folder (`datafitch plugin validate`, say) and the schema is written again.

The schema catches the shape of the file. `datafitch plugin validate` runs every rule, including
those a schema cannot express (a `columns` setting must name a declared input, say).

## Debugging

The CLI runs a plugin in a separate Python process, the way the server does, so a breakpoint in your
editor does not stop there. To step through `run()`, call it yourself from a small script with the
SDK's `Context`:

```python
# debug_run.py (keep it out of src/; it is not part of the plugin)
import pandas as pd
from datafitch_sdk import Context

import sys
sys.path.insert(0, "src")
from main import run

df = pd.read_csv("tests/fixtures/basic/inputs/rows.csv")
ctx = Context(plugin_id="acme.fx-convert", version="dev", test_run=True)
print(run({"rows": df}, {"factor": 3}, ctx))
```

Run `debug_run.py` under the debugger. Settings get no defaults this way (the runner fills them in
from plugin.yaml), so pass every setting `run` reads. A plugin that uses `ctx.http` or `ctx.secret()`
needs them on the `Context` too: `Context(..., network=["api.example.com"], secrets={"apiKey": "..."})`;
read the secret from an environment variable rather than writing it in the file. Confirm with
`datafitch plugin test` afterwards.

Also note that the linter refuses `breakpoint()` in plugin code: it would hang a pipeline run.

## AI assistants

Plugins are small, self-contained Python files with a clear contract, which suits AI coding
assistants well. Point the assistant at plugin.yaml, `src/main.py` and the test cases, and ask it
to keep `datafitch plugin test` passing.

# The plugin folder

A plugin folder on your machine and a plugin draft in DataFitch hold the same things. `pull` writes
the draft into a folder, and `push` reads the folder back into a draft.

```
my-plugin/
├── plugin.yaml                       the manifest
├── src/
│   ├── main.py                       the entry point: run(inputs, config, ctx)
│   └── helpers.py                    optional: more modules and packages (see below)
├── README.md                         what users read about the block
├── CHANGELOG.md                      one "## <version>" section per version
├── requirements.txt                  optional: pins of packages the runtime provides
├── tests/
│   └── fixtures/
│       └── basic/                    one folder per test case
│           ├── inputs/rows.csv       one CSV per input, named after its alias
│           ├── config.json           the settings for this case
│           ├── expected.csv          what run() must return
│           └── case.yaml             optional: how to compare
├── .gitignore                        written by init and pull
└── .datafitch/                       local state; not sent, not committed
```

## plugin.yaml

What the block is: its id, name and version, its inputs and their required columns, its settings
(which become the form users fill in), its output columns, and what it may reach (network hosts,
secrets, connectors). The full reference is at
<https://docs.datafitch.io/docs/custom-plugins/manifest-reference>.

## The code

The entry point is the function named by `entrypoint` (default `src/main.py:run`):

```python
def run(inputs: dict, config: dict, ctx: Context) -> pd.DataFrame:
```

- `inputs`: one pandas DataFrame per declared input, by alias
- `config`: the settings, with defaults from plugin.yaml filled in
- `ctx`: logging, HTTPS calls to declared hosts, secrets and pipeline variables
- return: a DataFrame with the columns plugin.yaml declares

Plugins may import only pandas, numpy, scipy, scikit-learn, python-dateutil, pytz, the SDK and
the computation-only parts of the standard library. Anything that reaches the host machine (files,
processes, sockets, `os`, `sys`) is refused by the checks. The network is reached through `ctx.http`,
and only the hosts listed under `permissions.network`.

## More than one file

Put more modules under `src/` and import them by their path from `src/`. Folders are packages, with
or without an `__init__.py`, and modules inside a package can use relative imports:

```
src/
├── main.py              from checks import checks_for
│                        from report import IssueReport
├── report.py            from checks.base import Check
└── checks/
    ├── __init__.py      from .base import Check
    ├── base.py          class Check(ABC): ...
    └── amounts.py       from .base import Check
                         class AmountLimit(Check): ...
```

- **Any order.** A module is loaded the first time it is imported, so modules can import each other
  regardless of file names.
- **Names come from paths.** `src/report.py` is `report`, `src/checks/base.py` is `checks.base`. A
  file whose name is not a valid Python name (`my-helper.py`) cannot be imported: use `my_helper.py`.
- **No clashes with libraries.** A module named like one plugins may import (`pandas.py`,
  `json.py`, `datafitch_sdk.py`) is refused, because it would hide the real one.
- **The entry file is not a module.** Other files cannot `import main`. Put what they share in its
  own module.
- Classes, dataclasses and abstract base classes (`abc`) all work as in any Python project.

The complete example is [examples/invoice-checks](../examples/invoice-checks).

## Test cases

Each folder under `tests/fixtures/` is one case. Its name is lower case letters, digits, `-` and `_`.

- `inputs/<alias>.csv`: the rows for each input, with a header row. Every required input needs a file.
- `config.json`: the settings, e.g. `{"factor": 3}`. Required settings without a default must be set.
- `expected.csv`: the rows `run` must return. Leave it out only for a case that expects an error.
- `case.yaml`, all optional:

```yaml
tolerance: 0.001          # how far numbers may differ (default 0.000000001)
ignoreOrder: true         # compare rows in any order
ignoreColumns: [loaded_at] # leave these out of the comparison (timestamps, generated ids)
expectError: "must not be negative"   # the run must fail with a message containing this
```

How values are compared: empty, `NaN` and `null` are the same; numbers are equal within the
tolerance; `true`/`false` compare by value; a date equals the same date at midnight. Test cases
are limited to 200 expected rows and 2 MB.

In tests, `ctx.test_run` is True, there are no pipeline variables, and settings come from
`config.json` as written. Plugins that call an API should answer from fixed data when
`ctx.test_run` is True, as the `enrich-api` template does: tests run without the network.

## What is never sent

`push` sends plugin.yaml, the test cases, and every other text file in the folder **except**:

- anything starting with a dot: `.env`, `.git/`, `.venv/`, `.datafitch/`, `.idea/`...
- `*.env` files, keys and certificates (`*.pem`, `*.key`, `*.p12`, `*.crt`...), and files named
  `credentials.json`, `secrets.json`, `secrets.yaml`, `id_rsa` and the like
- virtual environments (any folder with a `pyvenv.cfg`), `__pycache__`, `build`, `dist`, `out`,
  `node_modules`

A file that is not UTF-8 text stops the push with its name: plugins are text only. The package's
files may total 1 MB.

## .datafitch/

Written by the CLI, never sent and never committed:

- `state.json`: which server and plugin the folder belongs to, the plugin's last-saved time on the
  server, and a fingerprint of the folder at the last pull or push. This is how `push` notices
  changes made in the browser, and `pull` notices changes you have not pushed. It holds no
  credentials.
- `plugin.schema.json`: the plugin.yaml schema, for your editor.

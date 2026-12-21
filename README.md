# datafitch-cli

[![CI](https://github.com/datafitchorg/datafitch-cli/actions/workflows/ci.yml/badge.svg)](https://github.com/datafitchorg/datafitch-cli/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)

Write, test and publish [DataFitch](https://datafitch.io) plugins from your own editor.

A **plugin** is a pipeline block you write yourself: a Python function, a short description of its
inputs, settings and output, and test cases. Once published, it sits in the DataFitch pipeline editor
next to the built-in blocks, and anyone in your namespace can use it.

DataFitch has a wizard for writing plugins in the browser. This package lets you do the same work in
VS Code, PyCharm or any editor, with your own debugger, git, code review and AI tools, and then send
the result to DataFitch with one command.

```console
$ pipx install datafitch-cli
$ datafitch plugin init fx-convert --id acme.fx-convert --template row-transform
$ cd fx-convert
$ datafitch plugin test          # every check and test case, on your machine
$ datafitch login                # once: your DataFitch address and an API key
$ datafitch plugin push          # save it as a draft in DataFitch; the server runs the checks too
$ datafitch plugin publish       # make this version available to pipelines
```

**New here?** Follow the [walkthrough](docs/walkthrough.md): it builds a real plugin from an empty
folder, with the output of every step.

## Contents

- [What you get](#what-you-get)
- [What a plugin looks like](#what-a-plugin-looks-like)
- [Install](#install)
- [The workflow](#the-workflow)
- [Examples](#examples)
- [Documentation](#documentation)
- [Security and privacy](#security-and-privacy)
- [Contributing](#contributing)

## What you get

| | |
|---|---|
| **The SDK** (`datafitch_sdk`) | The `Context` and `PluginError` your plugin imports, with type hints, so your editor completes `ctx.log`, `ctx.http`, `ctx.secret()` and `ctx.variable()`. It is the same file DataFitch loads into every plugin run. |
| **Local checks and tests** | `datafitch plugin test` runs the checks and test cases the server runs, the same way, and reports them in the same words, so "passes here" means "passes there". |
| **Local runs** | `datafitch plugin run` tries a plugin on your own CSV files, with secrets from environment variables. |
| **Sync with DataFitch** | `pull`, `push`, `status` and `publish` keep a folder on your machine and the plugin in DataFitch in step, and refuse to silently overwrite changes made in the browser. |
| **Templates and examples** | Three templates for `init`, and [five complete example plugins](examples). |

The browser wizard keeps working alongside the CLI. A plugin you push opens in the wizard, and one
made in the wizard can be pulled to your machine. When the same plugin is edited in both places,
neither side's work is lost without a warning.

## What a plugin looks like

```
email-check/
├── plugin.yaml                  what the block needs, offers and returns
├── src/main.py                  the code
├── README.md                    what users read about the block
├── CHANGELOG.md                 one section per version
└── tests/fixtures/basic/        one folder per test case
    ├── inputs/rows.csv
    ├── config.json
    └── expected.csv
```

`plugin.yaml` (abridged):

```yaml
id: acme.email-check
name: Email check
version: 1.0.0
inputs:
- alias: rows
  required: true
config:
- key: column
  label: E-mail column
  type: columns            # users get a column picker
  input: rows
  required: true
outputs:
  mode: single
  schema:
    passthrough: rows      # keep the input's columns...
    add:                   # ...and add this one
    - name: valid_email
      type: BOOLEAN
permissions:
  network: []              # no network access
```

`src/main.py`:

```python
import re

import pandas as pd
from datafitch_sdk import Context, PluginError

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s.]+$")


def run(inputs: dict, config: dict, ctx: Context) -> pd.DataFrame:
    df = inputs["rows"].copy()
    column = config["column"][0]
    if column not in df.columns:
        raise PluginError("The input has no column '%s'." % column)
    df["valid_email"] = df[column].fillna("").astype(str).str.strip().map(lambda a: bool(EMAIL.match(a)))
    ctx.log.info("%d rows checked", len(df))
    return df
```

A plugin gets one pandas DataFrame per input and its settings, and returns a DataFrame. It may use
pandas, numpy, scipy, scikit-learn and the computation-only parts of the standard library. It
reaches other services only through `ctx.http`, and only the hosts it declares, which users see
before they add the block.

## Install

You need Python 3.10 or newer.

```console
$ pipx install datafitch-cli            # recommended: its own environment, on your PATH
$ python -m pip install datafitch-cli   # or into a virtual environment
$ datafitch --version
```

For editor completions, install it into the virtual environment your editor uses. See
[Install](docs/install.md) and [Set up your editor](docs/editor-setup.md).

## The workflow

```
   your editor                                    DataFitch
 ┌──────────────────────────────┐            ┌──────────────────────────────┐
 │ init / pull                  │            │                              │
 │   edit plugin.yaml, src/     │   push     │  draft          ◀── wizard   │
 │   add tests/fixtures/        │ ─────────▶ │    │ the same checks, again  │
 │   datafitch plugin test      │ ◀───────── │    ▼                         │
 │   datafitch plugin run       │   pull     │  published version           │
 └──────────────────────────────┘            │    ▼                         │
                                  publish ─▶ │  pipelines (Tools tab)       │
                                             └──────────────────────────────┘
```

1. **Write**: `init` from a template, or `pull` an existing plugin.
2. **Test locally**: `test` runs every check and test case; `run` tries your own data.
3. **Push**: the folder becomes the plugin's draft in DataFitch, and the server runs every check
   again in its own runtime. Drafts are not available to pipelines.
4. **Publish**: the draft becomes a numbered, frozen version. Pipelines stay on the version they
   were built with until someone picks a newer one. DataFitch checks the version number fits the
   change (removing a setting needs a major version, for example).

Run it in CI too: `datafitch plugin test` on every pull request, `push` on merge, with an API key
from your CI's secret store. See [API keys and logging in](docs/authentication.md#continuous-integration).

## Examples

| Example | Shows |
|---|---|
| [email-check](examples/email-check) | Column picker and choice settings, a test that expects an error |
| [dedupe-latest](examples/dedupe-latest) | Several column settings, compound keys, an output that removes rows |
| [currency-convert](examples/currency-convert) | Two inputs, a pipeline variable as a fallback, warn or fail on bad data |
| [weather-enrich](examples/weather-enrich) | Calling an HTTPS API through `ctx.http`, a second module, offline tests |
| [group-summary](examples/group-summary) | An output with its own fixed columns, a yes/no setting |

Every example passes its tests and the publishing checks in CI. See [examples/](examples).

## Documentation

| | |
|---|---|
| [Walkthrough](docs/walkthrough.md) | Build a plugin from scratch, step by step, with real output |
| [Install](docs/install.md) | Python, pipx, proxies, upgrading |
| [Quick start](docs/quickstart.md) | The short version: init to publish |
| [Set up your editor](docs/editor-setup.md) | Completions, plugin.yaml checking, debugging |
| [API keys and logging in](docs/authentication.md) | Scopes, profiles, CI, revoking |
| [The plugin folder](docs/plugin-folder.md) | Every file, test cases, what is never sent |
| [Commands](docs/commands.md) | Every command, option and exit code |
| [Local runs and the server](docs/local-and-server.md) | What is identical, what can differ |
| [Troubleshooting](docs/troubleshooting.md) | Common messages and what to do |

The plugin standard itself (every plugin.yaml field, setting types, versioning rules) is documented at
<https://docs.datafitch.io/docs/custom-plugins/overview>.

## Security and privacy

- **What is sent:** `push` sends your plugin's code, docs and test cases to the DataFitch address you
  logged in to, and nothing else. Dot-files, `.env` files, keys, certificates and virtual
  environments are never sent.
- **Your API key** is kept in a file only you can read (or in environment variables), is sent only
  over HTTPS to that address, and is never accepted as a command-line argument.
- **No telemetry:** the CLI collects and sends no usage data.
- **Running plugin code:** `test` and `run` execute plugin code on your machine. Its checks refuse
  file, process and network access outside `ctx.http`, but they are a guardrail, not a sandbox: run
  plugins you trust.

To report a vulnerability, see [SECURITY.md](SECURITY.md).

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md). This repository is
public, and its checks stop secrets and private details from being committed.

## License

[MIT](LICENSE)

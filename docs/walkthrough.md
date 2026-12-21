# Walkthrough: build a plugin from scratch

This walkthrough builds a real plugin, step by step, with the output you will see at each step,
including the mistakes most people make on their first plugin and how the CLI points them out.

By the end you will have **Email check**: a block that marks each row whose e-mail address is
malformed. The finished version, with more settings and tests, is in
[examples/email-check](../examples/email-check).

You need the CLI [installed](install.md). Steps 1 to 7 run entirely on your machine; steps 8 to 11
need a DataFitch account.

## 1. Start from the blank template

```console
$ datafitch plugin init email-check --id acme.email-check --name "Email check"
Created email-check from the 'blank' template.
Next:
  cd email-check
  datafitch plugin test                 run its checks and test cases (they pass)
  then edit plugin.yaml, src/main.py and tests/fixtures/, and test again
Walkthrough: https://github.com/datafitchorg/datafitch-cli/blob/main/docs/walkthrough.md
$ cd email-check
```

Replace `acme` with your own publisher name: your company or team, used for all your plugins.

The blank template is a working plugin that passes its rows through unchanged. Starting from
something that passes, and changing one thing at a time, makes it easy to see what broke.

## 2. Describe the block in plugin.yaml

`plugin.yaml` says what the block needs and gives back. DataFitch builds the block's settings form
from it, and checks pipelines against it before they run. Edit four things:

```yaml
description: Marks each row whose e-mail address is malformed.
category: quality
...
config:
- key: column
  label: E-mail column
  type: columns
  required: true
...
outputs:
  mode: single
  schema:
    passthrough: rows
    add:
    - name: valid_email
      type: BOOLEAN
```

- **config** declares one setting. `type: columns` shows users a picker of the input's columns.
- **outputs**: `passthrough: rows` keeps every input column, and `add` declares the new one, so the
  blocks after this one can use `valid_email` before the pipeline has ever run.

With the YAML extension in your editor ([set up your editor](editor-setup.md)), typos in field names
are underlined as you type.

## 3. Validate, and fix what it finds

```console
$ datafitch plugin validate

plugin.yaml
  ✖ Setting 'column' picks columns and must name a declared input in 'input'.
  ✖ Fixture 'basic' does not set the required setting 'column'.

2 check(s) failed, 0 warning(s).
```

Two real problems:

1. A `columns` setting must say which input's columns to offer. Add `input: rows` under
   `type: columns`.
2. The template's test case does not set the new required setting. You will replace that test
   case in the next step.

`validate` is fast and runs no code, so it suits a save hook or a pre-commit hook.

## 4. Write the test case first

A test case is a folder under `tests/fixtures/`. Rewrite the `basic` one with the cases that
matter, including the awkward ones: an empty cell and an address with spaces around it.

`tests/fixtures/basic/inputs/rows.csv`, one file per input, named after the input's alias:

```csv
id,email
1,ana@example.com
2,ben@example
3,
4,  cy@example.org  
5,dee.example.com
```

`tests/fixtures/basic/config.json`, the settings for this case (a `columns` setting is a list):

```json
{"column": ["email"]}
```

`tests/fixtures/basic/expected.csv`, what the block must return:

```csv
id,email,valid_email
1,ana@example.com,true
2,ben@example,false
3,,false
4,  cy@example.org  ,true
5,dee.example.com,false
```

## 5. Write the code

`src/main.py`:

```python
import re

import pandas as pd
from datafitch_sdk import Context, PluginError

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s.]+$")


def run(inputs: dict, config: dict, ctx: Context) -> pd.DataFrame:
    df = inputs["rows"].copy()
    column = config["column"][0]
    addresses = df[column].fillna("").astype(str)
    df["valid_email"] = addresses.map(lambda a: bool(EMAIL.match(a)))
    return df
```

- `inputs["rows"]` is a pandas DataFrame, one per input, by alias.
- `config` holds the settings, with defaults from plugin.yaml filled in.
- `.copy()` avoids changing the input frame in place.
- `fillna("")`: empty CSV cells arrive as NaN, which is not a string.

## 6. Test it, and read the difference

```console
$ datafitch plugin test
Running with Python 3.11.9, pandas 2.2.3

plugin.yaml
  ✔ plugin.yaml meets the v1 standard.

Code
  ✔ Code parses and uses only allowed modules and calls.

Tests
  ✖ Fixture 'basic': Output differs from expected: row 4, column 'valid_email': expected 'true', got 'false'
      - row 4, column 'valid_email': expected 'true', got 'false'

1 check(s) failed, 0 warning(s).
```

Row 4 is the address with spaces around it. The test case caught it before any pipeline did. Strip
the spaces before matching:

```python
    addresses = df[column].fillna("").astype(str).str.strip()
```

```console
$ datafitch plugin test
...
Tests
  ✔ Fixture 'basic': Output matches expected (5 rows).

All checks passed.
```

### What the checks refuse

Plugins may not reach the machine they run on. Try adding `import os` at the top of `main.py`:

```console
$ datafitch plugin validate
...
Code
  ✖ import of 'os' is not allowed. Allowed: abc, base64, ..., pandas, ..., re, ..., zoneinfo.  src/main.py:1
```

Remove it again. Calls to other services go through `ctx.http`, to hosts listed in plugin.yaml; see
[examples/weather-enrich](../examples/weather-enrich).

## 7. Try it on your own data

`run` is a real run on any CSV file, with settings from the command line:

```console
$ datafitch plugin run --input ../contacts.csv --set 'column=["email"]'
Running with Python 3.11.9, pandas 2.2.3; ctx.test_run is False

  name  email               valid_email
  ----  ------------------  -----------
  Ana   ana@example.com     true
  Ben   ben(at)example.com  false
```

Add `--output result.csv` to save every row. When something surprising turns up, add it as a test
case: copy `tests/fixtures/basic` to a new folder, such as `tests/fixtures/odd-addresses`, and edit
it.

A case that must fail is a test too. Ask for a column that does not exist, and say what error you
expect in `case.yaml`:

```yaml
# tests/fixtures/wrong-column/case.yaml
expectError: has no column
```

For that, the code has to raise a clear error, which users see in the run log:

```python
    if column not in df.columns:
        raise PluginError("The input has no column '%s'. Pick the e-mail column in the settings." % column)
```

## 8. Log in

Create an API key in DataFitch under **Settings > API Keys**, for your plugins' namespace, with the
**Edit plugins** and **Publish plugins** scopes ([more on keys](authentication.md)). Then:

```console
$ datafitch login
DataFitch address (e.g. https://acme.datafitch.com): https://acme.datafitch.com
Paste an API key with the plugins:write scope (Settings > API Keys). It is not shown as you type.
API key:
Logged in to https://acme.datafitch.com as jane, namespace Finance.
Scopes: plugins:write, plugins:publish
```

## 9. Push

```console
$ datafitch plugin push
Created acme.email-check on https://acme.datafitch.com.
Running the checks on the server...

plugin.yaml
  ✔ plugin.yaml meets the v1 standard.
...
All checks passed.
```

The plugin is now a **draft** under **Extras > Plugins** in DataFitch. The server ran the same checks
again in its own runtime, and that result is the one that counts. Open the plugin there to see how
users will see its settings form.

## 10. Publish

Write what this version does in `CHANGELOG.md` (the template already has a `## 1.0.0` section), then:

```console
$ datafitch plugin publish
Publishing acme.email-check 1.0.0 (the server runs every check again first)...
Published acme.email-check 1.0.0. Pipelines can pick it now.
```

Open a pipeline, click **+**, and find **Email check** on the **Tools** tab.

## 11. Change it later

Say you add the **drop** option from the finished example. A new setting is a new feature, so it is
a minor version:

```console
$ datafitch plugin bump minor
Add a '## 1.1.0' section to CHANGELOG.md; publish uses it as the version's notes.
$ # edit plugin.yaml, main.py, add tests/fixtures/drop-invalid, write the changelog
$ datafitch plugin test
$ datafitch plugin push
$ datafitch plugin publish
```

DataFitch checks the number against the change: removing a setting or an output column needs a
major version. Pipelines already using 1.0.0 stay on it until someone picks the new version.

If a colleague edits the same plugin in the browser in the meantime, `push` refuses to overwrite
their work and tells you who saved it. `datafitch plugin status` shows what changed where:

```console
$ datafitch plugin status
Plugin:      acme.email-check
Server:      https://acme.datafitch.com
This folder: changed since the last pull/push
Its draft:   changed since (saved from the browser by sam)
Published:   v1.0.0
```

## Where next

- [examples/](../examples): six complete plugins, each showing different features
- [Split a plugin across files](plugin-folder.md#more-than-one-file): modules, packages and classes
- [The plugin folder](plugin-folder.md): every file, and how test cases are compared
- [Commands](commands.md): every option
- [Keep plugins in CI](authentication.md#continuous-integration): test on every pull request, push
  on merge

# Quick start

From an empty folder to a published plugin in about ten minutes. You need the CLI
[installed](install.md) and, for the last steps, access to DataFitch.

## 1. Create a plugin

```console
$ datafitch plugin templates
blank           One input, passed through unchanged. Start here when nothing else fits.
row-transform   Adds a column computed from others, with a setting. The most common kind.
enrich-api      Looks values up from an HTTPS API through ctx.http, with a secret setting.
route-by-value  Several outputs: sends rows to the route whose value a column equals, the rest to Unmatched.

$ datafitch plugin init fx-convert --id acme.fx-convert --name "FX convert" --template row-transform
$ cd fx-convert
```

The id is `<publisher>.<name>`, lower case. Pick a publisher name for your company or team and use
it for all your plugins. The id cannot change once a version is published.

You now have a working plugin (see [The plugin folder](plugin-folder.md)):

```
plugin.yaml              what the block is: inputs, settings, output columns
src/main.py              the code
tests/fixtures/...       three test cases
README.md, CHANGELOG.md
```

## 2. Run its tests

```console
$ datafitch plugin test
Running with Python 3.11.9, pandas 2.2.3

plugin.yaml
  ✔ plugin.yaml meets the v1 standard.

Code
  ✔ Code parses and uses only allowed modules and calls.

Tests
  ✔ Fixture 'basic': Output matches expected (2 rows).
  ✔ Fixture 'empty-input': Output matches expected (0 rows).
  ✔ Fixture 'negative-factor': Failed as expected.

All checks passed.
```

## 3. Change it

Open `src/main.py` in your editor (see [Set up your editor](editor-setup.md) for completions) and
make the change you want. For example, round the result:

```python
df["amount_scaled"] = (df["amount"] * factor).round(2)
```

Try it on your own data before writing a test for it:

```console
$ datafitch plugin run --input rows=my-sample.csv --set factor=1.1
```

Then update the expected output in `tests/fixtures/basic/expected.csv`, or add a new case: copy a
folder under `tests/fixtures/`, rename it (lower case, digits, `-` and `_`), and edit its files.
Run `datafitch plugin test` until everything passes.

## 4. Log in

Ask a DataFitch admin for an API key, or create one yourself under **Settings > API Keys**:

- **Namespace**: the one your plugins live in
- **Scopes**: **Edit plugins** (`plugins:write`), and **Publish plugins** (`plugins:publish`) if you
  will publish from the command line
- **Expiry**: as short as is practical

Then:

```console
$ datafitch login
DataFitch address (e.g. https://acme.datafitch.com): https://acme.datafitch.com
Paste an API key with the plugins:write scope (Settings > API Keys). It is not shown as you type.
API key:
Logged in to https://acme.datafitch.com as jane, namespace Finance.
```

More in [API keys and logging in](authentication.md).

## 5. Push

```console
$ datafitch plugin push
Created acme.fx-convert on https://acme.datafitch.com.
Running the checks on the server...
...
All checks passed.
```

The plugin is now a draft in DataFitch: it is listed under **Extras > Plugins**, and you can open it
in the browser wizard. Drafts are not available to pipelines yet.

## 6. Publish

Add what changed to `CHANGELOG.md` under a heading for the version in plugin.yaml (`## 1.0.0`), then:

```console
$ datafitch plugin publish
Publishing acme.fx-convert 1.0.0 (the server runs every check again first)...
Published acme.fx-convert 1.0.0. Pipelines can pick it now.
```

In the pipeline editor, the plugin is in the **Tools** tab of the add-block panel.

## 7. The next version

```console
$ datafitch plugin bump patch       # 1.0.0 -> 1.0.1 (or minor, major)
$ # edit, test, add a "## 1.0.1" section to CHANGELOG.md
$ datafitch plugin push
$ datafitch plugin publish
```

DataFitch checks that the version number matches the change: removing a setting or an output column
needs a major version, adding one a minor version. A patch must still pass the previous version's
test cases.

## Working with someone using the browser

If a colleague edits the same plugin in the browser wizard, your next push is refused instead of
overwriting their work:

```console
$ datafitch plugin push
The plugin was saved in the browser by sam since your last pull or push (2026-12-20T10:15:30).
  - to keep their changes: commit or copy yours, then `datafitch plugin pull --force` and redo yours on top;
  - to replace their version with yours: `datafitch plugin push --force`.
```

`datafitch plugin status` shows whether your folder, the server, or both changed since the last sync.
Keeping the plugin folder in git makes combining both sides' changes easy.

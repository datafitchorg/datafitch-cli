# Commands

Every command takes `--help`. Options shared by all commands:

| Option | |
|---|---|
| `--profile NAME` | Use a saved login other than `default` (also: `DF_PROFILE`). |
| `--no-color` | Plain output (also: `NO_COLOR=1`). |

Commands that work on a plugin folder take it as their last argument, and default to the current
folder.

**Exit codes**: `0` done; `1` checks or tests failed; `2` bad usage or a local problem; `3` the
server refused or could not be reached; `4` the plugin changed on the server since your last pull
or push. Scripts and CI can rely on these.

## Account

### login

```console
$ datafitch login [--url URL] [--profile NAME]
```

Asks for the DataFitch address (unless `--url` is given) and an API key, checks them with the server,
and saves them. See [API keys and logging in](authentication.md).

### logout, whoami, profiles

```console
$ datafitch logout [--profile NAME]     # forget a saved login
$ datafitch whoami                      # server, user, namespace, key and scopes in use
$ datafitch profiles                    # saved logins (names and addresses only)
```

## Working locally

None of these need a login.

### templates, init

```console
$ datafitch plugin templates
$ datafitch plugin init DIR --id PUBLISHER.NAME [--name "Display name"] [--template blank|row-transform|enrich-api|route-by-value]
```

Creates `DIR` with a working plugin from the template.

### validate

```console
$ datafitch plugin validate [DIR] [--json] [-v]
```

Checks plugin.yaml and the code without running anything: the manifest rules, `requirements.txt`,
and the code checks (allowed imports and calls, the entry function). Fast enough to run on save.

### test

```console
$ datafitch plugin test [DIR] [--case NAME]... [--publish-checks] [--python PATH] [--json] [-v]
```

Everything `validate` does, then every test case, compared with its expected output. This is what
the server runs on `push`. Each level runs only if the one before passed.

| Option | |
|---|---|
| `--case NAME` | Run only this test case. Repeat for more. |
| `--publish-checks` | Also apply the rules publishing adds: at least one test case, and a README. |
| `--python PATH` | Run the plugin with this interpreter (it needs pandas). |
| `--json` | Print the report as JSON, for scripts and CI. |
| `-v` | Show passing checks, and each case's first rows. |

### run

```console
$ datafitch plugin run [DIR] --input ALIAS=FILE.csv [--config FILE.json] [--set KEY=VALUE]...
                       [--variables FILE.json] [--env-file FILE] [--output FILE.csv] [--rows N] [--test-run]
```

Runs the plugin once on your own data and prints the log and the first rows. Unlike `test`, this
is a real run: `ctx.test_run` is False (unless `--test-run`), so a plugin that calls an API calls it.

| Option | |
|---|---|
| `--input ALIAS=FILE.csv` | An input's rows. With a single input, `--input FILE.csv` is enough. |
| `--config FILE.json` | Settings as a JSON object. |
| `--set KEY=VALUE` | One setting; repeatable; JSON values allowed (`--set factor=1.5`, `--set 'cols=["a","b"]'`). |
| `--variables FILE.json` | Pipeline variables, for `ctx.variable("Name")`: `{"Region": "eu"}`. |
| `--env-file FILE` | Where secret values are; default `.env` in the plugin folder if there is one. |
| `--output FILE.csv` | Write every row of the result, not only the preview. |
| `--rows N` | How many rows to print (default 20). |

**Secret settings** are read from the environment, or the env file, as
`DATAFITCH_SECRET_<KEY>`: for a setting with `key: apiKey`, that is `DATAFITCH_SECRET_APIKEY`.

```console
$ echo 'DATAFITCH_SECRET_APIKEY=...' >> .env       # .env is in .gitignore and never pushed
$ datafitch plugin run --input rows=sample.csv
```

Never put a real secret in `config.json` of a test case: test cases are pushed and stored with the
plugin.

### bump

```console
$ datafitch plugin bump patch|minor|major [DIR]
```

Raises the version in plugin.yaml, changing only that line.

## Working with DataFitch

These need a login (or `DF_URL` and `DF_API_KEY`).

### list

```console
$ datafitch plugin list
```

The plugins in your key's namespace, with their latest published version and last check result.

### pull

```console
$ datafitch plugin pull PUBLISHER.NAME [DIR] [--force]
```

Downloads a plugin into `DIR` (default: the part of the id after the dot) and links the folder to it.
Refuses when `DIR` holds changes that were never pushed, unless `--force`. Local files the server does
not have are left alone and listed.

### status

```console
$ datafitch plugin status [DIR]
```

Whether the folder, the server's draft, or both changed since the last pull or push, and who saved
the server's draft last, from where.

### push

```console
$ datafitch plugin push [DIR] [--force] [--skip-tests] [--json] [-v]
```

Saves the folder as the plugin's draft in DataFitch (creating the plugin the first time), then runs
every check there and prints the server's report.

- If the draft was saved since your last pull or push (in the browser, say), the push is refused with
  exit code 4 and says who saved it. `--force` overwrites it.
- If a plugin with the same id exists but this folder was never linked to it, the push is refused.
  Pull it first, or `--force` to replace it with your folder.
- A draft is saved even when plugin.yaml has problems, so you can look at it in the browser.

### publish

```console
$ datafitch plugin publish [DIR] [-m "What changed" | --changelog-file FILE]
```

Publishes the pushed draft as the version in plugin.yaml. Needs the `plugins:publish` scope.

The notes come from `-m`, `--changelog-file`, or the `## <version>` section of `CHANGELOG.md`.
Publishing is refused when the folder has changes that are not pushed (so you publish what was
tested) or when the server's draft changed since your push. The server runs every check again, and
checks the version number fits the change.

### versions

```console
$ datafitch plugin versions [DIR]
```

The plugin's published versions, with their state (published, deprecated, withdrawn) and who
published them. Deprecating and withdrawing versions are done in the browser.

## Sending files

Needs a key with `streams:write`. Details: [Sending files](data-sync.md), [The local agent](agent.md).

### data push

```console
$ datafitch data push FILE-OR-FOLDER --stream NAME [--pattern GLOBS] [-r] [--process-date D] [--tag T] [--wait SECONDS]
```

Sends a file, or every matching file in a folder, once, in resumable chunks.

### data sync

```console
$ datafitch data sync FOLDER --stream NAME [--pattern GLOBS] [-r] [--watch] [--interval S] [--settle S] [--reset]
```

Sends the folder's new and changed files, remembering what it sent in `.datafitch-sync.json`.

### agent

```console
$ datafitch agent register --name NAME --folder NAME=PATH:STREAM[:PATTERN] [--folder ...] [--no-recursive] [--interval S]
$ datafitch agent run [--once] [--interval S]
$ datafitch agent status
$ datafitch agent folders add NAME=PATH:STREAM[:PATTERN] | datafitch agent folders remove NAME
$ datafitch agent install-service [--print]
```

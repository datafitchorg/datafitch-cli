# API keys and logging in

The CLI talks to DataFitch with an **API key**, never your password. A key belongs to one
namespace and acts as the user who issued it (or another user they choose), with that user's
access. It can do only what its **scopes** allow.

## Getting a key

In DataFitch, **Settings > API Keys > New key**:

| Field | What to choose |
|---|---|
| Name | Something you will recognise in the list, e.g. "Jane's laptop, plugins" |
| Namespace | The namespace your plugins live in. A key works in exactly one. |
| Run as | Yourself, normally. |
| Scopes | **Edit plugins** (`plugins:write`): list, pull, push and run checks. Add **Publish plugins** (`plugins:publish`) only if you publish from the command line. |
| Expiry | As short as is practical. You can always issue another. |

Only someone who may edit plugins can issue a key with these scopes. The key is shown once, when it
is created: copy it straight into `datafitch login`.

`plugins:write` changes drafts only; nothing a pipeline runs changes until a version is published.
That is why publishing is a separate scope.

## Logging in

```console
$ datafitch login
DataFitch address [https://app.datafitch.io]:
API key:
Logged in to https://app.datafitch.io as jane, namespace Finance.
Scopes: plugins:write, plugins:publish
```

Press Enter at the address prompt for DataFitch's hosted service, `https://app.datafitch.io`. If your
company runs DataFitch itself, type its address instead, or pass `--url`.

The key is typed at a hidden prompt, never as a command-line argument, so it does not end up in
your shell history or in the list of running processes.

`datafitch whoami` shows which key is in use and what it can do.

### Where the key is kept

| System | File |
|---|---|
| macOS, Linux | `~/.config/datafitch/credentials.json` (or under `$XDG_CONFIG_HOME`) |
| Windows | `%APPDATA%\datafitch\credentials.json` |

On macOS and Linux the file is created readable by you only (mode 600), and the CLI refuses to use it
if that changes. On Windows it sits in your user profile, which other users cannot read by default.

### Several servers: profiles

```console
$ datafitch login --profile test       # e.g. a test environment
$ datafitch plugin push --profile test
$ DF_PROFILE=test datafitch plugin status
$ datafitch profiles                   # lists names and addresses, never keys
$ datafitch logout --profile test
```

A plugin folder remembers which server it was pulled from or pushed to, and `push` will not quietly
send it somewhere else: pushing to another server creates or looks up the plugin there by its id.

## Continuous integration

In CI, use environment variables instead of `login`; nothing is written to disk:

```yaml
# GitHub Actions
- run: pipx install datafitch-cli
- run: datafitch plugin test
- run: datafitch plugin push
  env:
    DF_URL: https://app.datafitch.io
    DF_API_KEY: ${{ secrets.DATAFITCH_API_KEY }}
```

Give CI its own key, with only the scopes the job needs, and keep it in your CI system's secret
store.

`DF_URL` and `DF_API_KEY` take precedence over any saved profile.

## If a key leaks

Revoke it at once under **Settings > API Keys**. It stops working immediately. Then issue a new one.
The key list shows when each key was last used, and from which address.

## Plugin secrets are different

Secrets your plugin uses (an API key for the service it calls) are *settings* of the plugin
(`type: secret`), filled in by whoever adds the block to a pipeline. They are not your DataFitch
key. For local runs, see `datafitch plugin run` in [Commands](commands.md#run).

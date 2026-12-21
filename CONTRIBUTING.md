# Contributing

Thank you for helping. Bug reports, documentation fixes and pull requests are all welcome.

## Set up

```console
$ git clone https://github.com/datafitchorg/datafitch-cli
$ cd datafitch-cli
$ python3 -m venv .venv && source .venv/bin/activate
$ python -m pip install -e ".[dev]" pre-commit
$ pre-commit install
$ pytest
```

## Before you open a pull request

```console
$ ruff check .
$ pytest
$ python scripts/check_public.py
```

CI runs the same on Python 3.10 to 3.13 and on Linux, macOS and Windows.

## This repository is public

Everything committed here is published, including history: a secret removed in a later commit is
still public. So:

- **Never commit** API keys, passwords, tokens, `.env` files, private keys or certificates, internal
  host names or addresses, personal e-mail addresses, or paths from your machine
  (`/Users/<you>/...`). Use `example.com` and made-up names in examples and tests.
- **Three layers check this**, on every commit (pre-commit) and in CI:
  - `gitleaks`, with `.gitleaks.toml`: known secret formats, over the whole history in CI;
  - `scripts/check_public.py`: DataFitch API keys, private addresses, internal host names, e-mail
    addresses and home-folder paths;
  - GitHub secret scanning with push protection, on the repository.
- **Internal names** that must not appear, but would themselves be private to list in this
  repository, go in a deny-list kept outside it: one regular expression per line. Locally:

  ```console
  $ export PUBLIC_DENYLIST_FILE=~/.config/datafitch-cli/denylist   # your own copy
  $ python scripts/check_public.py
  ```

  In CI the same list comes from the `PUBLIC_DENYLIST` repository secret. Ask a maintainer for it.
- A finding that is deliberate (a documented example) can be allowed by putting `public-ok` and the
  reason in a comment on that line. Reviewers check every such line.
- If something private is committed anyway, **do not just delete it in a new commit**. Tell a
  maintainer: the credential must be revoked, and the history may need rewriting.

## Files you must not edit by hand

These are the DataFitch platform's own files, copied byte for byte, so that local checks give the
server's answer:

- `src/datafitch_sdk/__init__.py`: the SDK plugins import
- `src/datafitch_cli/lint_plugin.py`: the code checks
- `src/datafitch_cli/plugin.schema.json`: the plugin.yaml schema
- `src/datafitch_cli/rules.json`: the rule lists and limits

`tests/test_sources.py` fails if the first three change. To change them, change the platform, then
run `scripts/sync_from_core.py` (maintainers; see [docs/releasing.md](docs/releasing.md)). The SDK's
type hints, `src/datafitch_sdk/__init__.pyi`, are ours: keep them in step with the module.

## Code layout

| File | |
|---|---|
| `cli.py` | The commands and their output. |
| `manifest.py` | Level 1: plugin.yaml rules (a port of the server's validator). |
| `static.py` | Level 2: requirements.txt and the linter. |
| `runner.py` | Writes and runs the same script the server runs for a plugin. |
| `compare.py` | Level 3: test cases against expected output. |
| `package.py` | Plugin folder <-> server draft, and what is never sent. |
| `credentials.py`, `client.py` | Login storage and the HTTP API. |
| `templates.py` | `init`'s starting points. |

Ports of server logic keep the server's messages word for word: users see both.

## Examples

Each folder under `examples/` is a complete plugin, and `tests/test_examples.py` runs
`datafitch plugin test --publish-checks` on all of them. A new example needs:

- the `example.` publisher in its id (`example.<folder name>`), and a version of `1.0.0`;
- a README saying what it does, and a line in `examples/README.md` saying what it shows that the
  others do not;
- test cases for the normal case and at least one awkward one (empty input, bad data, an error);
- only made-up data: `example.com` addresses, invented names and numbers.

## Style

- Python 3.10 compatible; standard library first. A new dependency needs a good reason: everything
  installed runs next to the user's API key.
- Comments say why, not what.
- User-facing messages say what happened and what to do next.

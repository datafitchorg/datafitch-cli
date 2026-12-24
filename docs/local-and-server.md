# Local runs and the server

`datafitch plugin test` is built to give the answer the server gives. This page says how, and where
the two can still differ.

## What is the same

- **The checks.** The plugin.yaml rules are a port of the server's, with the same messages. The
  code checks run the server's own linter, and the lists they use (allowed modules and packages,
  setting and column types, limits) are generated from the server's source.
- **The SDK.** `datafitch_sdk` is the file the server loads into every run, byte for byte.
- **How a plugin runs.** The server writes one Python script per run: it defines the SDK and your
  modules in memory, reads each input with `pandas.read_csv`, builds `ctx`, checks the declared
  inputs and required columns, calls your function, checks it returned a DataFrame, and keeps the
  first 200 rows. The CLI writes the same script and runs it in a separate Python process, in an
  empty temporary folder.
- **The comparison.** Expected and actual rows are compared by the same rules, and differences are
  described in the same words.

The copies are pinned: the test suite fails if they are edited by hand, and a maintainer refreshes
them from the server's source for each release.

## What can differ

| | Why | What to do |
|---|---|---|
| **Python and pandas versions** | Your machine may run a different pandas from your DataFitch server. Results rarely differ, but dtypes and edge cases can. | `test` prints the versions it used. Use `--python` with a matching interpreter for a closer run. `push` always re-runs everything on the server. |
| **Installed packages** | Locally, a package you have installed but the server does not would import. | The code checks refuse imports outside the allowed list, the same list the server uses. |
| **Rules newer than your CLI** | The server's rules can change between CLI releases. | Upgrade the CLI. The server's answer on `push` is the one that counts. |
| **Run time** | A run may take longer or shorter on the server. Both stop after 300 seconds. | Keep test cases small; they are for behaviour, not volume. |
| **Isolation** | Locally, plugin code runs as you, with your access. The code checks stop the obvious ways out, but they are a guardrail, not a sandbox. | Only run plugins you trust, as with any code. |

## Test runs and local runs

| | `datafitch plugin test` | `datafitch plugin run` |
|---|---|---|
| `ctx.test_run` | True | False (True with `--test-run`) |
| Settings | `config.json` as written, plus defaults | `--config`/`--set`, plus defaults |
| Secrets | the setting's value in `config.json` | `DATAFITCH_SECRET_<KEY>` from the environment or `.env` |
| Pipeline variables | none | `--variables FILE.json` |
| Network | `ctx.http`, to declared hosts only | the same |
| Output | compared with `expected.csv` (several outputs: each `expected/<output>.csv`) | printed, or saved with `--output` |

A pipeline run on the server differs from both in one more way: its inputs come from the blocks
before it rather than from CSV files, so column types are the pipeline's, not those pandas guesses
from a CSV. Declare `requiredColumns` with types, and convert explicitly in your code when a type
matters (`pd.to_numeric`, `pd.to_datetime`).

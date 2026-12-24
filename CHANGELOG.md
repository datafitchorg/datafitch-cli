# Changelog

All notable changes to this project. The format follows [Keep a Changelog](https://keepachangelog.com),
and versions follow [Semantic Versioning](https://semver.org).

## Unreleased

- Several outputs: `outputs.mode: multiple` with fixed `ports`, outputs the user adds through a
  setting of the new type `outputs` (`from`), and `main`; at most 16 outputs per block. `run`
  returns a dict of DataFrames, test cases expect `expected/<output>.csv` per output, and `test` and
  `run` show each output. New `route-by-value` template. Needs a DataFitch server with the same
  change.

## 0.1.2

- Three new plugin categories: `audit`, `reconciliation` and `privacy`. Needs a DataFitch server
  with the same change.

## 0.1.1

- Plugins can span several files: modules under `src/` import each other in any order, and folders
  are packages (`from pricing.rules import Rule`, relative imports). A module named like a library
  it would hide (`pandas.py`) is refused. Needs a DataFitch server with the same change.
- A new example, `invoice-checks`: check classes in a package.
- `datafitch --help` and `datafitch plugin --help` show how to get started; `init` says what to do next.
- Install instructions for each platform, and what to run after installing.

## 0.1.0

First release.

- `datafitch_sdk`: the plugin SDK (`Context`, `PluginError`) with type hints.
- Local checks and tests that match the server's: `plugin validate`, `plugin test`, `plugin run`.
- Keeping a folder and DataFitch in step: `plugin pull`, `push`, `status`, `publish`, `versions`,
  with conflict detection against changes made in the browser.
- `plugin init` with three templates, and `plugin bump`.
- Five example plugins under `examples/`, tested in CI, and a step-by-step walkthrough.
- Logins with API keys, saved per profile in a file only you can read, or from `DF_URL` and
  `DF_API_KEY`.

# Changelog

All notable changes to this project. The format follows [Keep a Changelog](https://keepachangelog.com),
and versions follow [Semantic Versioning](https://semver.org).

## Unreleased

- `datafitch login` offers DataFitch's hosted service, `https://app.datafitch.io`, when you press
  Enter at the address prompt. On-premises installs type their own address, or pass `--url`.

## 0.2.0

- `datafitch data push <file-or-folder> --stream NAME`: send files to a stream. Large files go in
  chunks and resume after a dropped connection; `--wait` reports each delivery's load status.
- `datafitch data sync <folder> --stream NAME [--watch]`: send a folder's new and changed files.
  What was sent is kept in `.datafitch-sync.json`; a file is sent once it has stopped changing,
  and a merely touched file is not sent again.
- `datafitch agent`: the local agent. `register` (with your login's key, once; the agent gets its
  own key), `run`, `status`, `folders add/remove` and `install-service` (launchd, systemd or Task
  Scheduler). It connects out only, long-polls DataFitch for "sync now" and stop, and sends only the
  folders listed in its config. Needs a DataFitch server with resumable uploads and agents.
- `kind: load | transform | combine | write`. A loader declares no inputs; a combiner with fewer
  than two is warned.
- Settings of type `list`: a repeating group whose `fields` are the settings of one row. Each row
  gets its fields' defaults; `run` receives a list of dicts.
- Output columns named by a setting: `nameFrom: <text setting>` on a column. Tests and `run` declare
  and check the column under the name the settings give it.
- Settings grouped into sections: `group` on a setting, and `groups` (name, description, collapsed)
  for their order. `help` (Markdown) and `example` on settings, and on inputs, whose example is a few
  CSV rows. Checked as the server checks them.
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

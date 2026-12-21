# Changelog

All notable changes to this project. The format follows [Keep a Changelog](https://keepachangelog.com),
and versions follow [Semantic Versioning](https://semver.org).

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

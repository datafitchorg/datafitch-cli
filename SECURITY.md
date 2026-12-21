# Security

## Reporting a vulnerability

Please report security problems privately, through GitHub: on this repository's **Security** tab,
choose **Report a vulnerability**. Do not open a public issue.

Include what you found, how to reproduce it, and what an attacker could do with it. We will
acknowledge your report, keep you informed while we fix it, and credit you in the release notes if
you wish.

If you found a DataFitch API key or other credential published somewhere, report it the same way so
it can be revoked.

## What the CLI does with your data

- **Your API key** is read from `DF_API_KEY` or from the credentials file written by
  `datafitch login`, which is readable by you only. It is sent only to the DataFitch address you
  logged in to, over HTTPS with certificate checks always on (plain HTTP is allowed for `localhost`
  only). It is never accepted as a command-line argument and never written to a plugin folder.
- **Your plugin** (plugin.yaml, text files and test cases) is sent to that address on `push`.
  Dot-files, `.env` and `*.env` files, keys, certificates, files named like credentials, virtual
  environments and caches are never sent. See [docs/plugin-folder.md](docs/plugin-folder.md).
- **Nothing else** is collected or sent: no telemetry, no usage statistics, no other servers.

## Running plugin code

`datafitch plugin test` and `run` execute the plugin's Python code on your machine, as you. The
code checks refuse the obvious ways to reach the host (files, processes, sockets), but they are a
guardrail, not a sandbox. Run only plugins whose code you trust, as you would any program.

## Supported versions

Security fixes go into the latest release. Upgrade with `pipx upgrade datafitch-cli`.

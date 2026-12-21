# Install

## 1. Python

You need Python 3.10 or newer. DataFitch runs plugins on Python 3.11, so 3.11 gives the closest
match, but any supported version works for writing and testing.

Check what you have:

```console
$ python3 --version        # macOS and Linux
> py --version             # Windows
```

If you need one: [python.org/downloads](https://www.python.org/downloads/), or your system's
package manager (`brew install python@3.11`, `sudo apt install python3.11 python3.11-venv`).

## 2. The CLI

### Recommended: pipx

[pipx](https://pipx.pypa.io) installs command-line tools in their own environment, so they never
clash with your projects' packages, and puts `datafitch` on your PATH.

```console
$ python3 -m pip install --user pipx
$ python3 -m pipx ensurepath          # then open a new terminal
$ pipx install datafitch-cli
```

### Or: in a virtual environment

Use this when you want the SDK available to your editor in the same environment as your plugin
(see [Set up your editor](editor-setup.md)):

```console
$ python3 -m venv .venv
$ source .venv/bin/activate           # Windows: .venv\Scripts\activate
$ python -m pip install datafitch-cli
```

### Or: from source

```console
$ python3 -m pip install "git+https://github.com/datafitchorg/datafitch-cli"
```

## 3. Check it works

```console
$ datafitch --version
datafitch-cli 0.1.0 (plugin rules v1)

$ datafitch plugin init hello --id acme.hello
$ datafitch plugin test hello
```

The last command should end with **All checks passed.** If `datafitch` is not found, use
`python3 -m datafitch_cli` in its place, or open a new terminal after `pipx ensurepath`.

## Upgrading and removing

```console
$ pipx upgrade datafitch-cli          # or: python -m pip install --upgrade datafitch-cli
$ pipx uninstall datafitch-cli
```

Uninstalling leaves your saved logins in place. To remove them too, run `datafitch logout` for each
profile first, or delete the credentials file (see [API keys and logging in](authentication.md)).

## Which pandas runs my plugin?

`datafitch plugin test` and `run` use the Python that runs the CLI, and print its version and
pandas version at the top. To run plugins with a different interpreter (one that matches your
DataFitch server's, say), pass `--python`:

```console
$ datafitch plugin test --python ~/.pyenv/versions/3.11.9/bin/python
```

That interpreter needs pandas installed. See [Local runs and the server](local-and-server.md).

## Behind a company proxy or certificate authority

- Proxies: the CLI honours the standard `HTTPS_PROXY` and `NO_PROXY` variables.
- A company certificate authority: set `DF_CA_BUNDLE` to its PEM file. Certificate checks are
  always on; there is no option to turn them off.

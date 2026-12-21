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

Install pipx with your system's package manager:

| System | Install pipx |
|---|---|
| macOS ([Homebrew](https://brew.sh)) | `brew install pipx` then `pipx ensurepath` |
| Debian, Ubuntu | `sudo apt install pipx` then `pipx ensurepath` |
| Fedora | `sudo dnf install pipx` then `pipx ensurepath` |
| Windows (PowerShell) | `py -m pip install --user pipx` then `py -m pipx ensurepath` |

**Open a new terminal**: `ensurepath` adds pipx's folder (`~/.local/bin` on macOS and Linux) to your
PATH, and only new terminals see the change. Then:

```console
$ pipx install datafitch-cli
```

On macOS, use Homebrew's pipx rather than `python3 -m pip install pipx`: the `python3` that comes
with macOS is too old for the CLI. Homebrew's pipx brings a recent Python of its own.

If pipx says `'~/.local/bin' is not on your PATH` and you already ran `pipx ensurepath`, open a new
terminal. To use `datafitch` in the current one, run `export PATH="$HOME/.local/bin:$PATH"`.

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
datafitch-cli 0.1.1 (plugin rules v1)
```

If `datafitch` is not found, open a new terminal (after `pipx ensurepath`), or use
`python3 -m datafitch_cli` in its place.

## 4. After you install: your first plugin

```console
$ mkdir -p ~/plugins && cd ~/plugins
$ datafitch plugin templates
$ datafitch plugin init my-first --id acme.my-first --template row-transform
$ cd my-first
$ datafitch plugin test
```

The last command should end with **All checks passed.** Then open the folder in your editor, change
`plugin.yaml`, `src/main.py` and the test cases, and test again. `datafitch --help` lists these
steps; the [quick start](quickstart.md) and the [walkthrough](walkthrough.md) take it from here.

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

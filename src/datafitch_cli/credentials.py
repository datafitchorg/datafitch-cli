"""
Where the CLI finds the DataFitch address and the API key.

In order:

1. ``DF_URL`` and ``DF_API_KEY`` in the environment (what CI should use; nothing touches disk);
2. a profile saved by ``datafitch login``, in the credentials file (``DF_PROFILE`` or ``--profile``
   picks one; ``default`` otherwise).

The credentials file is ``$XDG_CONFIG_HOME/datafitch/credentials.json`` (``~/.config/...`` when that
is unset), or ``%APPDATA%\\datafitch\\credentials.json`` on Windows. It is created readable by you
alone (mode 600) and the CLI refuses a file that others can read. The key is never taken from a
command-line argument, where shell history and the process list would keep it.
"""
import json
import os
import stat
import sys


class CredentialsError(Exception):
    """No usable address or key."""


def config_dir():
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "datafitch")


def credentials_path():
    return os.path.join(config_dir(), "credentials.json")


# DataFitch's hosted service: what `datafitch login` offers when you press Enter. Its API answers
# command-line clients; on-premises installs type their own address.
DEFAULT_URL = "https://app.datafitch.io"


def _load_file():
    path = credentials_path()
    if not os.path.isfile(path):
        return {"profiles": {}}
    if sys.platform != "win32":
        mode = stat.S_IMODE(os.stat(path).st_mode)
        if mode & (stat.S_IRWXG | stat.S_IRWXO):
            raise CredentialsError(
                "%s can be read by other users (mode %o). Run: chmod 600 %s" % (path, mode, path)
            )
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except ValueError:
        raise CredentialsError("%s is not valid JSON. Delete it and run `datafitch login` again." % path) from None
    data.setdefault("profiles", {})
    return data


def _save_file(data):
    path = credentials_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if sys.platform != "win32":
        os.chmod(os.path.dirname(path), 0o700)
    # Created with 600 from the start, so there is no moment when it is readable by others.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    if sys.platform != "win32":
        os.chmod(path, 0o600)


def profile_name(explicit=None):
    return explicit or os.environ.get("DF_PROFILE") or "default"


def resolve(profile=None):
    """(url, api_key, where_from). Raises CredentialsError when either is missing."""
    url = os.environ.get("DF_URL")
    key = os.environ.get("DF_API_KEY")
    source = "environment"
    if not (url and key):
        name = profile_name(profile)
        saved = _load_file()["profiles"].get(name) or {}
        url = url or saved.get("url")
        key = key or saved.get("apiKey")
        source = "profile '%s'" % name if saved else "environment"
    if not url:
        raise CredentialsError("No DataFitch address. Run `datafitch login`, or set DF_URL (e.g. %s)." % DEFAULT_URL)
    if not key:
        raise CredentialsError("No API key. Run `datafitch login`, or set DF_API_KEY to a key with the plugins:write scope.")
    return normalise_url(url), key, source


def normalise_url(url):
    url = url.strip().rstrip("/")
    if not url.startswith(("https://", "http://")):
        raise CredentialsError("The DataFitch address must start with https:// (got %r)." % url)
    if url.startswith("http://") and not _is_local(url):
        # An API key sent over plain HTTP can be read by anyone on the network path.
        raise CredentialsError("Use https:// for %s. Plain http:// is allowed for localhost only." % url)
    return url


def _is_local(url):
    host = url.split("://", 1)[1].split("/", 1)[0].split(":", 1)[0].lower()
    return host in ("localhost", "127.0.0.1", "::1", "[::1]")


def save(profile, url, key):
    data = _load_file()
    data["profiles"][profile_name(profile)] = {"url": normalise_url(url), "apiKey": key}
    _save_file(data)
    return credentials_path()


def remove(profile):
    data = _load_file()
    removed = data["profiles"].pop(profile_name(profile), None) is not None
    if removed:
        _save_file(data)
    return removed


def profiles():
    """Saved profiles: name -> url (never the key)."""
    return {name: p.get("url") for name, p in _load_file()["profiles"].items()}

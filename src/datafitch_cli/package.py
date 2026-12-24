"""
A plugin folder on disk, and the draft the DataFitch server stores, are the same thing:

    plugin.yaml                          the manifest
    src/main.py, src/*.py                the code
    README.md, CHANGELOG.md              docs
    requirements.txt                     optional pins (only packages the runtime has)
    tests/fixtures/<name>/inputs/<alias>.csv
    tests/fixtures/<name>/config.json    the settings for this case
    tests/fixtures/<name>/expected.csv   what the plugin must return
    tests/fixtures/<name>/expected/<output>.csv   with several outputs: what each must return
    tests/fixtures/<name>/case.yaml      optional: tolerance, ignoreOrder, ignoreColumns, expectError

``read`` turns a folder into a draft (``{"manifest", "files", "fixtures"}``) and ``write`` the other
way. Nothing hidden is sent: dot-files and dot-folders (``.env``, ``.git``, ``.datafitch``, ``.venv``)
are skipped, as are caches, virtual environments, ``*.env`` files, keys, certificates and files named
like credentials (``credentials.json``, ``secrets.yaml``, ``id_rsa``...).

``.datafitch/state.json`` remembers which server plugin the folder came from and the draft as it
was at the last pull or push, so a push can say "this was changed on the server since" and a pull
can refuse to overwrite edits you have not pushed. It holds no credentials.
"""
import hashlib
import json
import os
import re

import yaml

from .manifest import FILE_PATH

MANIFEST_FILE = "plugin.yaml"
FIXTURES_DIR = os.path.join("tests", "fixtures")
STATE_DIR = ".datafitch"
STATE_FILE = os.path.join(STATE_DIR, "state.json")
SCHEMA_FILE = os.path.join(STATE_DIR, "plugin.schema.json")
SCHEMA_MODELINE = "# yaml-language-server: $schema=.datafitch/plugin.schema.json"

#: Never sent: environment files, keys, certificates, keystores, and well-known credential files.
SECRET_SUFFIXES = (".env", ".pem", ".key", ".p12", ".pfx", ".crt", ".cer", ".der", ".jks", ".keystore", ".kdbx")
SECRET_NAMES = {"credentials.json", "secrets.json", "secrets.yaml", "secrets.yml", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "netrc", "_netrc"}
SKIP_DIRS = {"__pycache__", "node_modules", "venv", "env", "build", "dist", "out"}
SKIP_SUFFIXES = (".pyc", ".pyo", ".egg-info")

#: Written into new plugin folders, so the things above also stay out of git.
GITIGNORE = """\
# Local state from the datafitch CLI (server ids, last sync). Not secret, but machine-specific.
.datafitch/
# Secrets for local runs. Never commit these.
.env
*.env
# Python
__pycache__/
*.pyc
.venv/
venv/
# Output of `datafitch plugin run --output`
out/
"""


class PackageError(Exception):
    """The folder is not a plugin, or a file in it cannot be sent."""


def read(folder):
    """The draft in ``folder``: {"manifest", "files", "fixtures"}."""
    manifest_path = os.path.join(folder, MANIFEST_FILE)
    if not os.path.isfile(manifest_path):
        raise PackageError("%s has no plugin.yaml. Run this in a plugin folder, or create one with `datafitch plugin init`." % os.path.abspath(folder))
    with open(manifest_path, encoding="utf-8") as f:
        try:
            manifest = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise PackageError("plugin.yaml is not valid YAML: %s" % e) from None
    return {"manifest": manifest, "files": read_files(folder), "fixtures": read_fixtures(folder)}


def read_files(folder):
    """Every text file of the plugin except plugin.yaml and the tests, by path relative to the folder."""
    files = {}
    root = os.path.abspath(folder)
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root)
        rel_dir = "" if rel_dir == "." else rel_dir.replace(os.sep, "/")
        # Prune in place so os.walk does not descend into them.
        dirnames[:] = sorted(
            d for d in dirnames
            if not d.startswith(".")
            and d not in SKIP_DIRS
            and not d.endswith(SKIP_SUFFIXES)
            and not os.path.isfile(os.path.join(dirpath, d, "pyvenv.cfg"))
            and not (rel_dir == "" and d == "tests")
        )
        for name in sorted(filenames):
            path = (rel_dir + "/" + name) if rel_dir else name
            if path == MANIFEST_FILE or name.startswith(".") or name.endswith(SKIP_SUFFIXES):
                continue
            if name.lower().endswith(SECRET_SUFFIXES) or name.lower() in SECRET_NAMES:
                continue
            if not FILE_PATH.match(path):
                raise PackageError("'%s' cannot be sent: file paths may use letters, digits, '.', '_', '-' and '/' only." % path)
            full = os.path.join(dirpath, name)
            try:
                with open(full, encoding="utf-8") as f:  # universal newlines, as in _text()
                    files[path] = f.read()
            except UnicodeDecodeError:
                raise PackageError("'%s' is not a UTF-8 text file. Plugins are text only; remove it or move it out of the folder." % path) from None
    return files


def read_fixtures(folder):
    """The test cases under tests/fixtures/, sorted by name."""
    base = os.path.join(folder, FIXTURES_DIR)
    if not os.path.isdir(base):
        return []
    fixtures = []
    for name in sorted(os.listdir(base)):
        case_dir = os.path.join(base, name)
        if name.startswith(".") or not os.path.isdir(case_dir):
            continue
        fixture = {"name": name, "inputs": {}, "config": {}}
        inputs_dir = os.path.join(case_dir, "inputs")
        if os.path.isdir(inputs_dir):
            for file in sorted(os.listdir(inputs_dir)):
                if file.endswith(".csv"):
                    fixture["inputs"][file[: -len(".csv")]] = _text(os.path.join(inputs_dir, file))
        config_path = os.path.join(case_dir, "config.json")
        if os.path.isfile(config_path):
            try:
                fixture["config"] = json.loads(_text(config_path) or "{}")
            except ValueError as e:
                raise PackageError("tests/fixtures/%s/config.json is not valid JSON: %s" % (name, e)) from None
        expected_path = os.path.join(case_dir, "expected.csv")
        if os.path.isfile(expected_path):
            fixture["expected"] = _text(expected_path)
        expected_dir = os.path.join(case_dir, "expected")
        if os.path.isdir(expected_dir):
            outputs = {}
            for file in sorted(os.listdir(expected_dir)):
                if file.endswith(".csv") and not file.startswith("."):
                    outputs[file[: -len(".csv")]] = _text(os.path.join(expected_dir, file))
            if outputs:
                fixture["expectedOutputs"] = outputs
        case_path = os.path.join(case_dir, "case.yaml")
        if os.path.isfile(case_path):
            try:
                options = yaml.safe_load(_text(case_path)) or {}
            except yaml.YAMLError as e:
                raise PackageError("tests/fixtures/%s/case.yaml is not valid YAML: %s" % (name, e)) from None
            fixture["options"] = {k: v for k, v in options.items() if k in ("tolerance", "ignoreOrder", "ignoreColumns", "expectError")}
        fixtures.append(fixture)
    return fixtures


def write(folder, draft):
    """Writes a draft into ``folder``: plugin.yaml, its files and its test cases. Replaces the test cases."""
    os.makedirs(folder, exist_ok=True)
    manifest = draft.get("manifest") or {}
    with open(os.path.join(folder, MANIFEST_FILE), "w", encoding="utf-8", newline="\n") as f:
        f.write(SCHEMA_MODELINE + "\n")
        yaml.safe_dump(manifest, f, sort_keys=False, allow_unicode=True, default_flow_style=False, width=120)
    for path, text in (draft.get("files") or {}).items():
        if path.startswith("/") or ".." in path.split("/") or not FILE_PATH.match(path):
            raise PackageError("The server sent a file with an unsafe path: %r" % path)
        full = os.path.join(folder, *path.split("/"))
        os.makedirs(os.path.dirname(full) or folder, exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="") as f:
            f.write(text or "")
    base = os.path.join(folder, FIXTURES_DIR)
    if os.path.isdir(base):
        _remove_fixtures(base)
    for fixture in draft.get("fixtures") or []:
        name = fixture.get("name") or ""
        if not re.match(r"^[a-z0-9][a-z0-9-_]{0,62}$", name):
            raise PackageError("The server sent a test case with an unsafe name: %r" % name)
        case_dir = os.path.join(base, name)
        os.makedirs(os.path.join(case_dir, "inputs"), exist_ok=True)
        for alias, text in (fixture.get("inputs") or {}).items():
            if not re.match(r"^[a-z_][a-z0-9_]{0,62}$", alias):
                raise PackageError("The server sent an input with an unsafe name: %r" % alias)
            _write(os.path.join(case_dir, "inputs", alias + ".csv"), text)
        _write(os.path.join(case_dir, "config.json"), json.dumps(fixture.get("config") or {}, indent=2, ensure_ascii=False) + "\n")
        if fixture.get("expected") is not None:
            _write(os.path.join(case_dir, "expected.csv"), fixture["expected"])
        expected_outputs = fixture.get("expectedOutputs") or {}
        for output in expected_outputs:
            if not _safe_output_file(output):
                raise PackageError("The server sent an expected output with an unsafe name: %r" % output)
        if expected_outputs:
            os.makedirs(os.path.join(case_dir, "expected"), exist_ok=True)
            for output, text in expected_outputs.items():
                _write(os.path.join(case_dir, "expected", output + ".csv"), text)
        options = {k: v for k, v in (fixture.get("options") or {}).items() if v not in (None, [], False, "")}
        if options:
            _write(os.path.join(case_dir, "case.yaml"), yaml.safe_dump(options, sort_keys=False, allow_unicode=True))
    ensure_support_files(folder)


def _safe_output_file(name):
    """An expected output's key (a port name, or an output's id or label) is a file name: no folders, nothing hidden."""
    return (isinstance(name, str) and name.strip() == name and 0 < len(name) <= 80 and not name.startswith(".")
            and not any(ch in name for ch in '/\\:*?"<>|') and not any(ord(ch) < 32 for ch in name))


def ensure_support_files(folder):
    """The .gitignore of a new plugin folder, and the schema editors use to check plugin.yaml."""
    gitignore = os.path.join(folder, ".gitignore")
    if not os.path.exists(gitignore):
        _write(gitignore, GITIGNORE)
    from importlib import resources

    os.makedirs(os.path.join(folder, STATE_DIR), exist_ok=True)
    _write(os.path.join(folder, SCHEMA_FILE), resources.files("datafitch_cli").joinpath("plugin.schema.json").read_text(encoding="utf-8"))


def _remove_fixtures(base):
    """Deletes tests/fixtures/<name>/ folders the CLI wrote: only .csv, .json and .yaml files inside."""
    for name in os.listdir(base):
        case_dir = os.path.join(base, name)
        if not os.path.isdir(case_dir):
            continue
        for dirpath, dirnames, filenames in os.walk(case_dir, topdown=False):
            for file in filenames:
                if file.endswith((".csv", ".json", ".yaml")):
                    os.remove(os.path.join(dirpath, file))
            for d in dirnames:
                full = os.path.join(dirpath, d)
                if not os.listdir(full):
                    os.rmdir(full)
        if not os.listdir(case_dir):
            os.rmdir(case_dir)


def fingerprint(draft):
    """A hash of the draft's content, to tell whether it changed since the last sync."""
    content = {"manifest": draft.get("manifest"), "files": draft.get("files") or {}, "fixtures": _normal_fixtures(draft.get("fixtures"))}
    return hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _normal_fixtures(fixtures):
    out = []
    for f in sorted(fixtures or [], key=lambda x: x.get("name") or ""):
        options = {k: v for k, v in (f.get("options") or {}).items() if v not in (None, [], False, "")}
        normal = {"name": f.get("name"), "inputs": f.get("inputs") or {}, "config": f.get("config") or {},
                  "expected": f.get("expected"), "options": options}
        if f.get("expectedOutputs"):
            # Only when there are some, so a single-output plugin's fingerprint stays what it was.
            normal["expectedOutputs"] = f["expectedOutputs"]
        out.append(normal)
    return out


def load_state(folder):
    path = os.path.join(folder, STATE_FILE)
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except ValueError:
        return {}


def save_state(folder, server, plugin, draft):
    """Remembers the server plugin this folder matches, as of now."""
    state = {
        "server": server,
        "pluginId": plugin.get("id"),
        "pluginKey": plugin.get("pluginKey"),
        "updateDate": plugin.get("updateDate"),
        "fingerprint": fingerprint(draft),
    }
    os.makedirs(os.path.join(folder, STATE_DIR), exist_ok=True)
    _write(os.path.join(folder, STATE_FILE), json.dumps(state, indent=2) + "\n")
    return state


def draft_of(plugin):
    """The draft part of a plugin the server returned."""
    return {"manifest": plugin.get("manifest"), "files": plugin.get("files") or {}, "fixtures": plugin.get("fixtures") or []}


def _text(path):
    # Universal newlines: a file saved with Windows line endings is sent with "\n", as the server
    # (and every other copy of the plugin) has it.
    with open(path, encoding="utf-8") as f:
        return f.read()


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text or "")

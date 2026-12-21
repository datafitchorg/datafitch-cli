"""
Level 1: plugin.yaml and the package's shape, without running anything.

A line-for-line port of the server's manifest validator, with the same messages, so a plugin that
passes here passes there. Every problem is reported, not just the first, and each names the field
it is about.
"""
import re

from . import rules
from .report import FAIL, Report
from .rules import L1

PLUGIN_ID = re.compile(r"^[a-z][a-z0-9-]{1,38}\.[a-z][a-z0-9-]{1,58}$")
IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
CONFIG_KEY = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,62}$")
FIXTURE_NAME = re.compile(r"^[a-z0-9][a-z0-9-_]{0,62}$")
HOST = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
SEMVER = re.compile(r"^(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})(?:-([0-9A-Za-z]+(?:\.[0-9A-Za-z]+)*))?$")
FILE_PATH = re.compile(r"^[A-Za-z0-9._/-]{1,200}$")
FUNCTION = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def java_str(value):
    """A value as the server's Java side writes it: true/false lower case, None as 'null'."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _blank(value):
    return value is None or (isinstance(value, str) and not value.strip())


def _sorted(values):
    return "[" + ", ".join(sorted(values)) + "]"


def validate(manifest, files, fixtures, for_publish=False, report=None):
    """Checks plugin.yaml, the files and the test cases. Returns the report it added to."""
    r = report if report is not None else Report()
    if manifest is None:
        r.fails(L1, "manifest.missing", "There is no plugin.yaml.")
        return r
    if not isinstance(manifest, dict):
        r.fails(L1, "manifest", "plugin.yaml must be a mapping of keys to values.")
        return r
    before = len(r.checks)
    _identity(manifest, r)
    _runtime(manifest, files, r)
    aliases = _inputs(manifest, r)
    _config(manifest, aliases, r)
    _outputs(manifest, aliases, r)
    _permissions(manifest, r)
    _resources(manifest, r)
    _files(files, for_publish, r)
    _fixtures(manifest, aliases, fixtures, for_publish, r)
    if not any(c["status"] == FAIL for c in r.checks[before:]):
        r.passes(L1, "manifest.valid", "plugin.yaml meets the v1 standard.")
    return r


def _identity(m, r):
    if m.get("apiVersion") != rules.API_VERSION:
        r.fails(L1, "apiVersion", "apiVersion must be '%s'." % rules.API_VERSION)
    if not isinstance(m.get("id"), str) or not PLUGIN_ID.match(m["id"]):
        r.fails(L1, "id", "id must be <publisher>.<name> in lower case, letters, digits and dashes, e.g. acme.currency-normalize.")
    name = m.get("name")
    if _blank(name) or len(str(name)) > 80:
        r.fails(L1, "name", "name is required, at most 80 characters.")
    version = m.get("version")
    if not isinstance(version, str) or not SEMVER.match(version.strip()):
        r.fails(L1, "version", "version must be MAJOR.MINOR.PATCH, e.g. 1.0.0.")
    description = m.get("description")
    if _blank(description) or len(str(description)) > 500:
        r.fails(L1, "description", "description is required, at most 500 characters.")
    if m.get("category") not in rules.CATEGORIES:
        r.fails(L1, "category", "category must be one of %s." % _sorted(rules.CATEGORIES))
    tags = m.get("tags")
    if isinstance(tags, list) and len(tags) > 10:
        r.fails(L1, "tags", "At most 10 tags.")


def _runtime(m, files, r):
    runtime = m.get("runtime")
    if runtime not in rules.RUNTIMES:
        if isinstance(runtime, str) and runtime.startswith("java"):
            r.fails(L1, "runtime", "Java plugins arrive with the sandboxed plugin runner. Use runtime: python3.11 for now.")
        else:
            r.fails(L1, "runtime", "runtime must be one of %s." % _sorted(rules.RUNTIMES))
    file = rules.entry_file(m)
    fn = rules.entry_function(m)
    if not FUNCTION.match(fn):
        r.fails(L1, "entrypoint", "entrypoint must be <file>:<function>, e.g. src/main.py:run.")
    if files is None or file not in files:
        r.fails(L1, "entrypoint.file", "The entry file '%s' is not in the package." % file)
    elif not file.endswith(".py"):
        r.fails(L1, "entrypoint.file", "The entry file must be a .py file.")


def _inputs(m, r):
    aliases = []
    inputs = m.get("inputs")
    if not inputs:
        r.fails(L1, "inputs", "Declare at least one input. A block with no input has nothing to work on.")
        return aliases
    for i, spec in enumerate(inputs):
        at = "inputs[%d]" % i
        alias = spec.get("alias") if isinstance(spec, dict) else None
        if not isinstance(alias, str) or not IDENTIFIER.match(alias):
            r.fails(L1, at + ".alias", "%s.alias must be a lower-case identifier, e.g. orders." % at)
            continue
        if alias in aliases:
            r.fails(L1, at + ".alias", "The input alias '%s' is declared twice." % alias)
        else:
            aliases.append(alias)
        _columns(spec.get("requiredColumns"), "%s.requiredColumns" % at, r)
    return aliases


def _config(m, aliases, r):
    keys = set()
    fields = m.get("config") or []
    if len(fields) > 40:
        r.fails(L1, "config", "At most 40 settings.")
    perms = m.get("permissions") if isinstance(m.get("permissions"), dict) else None
    for i, f in enumerate(fields):
        at = "config[%d]" % i
        key = f.get("key") if isinstance(f, dict) else None
        if not isinstance(key, str) or not CONFIG_KEY.match(key):
            r.fails(L1, at + ".key", "%s.key must be an identifier, e.g. targetCurrency." % at)
            continue
        at = "config." + key
        if key.lower() in keys:
            r.fails(L1, at, "The setting '%s' is declared twice." % key)
        keys.add(key.lower())
        if _blank(f.get("label")):
            r.fails(L1, at + ".label", "Setting '%s' needs a label." % key)
        ftype = f.get("type")
        if ftype not in rules.CONFIG_TYPES:
            r.fails(L1, at + ".type", "Setting '%s' type must be one of %s." % (key, _sorted(rules.CONFIG_TYPES)))
            continue
        default = f.get("default")
        if ftype == "enum":
            options = f.get("options")
            if not options:
                r.fails(L1, at + ".options", "Setting '%s' is an enum and needs options." % key)
            elif default is not None and java_str(default) not in options:
                r.fails(L1, at + ".default", "The default of '%s' is not one of its options." % key)
        elif ftype == "columns":
            if f.get("input") not in aliases:
                r.fails(L1, at + ".input", "Setting '%s' picks columns and must name a declared input in 'input'." % key)
        elif ftype == "connector":
            if perms is None or perms.get("connectors") != "config":
                r.fails(L1, at, "Setting '%s' picks a connector, so permissions.connectors must be 'config'." % key)
        elif ftype == "secret":
            if perms is None or perms.get("secrets") != "config":
                r.fails(L1, at, "Setting '%s' is a secret, so permissions.secrets must be 'config'." % key)
            if default is not None:
                r.fails(L1, at + ".default", "A secret cannot have a default value.")
        elif ftype == "number":
            if default is not None and not is_number(default):
                r.fails(L1, at + ".default", "The default of '%s' must be a number." % key)
        elif ftype == "boolean":
            if default is not None and not isinstance(default, bool):
                r.fails(L1, at + ".default", "The default of '%s' must be true or false." % key)
        # string, text, date, code, json: any default is text.


def _outputs(m, aliases, r):
    out = m.get("outputs")
    schema = out.get("schema") if isinstance(out, dict) else None
    if not isinstance(schema, dict):
        r.fails(L1, "outputs", "Declare outputs.schema: what the block returns, so later blocks can bind to its columns.")
        return
    mode = out.get("mode") or "single"
    if mode == "multiple":
        r.fails(L1, "outputs.mode", "Multiple outputs arrive in a later version of the standard. Use mode: single.")
    elif mode != "single":
        r.fails(L1, "outputs.mode", "outputs.mode must be 'single'.")
    passthrough = schema.get("passthrough")
    if not _blank(passthrough):
        if passthrough not in aliases:
            r.fails(L1, "outputs.schema.passthrough", "passthrough must name a declared input, not '%s'." % passthrough)
        if schema.get("columns"):
            r.fails(L1, "outputs.schema.columns",
                    "Use 'add' with passthrough; 'columns' replaces the input's columns and cannot be combined with it.")
        _columns(schema.get("add"), "outputs.schema.add", r)
    else:
        if not schema.get("columns"):
            r.fails(L1, "outputs.schema.columns", "Without passthrough, list the output columns in outputs.schema.columns.")
        _columns(schema.get("columns"), "outputs.schema.columns", r)


def _permissions(m, r):
    p = m.get("permissions")
    if not isinstance(p, dict):
        return
    network = p.get("network") or []
    for host in network:
        if not isinstance(host, str) or not HOST.match(host):
            r.fails(L1, "permissions.network", "'%s' is not a host name. List exact hosts, e.g. api.example.com; wildcards are not allowed." % java_str(host))
    for key in ("connectors", "secrets"):
        value = p.get(key) or "none"
        if value not in ("none", "config"):
            r.fails(L1, "permissions." + key, "permissions.%s must be 'none' or 'config'." % key)
    if network:
        hosts = ", ".join(java_str(h) for h in network)
        r.warns(L1, "permissions.network", "This plugin asks for network access to %s. Users see this before they add it." % hosts)


def _resources(m, r):
    res = m.get("resources")
    if not isinstance(res, dict):
        return
    memory, timeout, max_rows = res.get("memoryMb"), res.get("timeoutSec"), res.get("maxRows")
    # A value that is not a number at all fails too (the server refuses to read it).
    if memory is not None and (not is_number(memory) or memory < 128 or memory > 8192):
        r.fails(L1, "resources.memoryMb", "resources.memoryMb must be between 128 and 8192.")
    if timeout is not None and (not is_number(timeout) or timeout < 1 or timeout > 900):
        r.fails(L1, "resources.timeoutSec", "resources.timeoutSec must be between 1 and 900.")
    if max_rows is not None and (not is_number(max_rows) or max_rows < 1):
        r.fails(L1, "resources.maxRows", "resources.maxRows must be positive.")


def _files(files, for_publish, r):
    if files is None:
        return
    total = 0
    for path, text in files.items():
        if path.startswith("/") or ".." in path or "\\" in path or not FILE_PATH.match(path):
            r.fails(L1, "files", "'%s' is not an allowed file path." % path)
        total += len((text or "").encode("utf-8"))
    if total > rules.MAX_FILES_BYTES:
        r.fails(L1, "files", "The package's files total %d KB; the limit is %d KB." % (total // 1024, rules.MAX_FILES_BYTES // 1024))
    if _blank(files.get("README.md")) and for_publish:
        r.warns(L1, "files.readme", "Add a README.md: it is the description users read, and the store will require it.")


def _fixtures(m, aliases, fixtures, for_publish, r):
    fixtures = fixtures or []
    if not fixtures:
        if for_publish:
            r.fails(L1, "fixtures", "Add at least one test fixture. A version cannot be published untested.")
        else:
            r.warns(L1, "fixtures", "There are no test fixtures yet. Publishing needs at least one.")
        return
    names = set()
    declared = {f["key"]: f for f in (m.get("config") or []) if isinstance(f, dict) and f.get("key")}
    for fx in fixtures:
        name = fx.get("name") if isinstance(fx, dict) else None
        if not isinstance(name, str) or not FIXTURE_NAME.match(name):
            r.fails(L1, "fixtures.name", "Fixture names are lower case letters, digits, dashes and underscores, not '%s'." % java_str(name))
            continue
        if name in names:
            r.fails(L1, "fixtures." + name, "Two fixtures are named '%s'." % name)
        names.add(name)
        inputs = fx.get("inputs") or {}
        for spec in m.get("inputs") or []:
            alias = spec.get("alias") if isinstance(spec, dict) else None
            required = spec.get("required") is not False if isinstance(spec, dict) else False
            if alias and required and _blank(inputs.get(alias)):
                r.fails(L1, "fixtures." + name, "Fixture '%s' has no rows for the required input '%s'." % (name, alias))
        for alias in inputs:
            if alias not in aliases:
                r.fails(L1, "fixtures." + name, "Fixture '%s' has rows for '%s', which is not a declared input." % (name, alias))
        config = fx.get("config") or {}
        for key in config:
            if key not in declared:
                r.fails(L1, "fixtures." + name, "Fixture '%s' sets '%s', which is not a declared setting." % (name, key))
        for key, f in declared.items():
            if f.get("required") is True and f.get("default") is None and config.get(key) is None:
                r.fails(L1, "fixtures." + name, "Fixture '%s' does not set the required setting '%s'." % (name, key))
        options = fx.get("options") or {}
        expects_error = not _blank(options.get("expectError"))
        if not expects_error and _blank(fx.get("expected")):
            r.fails(L1, "fixtures." + name, "Fixture '%s' needs an expected output, or options.expectError." % name)
        size = sum(len(v or "") for v in inputs.values()) + len(fx.get("expected") or "")
        if size > rules.MAX_FIXTURE_BYTES:
            r.fails(L1, "fixtures." + name,
                    "Fixture '%s' is over %d KB. Keep fixtures small; the store adds large-input checks itself." % (name, rules.MAX_FIXTURE_BYTES // 1024))


def _columns(columns, at, r):
    seen = set()
    for c in columns or []:
        name = c.get("name") if isinstance(c, dict) else None
        if _blank(name):
            r.fails(L1, at, "%s has a column with no name." % at)
            continue
        if name.lower() in seen:
            r.fails(L1, at, "%s lists '%s' twice." % (at, name))
        seen.add(name.lower())
        ctype = c.get("type")
        if not isinstance(ctype, str) or ctype.upper() not in rules.COLUMN_TYPES:
            r.fails(L1, at, "Column '%s' in %s has type '%s'; use one of %s." % (name, at, java_str(ctype), _sorted(rules.COLUMN_TYPES)))

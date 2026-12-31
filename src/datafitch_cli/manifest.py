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
OUTPUT_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,39}$")
OUTPUT_ID = re.compile(r"^[a-z0-9_]{1,40}$")

#: outputs.mode of a plugin that returns one dataset per output.
MODE_MULTIPLE = "multiple"
#: The setting type whose entries are a block's own outputs.
OUTPUTS_TYPE = "outputs"
LIST_TYPE = "list"
#: Most outputs one block may have, fixed ports and setting entries together. A platform constant.
MAX_OUTPUTS = 16
#: Names a link already uses for a block's single output and input; no output may take them.
RESERVED_OUTPUTS = ("source", "target")
MAX_OUTPUT_LABEL = 40
MAX_OUTPUT_DESCRIPTION = 200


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
    _named_columns(manifest, r)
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
    kind = m.get("kind")
    if kind is not None and kind not in rules.KINDS:
        r.fails(L1, "kind", "kind must be one of %s, or left out for transform." % _sorted(rules.KINDS))
    inputs = m.get("inputs")
    if kind == "load":
        # A loader starts a pipeline: nothing is connected above it, so it has nothing to declare.
        if inputs:
            r.fails(L1, "inputs", "A plugin of kind load brings rows in, so it has no inputs. Remove them, or choose another kind.")
        return aliases
    if not inputs:
        r.fails(L1, "inputs", "Declare at least one input. A block with no input has nothing to work on; a plugin that brings rows in is of kind load.")
        return aliases
    if kind == "combine" and len(inputs) < 2:
        r.warns(L1, "inputs", "A plugin of kind combine joins or unions inputs: declare two or more.")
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
        _help(spec.get("help"), at + ".help", "Input '%s'" % alias, r)
        example = spec.get("example")
        if example is not None:
            text = str(example).strip()
            if len(text) > rules.MAX_EXAMPLE:
                r.fails(L1, at + ".example", "The example of input '%s' is over %d characters: a few rows are enough." % (alias, rules.MAX_EXAMPLE))
            elif "\n" not in text:
                r.fails(L1, at + ".example", "The example of input '%s' is CSV: a header line, then a few rows." % alias)
    return aliases


def _help(text, at, name, r):
    if text is not None and len(str(text)) > rules.MAX_HELP:
        r.fails(L1, at, "The help of %s is over %d characters. Keep it to what a user needs here; the README has room for the rest." % (name, rules.MAX_HELP))


def _groups(m, fields, r):
    """The sections settings are shown in: each declared once with a short name, at most MAX_GROUPS."""
    declared = []
    groups = m.get("groups") or []
    for i, g in enumerate(groups):
        at = "groups[%d]" % i
        name = g.get("name") if isinstance(g, dict) else None
        if not isinstance(name, str) or not name.strip() or len(name) > rules.MAX_GROUP_NAME:
            r.fails(L1, at + ".name", "%s needs a name of at most %d characters: it is the section's heading." % (at, rules.MAX_GROUP_NAME))
            continue
        if name.strip().lower() in declared:
            r.fails(L1, at + ".name", "The group '%s' is declared twice." % name)
        else:
            declared.append(name.strip().lower())
        description = g.get("description")
        if description is not None and len(str(description)) > 300:
            r.fails(L1, at + ".description", "The description of group '%s' is at most 300 characters." % name)
    used = []
    for f in fields:
        if not isinstance(f, dict) or f.get("group") is None:
            continue
        g = str(f.get("group")).strip()
        if not g or len(g) > rules.MAX_GROUP_NAME:
            r.fails(L1, "config.%s.group" % f.get("key"),
                    "The group of setting '%s' is a section heading of 1 to %d characters." % (f.get("key"), rules.MAX_GROUP_NAME))
            continue
        if g.lower() not in used:
            used.append(g.lower())
        if groups and g.lower() not in declared:
            r.warns(L1, "config.%s.group" % f.get("key"),
                    "Setting '%s' is in group '%s', which groups does not declare: add it there with a description." % (f.get("key"), g))
    if len(set(declared) | set(used)) > rules.MAX_GROUPS:
        r.fails(L1, "groups", "Settings are in %d groups; a block shows at most %d sections." % (len(set(declared) | set(used)), rules.MAX_GROUPS))


def _config(m, aliases, r):
    fields = m.get("config") or []
    if len(fields) > 40:
        r.fails(L1, "config", "At most 40 settings.")
    perms = m.get("permissions") if isinstance(m.get("permissions"), dict) else None
    _fields(fields, "config", None, aliases, perms, r)
    _groups(m, fields, r)


def _fields(fields, prefix, row, aliases, perms, r):
    """The plugin's settings, or (``row`` naming the list setting) the fields of one row of a list."""
    keys = set()
    for i, f in enumerate(fields):
        at = "%s[%d]" % (prefix, i)
        key = f.get("key") if isinstance(f, dict) else None
        if not isinstance(key, str) or not CONFIG_KEY.match(key):
            r.fails(L1, at + ".key", "%s.key must be an identifier, e.g. targetCurrency." % at)
            continue
        at = prefix + "." + key
        name = "Setting '%s'" % key if row is None else "Setting '%s' in each row of '%s'" % (key, row)
        of = name[len("Setting "):]
        if key.lower() in keys:
            r.fails(L1, at, "The setting '%s' is declared twice." % key if row is None
                    else "The field '%s' is declared twice in the rows of '%s'." % (key, row))
        keys.add(key.lower())
        if _blank(f.get("label")):
            r.fails(L1, at + ".label", "%s needs a label." % name)
        ftype = f.get("type")
        if ftype not in rules.CONFIG_TYPES:
            r.fails(L1, at + ".type", "%s type must be one of %s." % (name, _sorted(rules.CONFIG_TYPES)))
            continue
        if row is not None and ftype not in rules.LIST_ROW_TYPES:
            r.fails(L1, at + ".type", "%s is a %s; a row of a list takes only %s." % (name, ftype, _sorted(rules.LIST_ROW_TYPES)))
            continue
        if row is None and f.get("fields") is not None and ftype != LIST_TYPE:
            r.fails(L1, at + ".fields", "%s has fields, which only a setting of type list has." % name)
        if row is not None and f.get("group") is not None:
            r.fails(L1, at + ".group", "%s has a group; the fields of a row are shown together, in the row." % name)
        _help(f.get("help"), at + ".help", of if row else "setting '%s'" % key, r)
        if f.get("example") is not None and len(str(f.get("example"))) > rules.MAX_EXAMPLE:
            r.fails(L1, at + ".example", "The example of setting '%s' is over %d characters." % (key, rules.MAX_EXAMPLE))
        default = f.get("default")
        if ftype == "enum":
            options = f.get("options")
            if not options:
                r.fails(L1, at + ".options", "%s is an enum and needs options." % name)
            elif default is not None and java_str(default) not in options:
                r.fails(L1, at + ".default", "The default of %s is not one of its options." % of)
        elif ftype == "columns":
            if f.get("input") not in aliases:
                r.fails(L1, at + ".input", "%s picks columns and must name a declared input in 'input'." % name)
        elif ftype == "connector":
            if perms is None or perms.get("connectors") != "config":
                r.fails(L1, at, "%s picks a connector, so permissions.connectors must be 'config'." % name)
        elif ftype == "secret":
            if perms is None or perms.get("secrets") != "config":
                r.fails(L1, at, "%s is a secret, so permissions.secrets must be 'config'." % name)
            if default is not None:
                r.fails(L1, at + ".default", "A secret cannot have a default value.")
        elif ftype == "number":
            if default is not None and not is_number(default):
                r.fails(L1, at + ".default", "The default of %s must be a number." % of)
        elif ftype == "boolean":
            if default is not None and not isinstance(default, bool):
                r.fails(L1, at + ".default", "The default of %s must be true or false." % of)
        elif ftype == OUTPUTS_TYPE:
            most = f.get("max")
            if most is not None and (not isinstance(most, int) or isinstance(most, bool) or most < 1):
                r.fails(L1, at + ".max", "Setting '%s' max must be a whole number of at least 1, or left out for as many as the limit allows." % key)
            value_label = f.get("valueLabel")
            if value_label is not None and (not isinstance(value_label, str) or not value_label.strip()):
                r.fails(L1, at + ".valueLabel", "Setting '%s' valueLabel must be text, e.g. Matches, or left out." % key)
        elif ftype == LIST_TYPE:
            _list(f, at, name, of, aliases, perms, r)
        # string, text, date, code, json: any default is text.


def _list(f, at, name, of, aliases, perms, r):
    """A list setting: the fields of a row, at most MAX_LIST_ROWS rows, a default that is a list of rows."""
    row_fields = f.get("fields") if isinstance(f.get("fields"), list) else []
    if not row_fields:
        r.fails(L1, at + ".fields", "%s is a list and needs fields: the settings of one row, e.g. a column and a factor." % name)
    elif len(row_fields) > rules.MAX_LIST_FIELDS:
        r.fails(L1, at + ".fields", "%s has %d fields; a row has at most %d." % (name, len(row_fields), rules.MAX_LIST_FIELDS))
    most = f.get("max")
    if most is not None and (not isinstance(most, int) or isinstance(most, bool) or not 1 <= most <= rules.MAX_LIST_ROWS):
        r.fails(L1, at + ".max", "%s max must be between 1 and %d rows." % (name, rules.MAX_LIST_ROWS))
    default = f.get("default")
    if default is not None and not (isinstance(default, list) and all(isinstance(x, dict) for x in default)):
        r.fails(L1, at + ".default", "The default of %s must be a list of rows, each a map of its fields." % of)
    _fields(row_fields, at + ".fields", f.get("key"), aliases, perms, r)


def _named_columns(m, r):
    """Output columns named by a setting (nameFrom): the setting is a declared text setting."""
    out = m.get("outputs") if isinstance(m.get("outputs"), dict) else None
    if not out:
        return
    by_key = {f.get("key"): f for f in (m.get("config") or []) if isinstance(f, dict)}
    seen = {}
    places = [("outputs.schema", out.get("schema"))] + [
        ("outputs.ports.%s.schema" % p.get("name"), p.get("schema")) for p in (out.get("ports") or []) if isinstance(p, dict)]
    for where, s in places:
        if not isinstance(s, dict):
            continue
        for part in ("add", "columns"):
            for c in s.get(part) or []:
                if isinstance(c, dict) and c.get("forEach"):
                    _repeated_column(c, by_key, "%s.%s.%s.forEach" % (where, part, c.get("name")), r)
                if not isinstance(c, dict) or not c.get("nameFrom"):
                    continue
                path = "%s.%s.%s.nameFrom" % (where, part, c.get("name"))
                f = by_key.get(c["nameFrom"])
                if f is None or f.get("type") not in ("string", "text"):
                    r.fails(L1, path, "Column '%s' takes its name from '%s', which is not a declared text setting." % (c.get("name"), c["nameFrom"]))
                elif seen.setdefault(c["nameFrom"], c.get("name")) != c.get("name"):
                    r.fails(L1, path, "Setting '%s' names two different columns; give each its own setting." % c["nameFrom"])


def _repeated_column(c, by_key, path, r):
    """A column repeated for each row of a list setting (forEach). As the platform's ManifestValidator."""
    from . import rowcolumns
    lf = by_key.get(c["forEach"])
    if not isinstance(lf, dict) or lf.get("type") != "list":
        r.fails(L1, path, "Column '%s' repeats for each row of '%s', which is not a declared list setting." % (c.get("name"), c["forEach"]))
        return
    if c.get("nameFrom"):
        r.fails(L1, path, "Column '%s' has both forEach and nameFrom; a repeated column takes its name from its pattern." % c.get("name"))
    if not rowcolumns.has_token(c.get("name")):
        r.fails(L1, path, "Column '%s' repeats for each row of '%s' but its name has no {field} or {#}, so every row would name the same column. "
                "Use e.g. %s_{#}."
                % (c.get("name"), c["forEach"], c.get("name")))
    keys = sorted(f.get("key") for f in lf.get("fields") or [] if isinstance(f, dict) and f.get("key"))
    for used in rowcolumns.fields(c.get("name")):
        if used not in keys:
            r.fails(L1, path, "Column '%s' uses {%s}, which is not a field of the rows of '%s' (they have %s)."
                    % (c.get("name"), used, c["forEach"], ", ".join(keys) if keys else "no fields"))


def _outputs(m, aliases, r):
    out = m.get("outputs")
    schema = out.get("schema") if isinstance(out, dict) else None
    outputs_settings = [f for f in (m.get("config") or []) if isinstance(f, dict) and f.get("type") == OUTPUTS_TYPE and isinstance(f.get("key"), str)]
    if not isinstance(schema, dict):
        r.fails(L1, "outputs", "Declare outputs.schema: what the block returns, so later blocks can bind to its columns.")
        return
    mode = out.get("mode") or "single"
    if mode == MODE_MULTIPLE:
        _multiple(m, out, outputs_settings, aliases, r)
    elif mode != "single":
        r.fails(L1, "outputs.mode", "outputs.mode must be 'single' or 'multiple'.")
    else:
        for field in ("ports", "from", "main"):
            if out.get(field) is not None:
                r.fails(L1, "outputs." + field,
                        "outputs.%s applies only to several outputs. Set outputs.mode: multiple, or remove outputs.%s." % (field, field))
        for f in outputs_settings:
            r.fails(L1, "config." + f["key"],
                    "Setting '%s' is of type outputs, which needs outputs.mode: multiple and outputs.from: %s." % (f["key"], f["key"]))
    _schema(schema, "outputs.schema", "", aliases, r)


def _schema(schema, at, who, aliases, r):
    """One output's schema. ``who`` starts messages about a port's own schema ("Output 'valid': ")."""
    passthrough = schema.get("passthrough")
    if not _blank(passthrough):
        if passthrough not in aliases:
            r.fails(L1, at + ".passthrough", "%spassthrough must name a declared input, not '%s'." % (who, passthrough))
        if schema.get("columns"):
            r.fails(L1, at + ".columns",
                    "%sUse 'add' with passthrough; 'columns' replaces the input's columns and cannot be combined with it." % who)
        _columns(schema.get("add"), at + ".add", r)
    else:
        if not schema.get("columns"):
            r.fails(L1, at + ".columns", "%sWithout passthrough, list the output columns in %s.columns." % (who, at))
        _columns(schema.get("columns"), at + ".columns", r)


def _multiple(m, out, outputs_settings, aliases, r):
    """mode: multiple. Fixed ports, the one outputs setting named by from, main, and the 16-output limit."""
    ports = out.get("ports")
    if ports is not None and not isinstance(ports, list):
        r.fails(L1, "outputs.ports", "outputs.ports must be a list of outputs, each with a name and a label.")
        ports = []
    ports = ports or []
    source = out.get("from")
    if not ports and _blank(source):
        r.fails(L1, "outputs",
                "With mode: multiple, declare the outputs: fixed ones in outputs.ports, or outputs.from naming a setting of type outputs, or both.")
    if len(ports) > MAX_OUTPUTS:
        r.fails(L1, "outputs.ports", "outputs.ports declares %d outputs; a block has at most %d. Remove some." % (len(ports), MAX_OUTPUTS))
    names, labels = [], set()
    for i, p in enumerate(ports):
        at = "outputs.ports[%d]" % i
        if not isinstance(p, dict):
            r.fails(L1, at, "%s must be an output with a name and a label." % at)
            continue
        name = p.get("name")
        if not isinstance(name, str) or not OUTPUT_NAME.match(name):
            r.fails(L1, at + ".name", "%s.name must be a lower-case identifier of at most 40 characters, e.g. valid." % at)
            name = None
        elif name in RESERVED_OUTPUTS:
            r.fails(L1, at + ".name", "%s.name cannot be '%s': links use that name. Pick another, e.g. matched." % (at, name))
        elif name in names:
            r.fails(L1, at + ".name", "The output '%s' is declared twice." % name)
        else:
            names.append(name)
        who = name or at
        label = p.get("label")
        if _blank(label) or len(str(label)) > MAX_OUTPUT_LABEL:
            r.fails(L1, at + ".label", "Output '%s' needs a label of at most %d characters: the caption on the block." % (who, MAX_OUTPUT_LABEL))
        elif str(label).strip().lower() in labels:
            r.fails(L1, at + ".label", "Two outputs are labelled '%s'. Give each a different label (case is ignored)." % str(label).strip())
        else:
            labels.add(str(label).strip().lower())
        description = p.get("description")
        if description is not None and len(str(description)) > MAX_OUTPUT_DESCRIPTION:
            r.fails(L1, at + ".description", "The description of output '%s' is over %d characters." % (who, MAX_OUTPUT_DESCRIPTION))
        port_schema = p.get("schema")
        if port_schema is not None:
            if not isinstance(port_schema, dict):
                r.fails(L1, at + ".schema", "The schema of output '%s' must be a mapping like outputs.schema, or left out to use outputs.schema." % who)
            else:
                _schema(port_schema, at + ".schema", "Output '%s': " % who, aliases, r)

    if len(outputs_settings) > 1:
        r.fails(L1, "config", "Only one setting may be of type outputs; %s are." % ", ".join("'%s'" % f["key"] for f in outputs_settings))
    if not _blank(source):
        setting = next((f for f in outputs_settings if f["key"] == source), None)
        if setting is None:
            r.fails(L1, "outputs.from", "outputs.from must be the key of a setting of type outputs, not '%s'." % java_str(source))
        else:
            room = MAX_OUTPUTS - len(ports)
            most = setting.get("max")
            most = most if isinstance(most, int) and not isinstance(most, bool) and most >= 1 else None
            if room < 1:
                r.fails(L1, "outputs.from",
                        "outputs.ports already declares %d outputs, the most a block may have, so '%s' has no room. "
                        "Remove a port or outputs.from." % (len(ports), source))
            elif most is not None and len(ports) + most > MAX_OUTPUTS:
                r.fails(L1, "config.%s.max" % source,
                        "%d fixed outputs plus up to %d from '%s' is over the limit of %d outputs. Set max to %d or less."
                        % (len(ports), most, source, MAX_OUTPUTS, room))
    for f in outputs_settings:
        if f["key"] != source:
            r.fails(L1, "config." + f["key"], "Setting '%s' is of type outputs, so outputs.from must name it." % f["key"])

    main = out.get("main")
    if main is not None and main not in names:
        if names:
            r.fails(L1, "outputs.main", "outputs.main must name a fixed output in outputs.ports (%s), not '%s'." % (", ".join(names), java_str(main)))
        else:
            r.fails(L1, "outputs.main", "outputs.main must name a fixed output in outputs.ports; this plugin declares none. Remove outputs.main.")


def is_multiple(manifest):
    out = (manifest or {}).get("outputs")
    return isinstance(out, dict) and out.get("mode") == MODE_MULTIPLE


def output_entries(manifest, settings):
    """The entries of the setting named by outputs.from, as dicts; anything else in it is ignored."""
    out = (manifest or {}).get("outputs") or {}
    source = out.get("from") if is_multiple(manifest) else None
    value = (settings or {}).get(source) if source else None
    return [e for e in value if isinstance(e, dict)] if isinstance(value, list) else []


def declared_outputs(manifest, settings):
    """
    A block's outputs in order, fixed ports first, then the entries of the ``from`` setting:
    ``[{"name", "label", "dynamic", "schema"}]``. Empty for a single-output plugin. An entry with no
    id is skipped (the block's own check reports it). Mirrors the server's PluginManifest.resolveOutputs.
    """
    if not is_multiple(manifest):
        return []
    out = manifest["outputs"]
    default_schema = out.get("schema") if isinstance(out.get("schema"), dict) else {}
    resolved = []
    for p in out.get("ports") or []:
        if not isinstance(p, dict) or not isinstance(p.get("name"), str):
            continue
        label = p.get("label") if not _blank(p.get("label")) else p["name"]
        schema = p.get("schema") if isinstance(p.get("schema"), dict) else default_schema
        resolved.append({"name": p["name"], "label": str(label), "dynamic": False, "schema": schema})
    for e in output_entries(manifest, settings):
        if _blank(e.get("id")):
            continue
        label = e.get("label") if not _blank(e.get("label")) else e["id"]
        resolved.append({"name": str(e["id"]), "label": str(label), "dynamic": True, "schema": default_schema})
    return resolved


def main_output(manifest, resolved):
    """The output a link with no output name reads: outputs.main, else the first. None when there are none."""
    if not resolved:
        return None
    main = ((manifest or {}).get("outputs") or {}).get("main")
    return next((o for o in resolved if o["name"] == main), resolved[0])


def max_dynamic_outputs(manifest):
    """How many entries the outputs setting may hold: its max, capped by what the fixed ports leave."""
    out = (manifest or {}).get("outputs") or {}
    room = MAX_OUTPUTS - len(out.get("ports") or [])
    setting = next((f for f in (manifest.get("config") or []) if isinstance(f, dict) and f.get("key") == out.get("from")
                    and f.get("type") == OUTPUTS_TYPE), None)
    most = setting.get("max") if setting else None
    return min(most, room) if isinstance(most, int) and not isinstance(most, bool) else room


def output_entry_problems(manifest, settings):
    """What is wrong with a block's outputs setting: the server's block check, for a test case's config.json."""
    out = (manifest or {}).get("outputs") or {}
    source = out.get("from") if is_multiple(manifest) else None
    if not source:
        return []
    setting = next((f for f in (manifest.get("config") or []) if isinstance(f, dict) and f.get("key") == source), {})
    value = (settings or {}).get(source)
    problems = []
    if value is not None and not isinstance(value, list):
        return ["'%s' must be a list of outputs, each {\"id\", \"label\"}." % source]
    entries = value or []
    if setting.get("required") is True and not entries:
        problems.append("'%s' is required: add at least one output." % source)
    most = max_dynamic_outputs(manifest)
    if len(entries) > most:
        problems.append("'%s' has %d outputs; this block takes at most %d." % (source, len(entries), most))
    fixed = [p.get("name") for p in out.get("ports") or [] if isinstance(p, dict)]
    labels = {str(p.get("label")).strip().lower() for p in out.get("ports") or [] if isinstance(p, dict) and not _blank(p.get("label"))}
    ids = set()
    for i, e in enumerate(entries):
        at = "'%s' entry %d" % (source, i + 1)
        if not isinstance(e, dict):
            problems.append("%s must be {\"id\", \"label\"}." % at)
            continue
        oid = e.get("id")
        if not isinstance(oid, str) or not OUTPUT_ID.match(oid):
            problems.append("%s has id '%s'; an id is 1 to 40 lower-case letters, digits and underscores." % (at, java_str(oid)))
        elif oid in fixed:
            problems.append("%s has id '%s', which is the name of a fixed output. Give it another id." % (at, oid))
        elif oid in ids:
            problems.append("%s repeats the id '%s'. Each output needs its own id." % (at, oid))
        else:
            ids.add(oid)
        label = e.get("label")
        if _blank(label) or len(str(label)) > MAX_OUTPUT_LABEL:
            problems.append("%s needs a label of at most %d characters." % (at, MAX_OUTPUT_LABEL))
        elif str(label).strip().lower() in labels:
            problems.append("%s repeats the label '%s'. Give each output a different label (case is ignored)." % (at, str(label).strip()))
        else:
            labels.add(str(label).strip().lower())
    return problems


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
        expected_outputs = fx.get("expectedOutputs") if isinstance(fx.get("expectedOutputs"), dict) else {}
        if is_multiple(m):
            _expected_outputs(m, name, declared, config, expected_outputs, expects_error, r)
            if not _blank(fx.get("expected")):
                r.warns(L1, "fixtures." + name,
                        "Fixture '%s' has an expected.csv, which a plugin with several outputs does not use. Move its rows to expected/<output>.csv." % name)
        elif not expects_error and _blank(fx.get("expected")):
            r.fails(L1, "fixtures." + name, "Fixture '%s' needs an expected output, or options.expectError." % name)
        size = sum(len(v or "") for v in inputs.values()) + len(fx.get("expected") or "")
        size += sum(len(v or "") for v in expected_outputs.values() if isinstance(v, str))
        if size > rules.MAX_FIXTURE_BYTES:
            r.fails(L1, "fixtures." + name,
                    "Fixture '%s' is over %d KB. Keep fixtures small; the store adds large-input checks itself." % (name, rules.MAX_FIXTURE_BYTES // 1024))


def find_expected(expected_outputs, output):
    """The expected CSV for one resolved output: by its name, or for a setting's entry by its label too."""
    expected_outputs = expected_outputs or {}
    if output["name"] in expected_outputs:
        return output["name"]
    if output["dynamic"]:
        if output["label"] in expected_outputs:
            return output["label"]
        wanted = output["label"].strip().lower()
        return next((k for k in expected_outputs if isinstance(k, str) and k.strip().lower() == wanted), None)
    return None


def _expected_outputs(m, name, declared, config, expected_outputs, expects_error, r):
    """mode: multiple: an expected CSV for every output the case's settings give the block, and no others."""
    settings = dict(config)
    source = (m.get("outputs") or {}).get("from")
    if source and settings.get(source) is None and source in declared and declared[source].get("default") is not None:
        settings[source] = declared[source]["default"]
    for problem in output_entry_problems(m, settings):
        r.fails(L1, "fixtures." + name, "Fixture '%s': %s" % (name, problem))
    resolved = declared_outputs(m, settings)
    used = set()
    for o in resolved:
        key = find_expected(expected_outputs, o)
        if key is not None:
            used.add(key)
        elif not expects_error:
            r.fails(L1, "fixtures." + name,
                    "Fixture '%s' needs expected/%s.csv: the rows output '%s' must return (a header line alone means none), or options.expectError."
                    % (name, o["label"] if o["dynamic"] else o["name"], o["label"]))
    for key in expected_outputs:
        if key not in used:
            known = ", ".join(o["name"] if not o["dynamic"] else "%s (%s)" % (o["label"], o["name"]) for o in resolved) or "none"
            r.fails(L1, "fixtures." + name,
                    "Fixture '%s' has expected/%s.csv, but the block has no output '%s'. Its outputs are: %s." % (name, key, key, known))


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

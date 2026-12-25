#!/usr/bin/env python3
"""
Refreshes the platform's files and rules in this repository from a checkout of the DataFitch
platform source. For maintainers with access to that source; see CONTRIBUTING.md.

    python scripts/sync_from_core.py /path/to/platform-checkout

It copies, byte for byte:

    <checkout>/src/main/resources/plugin/datafitch_sdk.py     -> src/datafitch_sdk/__init__.py
    <checkout>/src/main/resources/plugin/lint_plugin.py       -> src/datafitch_cli/lint_plugin.py
    <checkout>/src/main/resources/plugin/plugin.schema.json   -> src/datafitch_cli/plugin.schema.json

and rewrites src/datafitch_cli/rules.json from the constants in the platform's manifest validator,
static checker, fixture runner and capsule runner. Then it prints what changed. Run the tests and
scripts/check_public.py afterwards, and bump the CLI's version if any rule changed.

The path is an argument, never written into this repository.
"""
import hashlib
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES = os.path.join(HERE, "src", "datafitch_cli", "rules.json")

COPIES = {
    "src/main/resources/plugin/datafitch_sdk.py": "datafitch_sdk/__init__.py",
    "src/main/resources/plugin/lint_plugin.py": "datafitch_cli/lint_plugin.py",
    "src/main/resources/plugin/plugin.schema.json": "datafitch_cli/plugin.schema.json",
}


def find(root, name):
    """The one Java file called ``name`` under ``root``."""
    hits = []
    for dirpath, _dirnames, filenames in os.walk(os.path.join(root, "src", "main", "java")):
        if name in filenames:
            hits.append(os.path.join(dirpath, name))
    if len(hits) != 1:
        sys.exit("Expected one %s in the checkout, found %d." % (name, len(hits)))
    with open(hits[0], encoding="utf-8") as f:
        return f.read()


def string_set(java, constant):
    """The strings in ``CONSTANT = Set.of("a", "b", ...)``."""
    m = re.search(r"\b%s\s*=\s*Set\.of\((.*?)\);" % re.escape(constant), java, re.S)
    if not m:
        sys.exit("Could not find %s in the platform source; the sync script needs updating." % constant)
    return sorted(re.findall(r'"([^"]+)"', m.group(1)))


def number(java, constant):
    m = re.search(r"\b%s\s*=\s*([0-9][0-9 *]*)[;L]" % re.escape(constant), java)
    if not m:
        sys.exit("Could not find %s in the platform source; the sync script needs updating." % constant)
    value = 1
    for part in m.group(1).split("*"):
        value *= int(part.strip())
    return value


def string_constant(java, constant):
    m = re.search(r'\b%s\s*=\s*"([^"]+)"' % re.escape(constant), java)
    if not m:
        sys.exit("Could not find %s in the platform source; the sync script needs updating." % constant)
    return m.group(1)


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def main(argv):
    if len(argv) != 1 or not os.path.isdir(argv[0]):
        sys.exit(__doc__)
    core = os.path.abspath(argv[0])
    with open(RULES, encoding="utf-8") as f:
        before = json.load(f)

    for source, target in COPIES.items():
        src = os.path.join(core, *source.split("/"))
        if not os.path.isfile(src):
            sys.exit("Missing in the checkout: %s" % source)
        shutil.copyfile(src, os.path.join(HERE, "src", *target.split("/")))

    validator = find(core, "ManifestValidator.java")
    checker = find(core, "StaticChecker.java")
    fixtures = find(core, "FixtureRunner.java")
    capsule = find(core, "PythonCapsuleRunner.java")
    manifest = find(core, "PluginManifest.java")
    report = find(core, "ConformanceReport.java")

    rules = dict(before)
    rules.update({
        "apiVersion": string_constant(manifest, "API_VERSION"),
        "rulesVersion": string_constant(report, "rulesVersion"),
        "categories": string_set(validator, "CATEGORIES"),
        "runtimes": string_set(validator, "RUNTIMES"),
        "configTypes": string_set(validator, "CONFIG_TYPES"),
        "listRowTypes": string_set(validator, "LIST_ROW_TYPES"),
        "kinds": string_set(manifest, "KINDS"),
        "columnTypes": string_set(validator, "COLUMN_TYPES"),
        "allowedModules": string_set(checker, "ALLOWED_MODULES"),
        "allowedPackages": string_set(checker, "ALLOWED_PACKAGES"),
        "limits": {
            "maxFilesBytes": number(validator, "MAX_FILES_BYTES"),
            "maxFixtureBytes": number(validator, "MAX_FIXTURE_BYTES"),
            "maxListRows": number(validator, "MAX_LIST_ROWS"),
            "maxListFields": number(validator, "MAX_LIST_FIELDS"),
            "maxGroupName": number(validator, "MAX_GROUP_NAME"),
            "maxGroups": number(validator, "MAX_GROUPS"),
            "maxHelp": number(validator, "MAX_HELP"),
            "maxExample": number(validator, "MAX_EXAMPLE"),
            "maxComparedRows": number(fixtures, "MAX_COMPARED_ROWS"),
            "maxDifferences": number(fixtures, "MAX_DIFFERENCES"),
            "runTimeoutSeconds": number(capsule, "TIMEOUT_SECONDS"),
            "lintTimeoutSeconds": before["limits"]["lintTimeoutSeconds"],
        },
        "sources": {target: sha256(os.path.join(HERE, "src", *target.split("/"))) for target in COPIES.values()},
    })
    with open(RULES, "w", encoding="utf-8") as f:
        json.dump(rules, f, indent=2)
        f.write("\n")

    changed = [k for k in rules if rules.get(k) != before.get(k)]
    if changed:
        print("Changed: %s" % ", ".join(changed))
        print("Run the tests, then bump the version in pyproject.toml and src/datafitch_cli/__init__.py.")
    else:
        print("Already in step with the platform.")


if __name__ == "__main__":
    main(sys.argv[1:])

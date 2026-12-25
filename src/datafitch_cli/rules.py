"""
The plugin rules, loaded from rules.json.

rules.json is generated from the DataFitch platform's own rules by scripts/sync_from_core.py, so
the CLI checks a plugin against the same lists the server uses. When they differ (an older CLI
against a newer server, say), the server wins: every push and publish is checked there again.
"""
import json
from importlib import resources

_RULES = json.loads(resources.files("datafitch_cli").joinpath("rules.json").read_text(encoding="utf-8"))

API_VERSION = _RULES["apiVersion"]
RULES_VERSION = _RULES["rulesVersion"]
CATEGORIES = frozenset(_RULES["categories"])
RUNTIMES = frozenset(_RULES["runtimes"])
CONFIG_TYPES = frozenset(_RULES["configTypes"])
#: The setting types a row of a ``list`` setting may hold.
LIST_ROW_TYPES = frozenset(_RULES["listRowTypes"])
#: What a plugin does with data; a manifest without ``kind`` is a transform.
KINDS = frozenset(_RULES["kinds"])
COLUMN_TYPES = frozenset(_RULES["columnTypes"])
ALLOWED_MODULES = frozenset(_RULES["allowedModules"])
ALLOWED_PACKAGES = frozenset(_RULES["allowedPackages"])

_LIMITS = _RULES["limits"]
MAX_FILES_BYTES = _LIMITS["maxFilesBytes"]
MAX_FIXTURE_BYTES = _LIMITS["maxFixtureBytes"]
MAX_LIST_ROWS = _LIMITS["maxListRows"]
MAX_LIST_FIELDS = _LIMITS["maxListFields"]
MAX_GROUP_NAME = _LIMITS["maxGroupName"]
MAX_GROUPS = _LIMITS["maxGroups"]
MAX_HELP = _LIMITS["maxHelp"]
MAX_EXAMPLE = _LIMITS["maxExample"]
MAX_COMPARED_ROWS = _LIMITS["maxComparedRows"]
MAX_DIFFERENCES = _LIMITS["maxDifferences"]
RUN_TIMEOUT_SECONDS = _LIMITS["runTimeoutSeconds"]
LINT_TIMEOUT_SECONDS = _LIMITS["lintTimeoutSeconds"]

#: sha256 of the files copied verbatim from the platform; tests check the copies are untouched.
SOURCES = dict(_RULES["sources"])

#: The levels of a check run, in the order they run. A level runs only if the one before passed.
L1 = "L1_MANIFEST"
L2 = "L2_STATIC"
L3 = "L3_CONTRACT"


def entry_file(manifest):
    """The file in ``entrypoint``, ``src/main.py`` when none is given."""
    ep = (manifest or {}).get("entrypoint")
    if not ep or not str(ep).strip():
        return "src/main.py"
    ep = str(ep)
    return (ep.split(":", 1)[0] if ":" in ep else ep).strip()


def entry_function(manifest):
    """The function in ``entrypoint``, ``run`` when none is given."""
    ep = (manifest or {}).get("entrypoint")
    if not ep or ":" not in str(ep):
        return "run"
    return str(ep).split(":", 1)[1].strip()

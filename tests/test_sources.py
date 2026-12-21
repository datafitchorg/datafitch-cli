"""
The SDK, the linter and the schema are the platform's own files, copied byte for byte. Editing them
here would make "passes locally" stop meaning "passes on the server", so their hashes are pinned;
scripts/sync_from_core.py is the only way to change them.
"""
import hashlib
from importlib import resources

from datafitch_cli import rules


def test_platform_files_are_unchanged_copies():
    for path, expected in rules.SOURCES.items():
        package, name = path.split("/", 1)
        data = resources.files(package).joinpath(name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == expected, "%s differs from the synced copy; run scripts/sync_from_core.py" % path


def test_the_sdk_imports_without_the_cli():
    import datafitch_sdk

    assert {"Context", "PluginError"} <= set(datafitch_sdk.__all__)
    ctx = datafitch_sdk.Context(plugin_id="acme.demo", secrets={"token": "t"})
    assert ctx.secret("token") == "t"

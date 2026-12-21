"""Plugins split across several files: module names, import order, packages.

The name cases match the platform's PluginModulesTest, so the CLI and the server agree on what
`import x` finds.
"""
import json

from datafitch_cli import cli, runner


def _modules(*paths):
    return runner.plugin_modules("src/main.py", {p: "# " + p for p in paths})


def test_names_are_paths_from_the_entry_folder():
    m = _modules("src/main.py", "src/money.py", "src/pricing/__init__.py", "src/pricing/rules.py", "README.md")
    assert list(m) == ["money", "pricing", "pricing.rules"]
    assert m["pricing"] == ("src/pricing/__init__.py", "# src/pricing/__init__.py", True)
    assert m["pricing.rules"][2] is False


def test_a_folder_without_init_is_still_a_package():
    assert _modules("src/util/text.py")["util"] == ("src/util/", "", True)


def test_the_entry_file_and_unimportable_names_are_left_out():
    assert _modules("src/main.py", "src/__init__.py", "src/my-helper.py", "src/2fast.py") == {}


def test_a_file_outside_the_entry_folder_is_importable_by_its_file_name():
    assert list(_modules("lib/shared.py")) == ["shared"]


# ----------------------------------------------------------------------------- end to end

MAIN = '''import pandas as pd
from datafitch_sdk import Context, PluginError
{imports}


def run(inputs: dict, config: dict, ctx: Context) -> pd.DataFrame:
    df = inputs["rows"].copy()
    factor = float(config.get("factor", 1))
    if factor < 0:
        raise PluginError("factor must not be negative")
    df["amount_scaled"] = {call}
    return df
'''


def _plugin(tmp_path, files, imports, call):
    folder = tmp_path / "p"
    cli.main(["plugin", "init", str(folder), "--id", "acme.demo", "--template", "row-transform"])
    (folder / "src" / "main.py").write_text(MAIN.format(imports=imports, call=call))
    for path, source in files.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text(source)
    return str(folder)


def _failures(folder, capsys):
    capsys.readouterr()
    code = cli.main(["plugin", "test", folder, "--json"])
    report = json.loads(capsys.readouterr().out)
    return code, [c["message"] for c in report["checks"] if c["status"] == "FAIL"]


def test_helpers_can_import_each_other_in_any_order(tmp_path, capsys):
    # a_rules sorts before z_money, which it imports.
    folder = _plugin(tmp_path, {
        "src/a_rules.py": "from z_money import times\n\n\nclass Rule:\n    def __init__(self, f):\n        self.f = f\n\n"
                          "    def apply(self, s):\n        return times(s, self.f)\n",
        "src/z_money.py": "def times(series, factor):\n    return series * factor\n",
    }, "from a_rules import Rule", 'Rule(factor).apply(df["amount"])')
    assert _failures(folder, capsys) == (cli.OK, [])


def test_folders_are_packages_with_relative_imports(tmp_path, capsys):
    folder = _plugin(tmp_path, {
        "src/pricing/__init__.py": "from .rules import Rule\n",
        "src/pricing/rules.py": "from util.text import label\n\nfrom .money import times\n\n\nclass Rule:\n    def __init__(self, f):\n"
                               "        self.f = f\n        self.name = label('scale')\n\n    def apply(self, s):\n        return times(s, self.f)\n",
        "src/pricing/money.py": "def times(series, factor):\n    return series * factor\n",
        "src/util/text.py": "def label(s):\n    return s.upper()\n",
    }, "from pricing import Rule", 'Rule(factor).apply(df["amount"])')
    assert _failures(folder, capsys) == (cli.OK, [])


def test_an_error_in_a_package_module_names_its_file(tmp_path, capsys):
    folder = _plugin(tmp_path, {
        "src/pricing/__init__.py": "",
        "src/pricing/money.py": "def times(series, factor):\n    return series * missing\n",
    }, "from pricing.money import times", 'times(df["amount"], factor)')
    code, failed = _failures(folder, capsys)
    assert code == cli.CHECKS_FAILED
    assert any("NameError" in f for f in failed), failed
    capsys.readouterr()
    cli.main(["plugin", "test", folder, "--no-color", "--case", "basic"])
    assert 'File "src/pricing/money.py", line 2' in capsys.readouterr().out


def test_a_module_that_would_hide_a_library_is_refused(tmp_path, capsys):
    folder = _plugin(tmp_path, {"src/pandas.py": "x = 1\n"}, "", 'df["amount"] * factor')
    code, failed = _failures(folder, capsys)
    assert code == cli.CHECKS_FAILED
    assert "src/pandas.py has the same name as the 'pandas' module and would hide it. Rename it." in failed

"""init, validate, test and run, end to end on this machine. Needs pandas, like the CLI itself."""
import json

import pytest

from datafitch_cli import cli, templates


@pytest.mark.parametrize("template", sorted(templates.TEMPLATES))
def test_every_template_passes_its_own_tests(tmp_path, template):
    folder = str(tmp_path / template)
    assert cli.main(["plugin", "init", folder, "--id", "acme.demo", "--template", template]) == 0
    assert cli.main(["plugin", "test", folder, "--no-color"]) == 0


def test_a_wrong_result_fails_with_the_row_and_column(tmp_path, capsys):
    folder = tmp_path / "p"
    cli.main(["plugin", "init", str(folder), "--id", "acme.demo", "--template", "row-transform"])
    main = folder / "src" / "main.py"
    main.write_text(main.read_text().replace("* factor", "* factor + 1"))
    capsys.readouterr()
    assert cli.main(["plugin", "test", str(folder), "--json"]) == cli.CHECKS_FAILED
    report = json.loads(capsys.readouterr().out)
    failed = [c["message"] for c in report["checks"] if c["status"] == "FAIL"]
    assert failed == ["Fixture 'basic': Output differs from expected: row 1, column 'amount_scaled': expected '30', got '31.0' (and 1 more)"]


def test_a_forbidden_import_stops_before_any_test_runs(tmp_path, capsys):
    folder = tmp_path / "p"
    cli.main(["plugin", "init", str(folder), "--id", "acme.demo"])
    main = folder / "src" / "main.py"
    main.write_text("import os\n" + main.read_text())
    capsys.readouterr()
    assert cli.main(["plugin", "test", str(folder), "--json"]) == cli.CHECKS_FAILED
    report = json.loads(capsys.readouterr().out)
    assert "L3_CONTRACT" not in report["levels"]
    assert any("import of 'os' is not allowed" in c["message"] for c in report["checks"])


def test_run_takes_secrets_from_the_environment_not_the_command_line(tmp_path, capsys, monkeypatch):
    folder = tmp_path / "p"
    cli.main(["plugin", "init", str(folder), "--id", "acme.demo", "--template", "enrich-api"])
    main = folder / "src" / "main.py"
    # Instead of calling the API, show what ctx.secret returns.
    main.write_text(
        "import pandas as pd\n"
        "def run(inputs, config, ctx):\n"
        "    df = inputs['rows'].copy()\n"
        "    df['looked_up'] = ctx.secret('apiKey') + '/' + str(ctx.test_run) + '/' + str(ctx.variable('Region'))\n"
        "    return df\n"
    )
    (tmp_path / "rows.csv").write_text("key\na\n")
    (tmp_path / "vars.json").write_text('{"Region": "eu"}')
    monkeypatch.setenv("DATAFITCH_SECRET_APIKEY", "from-env")
    code = cli.main(["plugin", "run", str(folder), "-i", str(tmp_path / "rows.csv"), "--variables", str(tmp_path / "vars.json"), "--no-color"])
    assert code == 0
    assert "from-env/False/eu" in capsys.readouterr().out


def test_bump_changes_only_the_version_line(tmp_path):
    folder = tmp_path / "p"
    cli.main(["plugin", "init", str(folder), "--id", "acme.demo"])
    before = (folder / "plugin.yaml").read_text()
    assert cli.main(["plugin", "bump", "minor", str(folder)]) == 0
    after = (folder / "plugin.yaml").read_text()
    assert after == before.replace("version: 1.0.0", "version: 1.1.0")


def test_a_fresh_clone_gets_the_editor_schema_back(tmp_path):
    import shutil

    folder = tmp_path / "p"
    cli.main(["plugin", "init", str(folder), "--id", "acme.demo"])
    shutil.rmtree(folder / ".datafitch")  # not committed, so a clone lacks it
    assert cli.main(["plugin", "validate", str(folder)]) == 0
    assert (folder / ".datafitch" / "plugin.schema.json").is_file()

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


# --------------------------------------------------------------- several outputs

def _route_run(code, settings=None):
    """Runs the route-by-value template with ``code`` as its main.py, the way a test case runs."""
    from datafitch_cli import runner

    draft = templates.route_by_value("acme.demo", "Demo")
    draft["files"]["src/main.py"] = code
    fixture = draft["fixtures"][0]
    return runner.run(draft["manifest"], draft["files"], settings or fixture["config"], fixture["inputs"])


def _by_name(result):
    return {o["name"]: o for o in result.outputs}


def test_a_dict_return_gives_every_output_in_order():
    result = _route_run(
        "def run(inputs, config, ctx):\n"
        "    df = inputs['rows']\n"
        "    return {'unmatched': df[df.tier == 'bronze'], 'o_gold01': df[df.tier == 'gold'], 'o_silv01': df[df.tier == 'silver']}\n"
    )
    assert result.success, result.logs
    assert [o["name"] for o in result.outputs] == ["unmatched", "o_gold01", "o_silv01"]
    assert _by_name(result)["o_gold01"]["totalRows"] == 2
    # The single-output fields hold the main output: the first fixed port.
    assert result.columns == ["id", "tier"] and result.rows == [[4, "bronze"]] and result.total_rows == 1


def test_an_entry_may_be_returned_by_its_label_and_a_missing_one_is_empty():
    result = _route_run(
        "def run(inputs, config, ctx):\n"
        "    df = inputs['rows']\n"
        "    return {'Gold': df[df.tier == 'gold']}\n"
    )
    assert result.success, result.logs
    outputs = _by_name(result)
    assert outputs["o_gold01"]["totalRows"] == 2
    assert outputs["o_silv01"] == {"name": "o_silv01", "label": "Silver", "dynamic": True, "columns": ["id", "tier"], "rows": [], "totalRows": 0}
    assert outputs["unmatched"]["totalRows"] == 0


def test_a_plain_dataframe_is_the_main_output():
    result = _route_run("def run(inputs, config, ctx):\n    return inputs['rows']\n")
    assert result.success, result.logs
    assert _by_name(result)["unmatched"]["totalRows"] == 4 and _by_name(result)["o_gold01"]["totalRows"] == 0


def test_an_unknown_output_fails_with_the_list_of_outputs():
    result = _route_run("def run(inputs, config, ctx):\n    return {'Bronze': inputs['rows']}\n")
    assert not result.success
    assert ("run() returned the output 'Bronze', which this block does not have. "
            "Its outputs are: unmatched, Gold (o_gold01), Silver (o_silv01)") in result.logs[0]


def test_an_output_that_is_not_a_dataframe_fails_with_its_name():
    result = _route_run("def run(inputs, config, ctx):\n    return {'unmatched': [1, 2]}\n")
    assert not result.success
    assert "run() returned list for the output 'unmatched'; each output must be a pandas DataFrame" in result.logs[0]


def test_one_wrong_output_fails_the_case_with_its_label(tmp_path, capsys):
    folder = tmp_path / "p"
    cli.main(["plugin", "init", str(folder), "--id", "acme.demo", "--template", "route-by-value"])
    main = folder / "src" / "main.py"
    main.write_text(main.read_text().replace('outputs[route["id"]] = df[match]', 'outputs[route["id"]] = df[match].head(1)'))
    capsys.readouterr()
    assert cli.main(["plugin", "test", str(folder), "--json"]) == cli.CHECKS_FAILED
    report = json.loads(capsys.readouterr().out)
    failed = [c["message"] for c in report["checks"] if c["status"] == "FAIL"]
    assert failed == ["Fixture 'basic': Output differs from expected: Gold: expected 2 rows, got 1"]
    basic = next(f for f in report["fixtures"] if f["name"] == "basic")
    assert [(o["label"], o["passed"]) for o in basic["outputs"]] == [("Unmatched", True), ("Gold", False), ("Silver", True)]


def test_run_prints_and_writes_every_output(tmp_path, capsys):
    folder = tmp_path / "p"
    cli.main(["plugin", "init", str(folder), "--id", "acme.demo", "--template", "route-by-value"])
    case = folder / "tests" / "fixtures" / "basic"
    out_csv = tmp_path / "out" / "r.csv"
    capsys.readouterr()
    assert cli.main(["plugin", "run", str(folder), "-i", str(case / "inputs" / "rows.csv"), "--config", str(case / "config.json"),
                     "-o", str(out_csv), "--no-color"]) == 0
    printed = capsys.readouterr().out
    assert "Unmatched (unmatched), main: 1 row" in printed and "Gold (o_gold01): 2 rows" in printed
    assert out_csv.read_text().splitlines() == ["id,tier", "4,bronze"]
    assert (tmp_path / "out" / "r.o_gold01.csv").read_text().splitlines() == ["id,tier", "1,gold", "3,gold"]

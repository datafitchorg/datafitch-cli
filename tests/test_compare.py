"""The output comparison, case for case with the server's own tests of it."""
from datafitch_cli import compare


def test_numbers_compare_within_tolerance():
    assert compare.value_equals("7.5", "7.5000000001", 1e-9 * 10)
    assert compare.value_equals("30", "30.0", 1e-9)
    assert not compare.value_equals("30", "30.1", 1e-9)


def test_empty_null_and_nan_are_the_same_in_a_csv():
    assert compare.value_equals("", None, 0)
    assert compare.value_equals("", "NaN", 0)
    assert not compare.value_equals("", "0", 0)


def test_a_date_equals_the_same_date_at_midnight():
    assert compare.value_equals("2026-12-20", "2026-12-20 00:00:00", 0)
    assert not compare.value_equals("2026-12-20", "2026-12-20 10:00:00", 0)


def test_booleans_compare_by_value():
    assert compare.value_equals("TRUE", "true", 0)
    assert not compare.value_equals("true", "false", 0)


def test_reports_the_first_differences_by_row_and_column():
    fixture = {"name": "x", "expected": "id,scaled\n1,30\n2,7.5\n"}
    diffs = []
    compare.compare(fixture, ["id", "scaled"], [[1, 30.0], [2, 8.0]], 2, diffs)
    assert diffs == ["row 2, column 'scaled': expected '7.5', got '8.0'"]


def test_ignore_order_and_ignore_columns():
    fixture = {"name": "x", "expected": "id,ts\n1,a\n2,b\n", "options": {"ignoreOrder": True, "ignoreColumns": ["ts"]}}
    diffs = []
    compare.compare(fixture, ["id", "ts"], [[2, "zz"], [1, "yy"]], 2, diffs)
    assert diffs == []


def test_row_count_mismatch_is_reported():
    diffs = []
    compare.compare({"name": "x", "expected": "id\n1\n2\n"}, ["id"], [[1]], 1, diffs)
    assert diffs == ["expected 2 rows, got 1"]


def _manifest():
    return {
        "inputs": [{"alias": "orders", "requiredColumns": [{"name": "amount", "type": "DECIMAL"}]}],
        "outputs": {"schema": {"passthrough": "orders", "add": [{"name": "scaled", "type": "DECIMAL"}]}},
    }


def test_schema_check_finds_missing_declared_and_dropped_passthrough_columns():
    fixture = {"name": "basic", "inputs": {"orders": "id,amount\n1,10\n"}}
    diffs = []
    compare.schema(_manifest(), fixture, ["id", "scaled"], {"id": "int64", "scaled": "float64"}, diffs)
    assert diffs == ["input column 'amount' of 'orders' was not passed through"]
    diffs = []
    compare.schema(_manifest(), fixture, ["id", "amount", "scaled"], {"scaled": "bool"}, diffs)
    assert len(diffs) == 1 and "declared DECIMAL" in diffs[0]


def test_type_problem_only_when_pandas_says_enough():
    assert compare.type_problem("DECIMAL", "object") is None
    assert compare.type_problem("INTEGER", "float64") is None
    assert compare.type_problem("DATE", "datetime64[ns]") is None
    assert compare.type_problem("BOOLEAN", "int64") is not None


def test_values_read_as_the_server_writes_them():
    assert [compare.java_value(v) for v in (True, 3, 30.0, 1e-05, 1e20, None, "x")] == ["true", "3", "30.0", "1.0E-5", "1.0E20", None, "x"]


def test_each_output_is_compared_on_its_own_and_reported_by_label():
    from datafitch_cli import templates
    from datafitch_cli.report import Report
    from datafitch_cli.runner import RunResult

    draft = templates.route_by_value("acme.demo", "Demo")
    fixture = draft["fixtures"][0]
    outputs = [
        {"name": "unmatched", "label": "Unmatched", "dynamic": False, "columns": ["id", "tier"], "rows": [[4, "bronze"]], "totalRows": 1},
        {"name": "o_gold01", "label": "Gold", "dynamic": True, "columns": ["id", "tier"], "rows": [[1, "gold"]], "totalRows": 1},
        {"name": "o_silv01", "label": "Silver", "dynamic": True, "columns": ["id", "tier"], "rows": [[2, "silver"]], "totalRows": 1},
    ]
    result = RunResult(True, columns=["id", "tier"], rows=[[4, "bronze"]], total_rows=1, outputs=outputs)
    report = Report()
    out = compare._compare_outputs(draft["manifest"], fixture, result, {}, report, {"name": "basic"}, "basic")
    assert out["passed"] is False
    assert out["differences"] == ["Gold: expected 2 rows, got 1"]
    assert [o["passed"] for o in out["outputs"]] == [True, False, True]
    assert report.checks[-1]["message"] == "Fixture 'basic': Output differs from expected: Gold: expected 2 rows, got 1"


def test_an_outputs_own_schema_replaces_the_default():
    m = _manifest()
    port_schema = {"columns": [{"name": "reason", "type": "STRING"}]}
    diffs = []
    compare.schema(m, {"inputs": {"orders": "id,amount\n1,10\n"}}, ["reason"], {"reason": "object"}, diffs, declared_schema=port_schema)
    assert diffs == []
    compare.schema(m, {"inputs": {}}, ["reason", "extra"], None, diffs, declared_schema=port_schema)
    assert diffs == ["returned column 'extra' is not in outputs.schema.columns and would be dropped"]

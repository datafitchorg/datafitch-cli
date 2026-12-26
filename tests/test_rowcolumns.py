"""DF-157: columns repeated for each row of a list setting. The same examples as core's RowColumnNamesTest."""
from datafitch_cli import rowcolumns
from datafitch_cli.runner import with_column_names

P = "{valueColumn}_{toUnit}"


def r(pattern, row, n):
    return rowcolumns.render(pattern, row, n, "rules")


def test_renders_values_and_number():
    assert r(P, {"valueColumn": "inputcol1", "toUnit": "m"}, 1) == "inputcol1_m"
    assert r("rule_{#}_value", {}, 2) == "rule_2_value"
    assert r("{valueColumn} in {toUnit}", {"valueColumn": "dist", "toUnit": "km"}, 1) == "dist in km"


def test_a_blank_part_goes_with_its_separator():
    assert r(P, {"valueColumn": "anotehrcol"}, 2) == "anotehrcol"
    assert r(P, {"toUnit": "m"}, 2) == "m"
    assert r("{a}_{b}_{c}", {"a": "x", "c": "z"}, 1) == "x_z"
    assert r("{a}-{b}", {"a": "x"}, 1) == "x"


def test_an_empty_name_is_the_list_and_row_number():
    assert r(P, {}, 3) == "rules_3"
    assert r(P, {"valueColumn": "  "}, 1) == "rules_1"


def test_values_as_text():
    assert r("{d}", {"d": 3.0}, 1) == "3"
    assert r("{d}", {"d": 2.5}, 1) == "2.5"
    assert r("{cols}", {"cols": ["a", "b"]}, 1) == "a_b"
    assert r("{on}", {"on": True}, 1) == "true"


MANIFEST = {
    "id": "acme.units",
    "config": [{"key": "rules", "label": "Rules", "type": "list", "fields": [
        {"key": "valueColumn", "type": "columns"}, {"key": "toUnit", "type": "string", "default": "m"}, {"key": "decimals", "type": "number"}]}],
    "outputs": {"schema": {"passthrough": "rows", "add": [
        {"name": "converted_total", "type": "DECIMAL"},
        {"name": P, "type": "DECIMAL", "forEach": "rules"},
        {"name": "{valueColumn}_unit", "type": "STRING", "forEach": "rules"}]}},
}
SETTINGS = {"rules": [{"valueColumn": "inputcol1", "fromUnit": "km", "toUnit": "km", "decimals": 3}, {"valueColumn": "anotehrcol", "decimals": 3}]}


def test_a_block_adds_each_repeated_column_once_per_row():
    named = with_column_names(MANIFEST, SETTINGS)
    assert [c["name"] for c in named["outputs"]["schema"]["add"]] == [
        "converted_total", "inputcol1_km", "anotehrcol_m", "inputcol1_unit", "anotehrcol_unit"]
    assert len(MANIFEST["outputs"]["schema"]["add"]) == 3
    assert rowcolumns.by_row(named)["rules"] == [
        {P: "inputcol1_km", "{valueColumn}_unit": "inputcol1_unit"},
        {P: "anotehrcol_m", "{valueColumn}_unit": "anotehrcol_unit"}]
    assert [c["name"] for c in with_column_names(MANIFEST, {})["outputs"]["schema"]["add"]] == ["converted_total"]


def test_rows_naming_the_same_column_clash():
    assert rowcolumns.clashes(MANIFEST, SETTINGS) == []
    same = rowcolumns.clashes(MANIFEST, {"rules": [{"valueColumn": "a"}, {"valueColumn": "A"}]})
    assert any("'Rules' row 1" in p and "'Rules' row 2" in p and "'A_m'" in p for p in same)
    on_static = rowcolumns.clashes(MANIFEST, {"rules": [{"valueColumn": "converted", "toUnit": "total"}]})
    assert len(on_static) == 1 and "the column converted_total" in on_static[0]

"""plugin.yaml checks: the server's messages, for the same mistakes."""
from datafitch_cli import manifest, templates
from datafitch_cli.report import FAIL


def _fails(draft, for_publish=False):
    r = manifest.validate(draft["manifest"], draft["files"], draft["fixtures"], for_publish)
    return [c["message"] for c in r.checks if c["status"] == FAIL]


def test_every_template_is_valid():
    for key, (_, build) in templates.TEMPLATES.items():
        assert _fails(build("acme.demo", "Demo")) == [], key


def test_id_must_be_publisher_dot_name():
    draft = templates.blank("Acme_Demo", "Demo")
    assert any(m.startswith("id must be <publisher>.<name>") for m in _fails(draft))


def test_a_secret_needs_the_secrets_permission_and_no_default():
    draft = templates.blank("acme.demo", "Demo")
    draft["manifest"]["config"] = [{"key": "token", "label": "Token", "type": "secret", "default": "x"}]
    fails = _fails(draft)
    assert "Setting 'token' is a secret, so permissions.secrets must be 'config'." in fails
    assert "A secret cannot have a default value." in fails


def test_a_boolean_is_not_a_number():
    draft = templates.blank("acme.demo", "Demo")
    draft["manifest"]["config"] = [{"key": "n", "label": "N", "type": "number", "default": True}]
    assert "The default of 'n' must be a number." in _fails(draft)


def test_enum_default_compares_as_the_server_writes_it():
    draft = templates.blank("acme.demo", "Demo")
    draft["manifest"]["config"] = [{"key": "on", "label": "On", "type": "enum", "options": ["true", "false"], "default": True}]
    assert _fails(draft) == []


def test_fixtures_must_match_the_declared_inputs_and_settings():
    draft = templates.blank("acme.demo", "Demo")
    draft["fixtures"] = [{"name": "basic", "inputs": {"other": "a\n1\n"}, "config": {"nope": 1}, "expected": "a\n1\n"}]
    fails = _fails(draft)
    assert "Fixture 'basic' has no rows for the required input 'rows'." in fails
    assert "Fixture 'basic' has rows for 'other', which is not a declared input." in fails
    assert "Fixture 'basic' sets 'nope', which is not a declared setting." in fails


def test_publishing_needs_a_test_case():
    draft = templates.blank("acme.demo", "Demo")
    draft["fixtures"] = []
    assert "Add at least one test fixture. A version cannot be published untested." in _fails(draft, for_publish=True)
    assert _fails(draft) == []


def test_wildcard_hosts_are_refused():
    draft = templates.blank("acme.demo", "Demo")
    draft["manifest"]["permissions"]["network"] = ["*.example.com"]
    assert any("is not a host name" in m for m in _fails(draft))


def test_non_numeric_resources_fail_instead_of_crashing():
    draft = templates.blank("acme.demo", "Demo")
    draft["manifest"]["resources"] = {"memoryMb": "lots"}
    assert "resources.memoryMb must be between 128 and 8192." in _fails(draft)


# --------------------------------------------------------------- several outputs

def _fixed_ports():
    """A plugin with two fixed outputs and no outputs setting."""
    draft = templates.blank("acme.demo", "Demo")
    draft["manifest"]["outputs"] = {
        "mode": "multiple",
        "schema": {"passthrough": "rows", "add": []},
        "ports": [{"name": "valid", "label": "Valid rows"}, {"name": "rejected", "label": "Rejected", "description": "Rows that failed."}],
        "main": "valid",
    }
    draft["fixtures"] = [{"name": "basic", "inputs": {"rows": "id\n1\n"}, "config": {},
                          "expectedOutputs": {"valid": "id\n1\n", "rejected": "id\n"}}]
    return draft


def _routes(**setting):
    draft = templates.route_by_value("acme.demo", "Demo")
    draft["manifest"]["config"][1].update(setting)
    return draft


def test_fixed_ports_are_valid():
    assert _fails(_fixed_ports()) == []


def test_outputs_from_a_setting_are_valid():
    assert _fails(templates.route_by_value("acme.demo", "Demo")) == []
    draft = _routes()
    del draft["manifest"]["outputs"]["ports"]
    for fx in draft["fixtures"]:
        (fx.get("expectedOutputs") or {}).pop("unmatched", None)
    assert _fails(draft) == []


def test_multiple_needs_ports_or_from():
    draft = _fixed_ports()
    del draft["manifest"]["outputs"]["ports"]
    del draft["manifest"]["outputs"]["main"]
    draft["fixtures"][0]["expectedOutputs"] = {}
    assert "With mode: multiple, declare the outputs: fixed ones in outputs.ports, or outputs.from naming a setting of type outputs, or both." in _fails(draft)


def test_at_most_16_fixed_outputs():
    draft = _fixed_ports()
    draft["manifest"]["outputs"]["ports"] = [{"name": "p%d" % i, "label": "P%d" % i} for i in range(17)]
    del draft["manifest"]["outputs"]["main"]
    assert "outputs.ports declares 17 outputs; a block has at most 16. Remove some." in _fails(draft)


def test_ports_plus_the_settings_max_stay_within_16():
    draft = _routes(max=16)
    assert "1 fixed outputs plus up to 16 from 'routes' is over the limit of 16 outputs. Set max to 15 or less." in _fails(draft)
    assert _fails(_routes(max=15)) == []


def test_sixteen_ports_leave_no_room_for_from():
    draft = _routes()
    del draft["manifest"]["config"][1]["max"]
    draft["manifest"]["outputs"]["ports"] = [{"name": "p%d" % i, "label": "P%d" % i} for i in range(16)]
    assert any(m.startswith("outputs.ports already declares 16 outputs, the most a block may have, so 'routes' has no room.") for m in _fails(draft))


def test_from_must_name_a_setting_of_type_outputs():
    draft = _routes()
    draft["manifest"]["outputs"]["from"] = "column"
    fails = _fails(draft)
    assert "outputs.from must be the key of a setting of type outputs, not 'column'." in fails
    assert "Setting 'routes' is of type outputs, so outputs.from must name it." in fails


def test_an_outputs_setting_needs_mode_multiple():
    draft = templates.blank("acme.demo", "Demo")
    draft["manifest"]["config"] = [{"key": "routes", "label": "Routes", "type": "outputs"}]
    assert "Setting 'routes' is of type outputs, which needs outputs.mode: multiple and outputs.from: routes." in _fails(draft)


def test_only_one_outputs_setting():
    draft = _routes()
    draft["manifest"]["config"].append({"key": "more", "label": "More", "type": "outputs"})
    fails = _fails(draft)
    assert "Only one setting may be of type outputs; 'routes', 'more' are." in fails
    assert "Setting 'more' is of type outputs, so outputs.from must name it." in fails


def test_main_must_name_a_fixed_port():
    draft = _fixed_ports()
    draft["manifest"]["outputs"]["main"] = "other"
    assert "outputs.main must name a fixed output in outputs.ports (valid, rejected), not 'other'." in _fails(draft)


def test_max_is_at_least_one():
    assert any(m.startswith("Setting 'routes' max must be a whole number of at least 1") for m in _fails(_routes(max=0)))


def test_ports_from_and_main_need_mode_multiple():
    draft = _fixed_ports()
    draft["manifest"]["outputs"]["mode"] = "single"
    draft["manifest"]["outputs"]["from"] = "routes"
    draft["fixtures"][0]["expected"] = "id\n1\n"
    fails = _fails(draft)
    for field in ("ports", "from", "main"):
        assert "outputs.%s applies only to several outputs. Set outputs.mode: multiple, or remove outputs.%s." % (field, field) in fails


def test_port_names_and_labels():
    draft = _fixed_ports()
    draft["manifest"]["outputs"]["ports"] = [
        {"name": "source", "label": "A"},
        {"name": "Valid", "label": "B"},
        {"name": "ok", "label": "Same"},
        {"name": "ok", "label": "same"},
    ]
    del draft["manifest"]["outputs"]["main"]
    fails = _fails(draft)
    assert "outputs.ports[0].name cannot be 'source': links use that name. Pick another, e.g. matched." in fails
    assert "outputs.ports[1].name must be a lower-case identifier of at most 40 characters, e.g. valid." in fails
    assert "The output 'ok' is declared twice." in fails
    assert "Two outputs are labelled 'same'. Give each a different label (case is ignored)." in fails


def test_a_port_schema_follows_the_same_rules():
    draft = _fixed_ports()
    draft["manifest"]["outputs"]["ports"][1]["schema"] = {"passthrough": "nope"}
    assert "Output 'rejected': passthrough must name a declared input, not 'nope'." in _fails(draft)


def test_a_fixture_needs_every_expected_output():
    draft = templates.route_by_value("acme.demo", "Demo")
    del draft["fixtures"][0]["expectedOutputs"]["Silver"]
    del draft["fixtures"][0]["expectedOutputs"]["unmatched"]
    fails = _fails(draft)
    assert any(m.startswith("Fixture 'basic' needs expected/Silver.csv") for m in fails)
    assert any(m.startswith("Fixture 'basic' needs expected/unmatched.csv") for m in fails)


def test_a_fixture_cannot_expect_an_output_the_block_lacks():
    draft = templates.route_by_value("acme.demo", "Demo")
    draft["fixtures"][0]["expectedOutputs"]["Bronze"] = "id,tier\n"
    assert ("Fixture 'basic' has expected/Bronze.csv, but the block has no output 'Bronze'. "
            "Its outputs are: unmatched, Gold (o_gold01), Silver (o_silv01).") in _fails(draft)


def test_an_expected_output_may_be_keyed_by_id():
    draft = templates.route_by_value("acme.demo", "Demo")
    outputs = draft["fixtures"][0]["expectedOutputs"]
    outputs["o_gold01"] = outputs.pop("Gold")
    assert _fails(draft) == []


def test_a_fixtures_outputs_setting_follows_the_block_rules():
    draft = templates.route_by_value("acme.demo", "Demo")
    draft["fixtures"][0]["config"]["routes"].append({"id": "unmatched", "label": "gold"})
    fails = _fails(draft)
    assert "Fixture 'basic': 'routes' entry 3 has id 'unmatched', which is the name of a fixed output. Give it another id." in fails
    assert "Fixture 'basic': 'routes' entry 3 repeats the label 'gold'. Give each output a different label (case is ignored)." in fails


def test_an_output_column_can_take_its_name_from_a_text_setting():
    from datafitch_cli.runner import with_column_names

    m = {"outputs": {"schema": {"passthrough": "rows", "add": [{"name": "total", "type": "DECIMAL", "nameFrom": "outputColumn"}]}}}
    assert with_column_names(m, {"outputColumn": " grand_total "})["outputs"]["schema"]["add"][0]["name"] == "grand_total"
    assert with_column_names(m, {"outputColumn": ""})["outputs"]["schema"]["add"][0]["name"] == "total"
    assert m["outputs"]["schema"]["add"][0]["name"] == "total"


def test_each_row_of_a_list_setting_gets_its_fields_defaults():
    from datafitch_cli.runner import with_defaults

    m = {"config": [{"key": "rules", "type": "list", "fields": [{"key": "column", "type": "columns"}, {"key": "decimals", "type": "number", "default": 2}]}]}
    assert with_defaults(m, {"rules": [{"column": "a"}, {"column": "b", "decimals": 0}]}) == {
        "rules": [{"column": "a", "decimals": 2}, {"column": "b", "decimals": 0}]
    }


def test_settings_can_be_grouped_and_carry_fuller_help():
    draft = templates.route_by_value("acme.demo", "Demo")
    m = draft["manifest"]
    m["config"][0]["group"] = "Basics"
    m["config"][0]["help"] = "What it **does**."
    m["groups"] = [{"name": "Basics", "description": "The settings most blocks need."}]
    m["inputs"][0]["example"] = "id,amount\n1,10.5"
    assert _fails(draft) == []

    m["groups"].append({"name": "basics"})
    m["inputs"][0]["example"] = "one line"
    fails = _fails(draft)
    assert "The group 'basics' is declared twice." in fails
    assert "The example of input '%s' is CSV: a header line, then a few rows." % m["inputs"][0]["alias"] in fails

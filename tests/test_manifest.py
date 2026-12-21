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

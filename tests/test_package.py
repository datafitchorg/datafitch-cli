"""A plugin folder and the server's draft are the same thing, and nothing private leaves the folder."""
import os

import pytest

from datafitch_cli import package, templates


def test_a_draft_survives_the_round_trip(tmp_path):
    draft = templates.row_transform("acme.demo", "Demo")
    package.write(str(tmp_path), draft)
    back = package.read(str(tmp_path))
    assert back["manifest"] == draft["manifest"]
    assert back["files"] == draft["files"]
    assert package.fingerprint(back) == package.fingerprint(draft)
    negative = next(f for f in back["fixtures"] if f["name"] == "negative-factor")
    assert negative["options"] == {"expectError": "must not be negative"}
    assert "expected" not in negative


def test_hidden_files_keys_and_environments_are_never_sent(tmp_path):
    package.write(str(tmp_path), templates.blank("acme.demo", "Demo"))
    secrets = {
        ".env": "DATAFITCH_SECRET_TOKEN=abc",
        "prod.env": "x",
        "config/credentials.json": "{}",
        "secrets.yaml": "x: 1",
        "src/.secret.py": "x = 1",
        "certs/server.pem": "-----BEGIN-----",
        "deploy.key": "x",
        ".venv/lib/x.py": "x",
        "myenv/pyvenv.cfg": "home = /usr",
        "src/__pycache__/main.cpython-311.pyc": "x",
        ".git/config": "x",
    }
    for path, text in secrets.items():
        full = tmp_path.joinpath(*path.split("/"))
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(text)
    files = package.read(str(tmp_path))["files"]
    assert sorted(files) == ["CHANGELOG.md", "README.md", "requirements.txt", "src/main.py"]


def test_dot_env_variants_are_ignored_by_git(tmp_path):
    package.write(str(tmp_path), templates.blank("acme.demo", "Demo"))
    gitignore = (tmp_path / ".gitignore").read_text()
    assert ".env" in gitignore and "*.env" in gitignore and ".datafitch/" in gitignore


def test_a_binary_file_is_refused_with_its_name(tmp_path):
    package.write(str(tmp_path), templates.blank("acme.demo", "Demo"))
    (tmp_path / "src" / "model.bin").write_bytes(b"\x00\xff\xfe")
    with pytest.raises(package.PackageError, match="model.bin"):
        package.read(str(tmp_path))


@pytest.mark.parametrize("path", ["../escape.py", "/etc/passwd", "src/../../x.py", "a\\b.py"])
def test_the_server_cannot_write_outside_the_folder(tmp_path, path):
    draft = templates.blank("acme.demo", "Demo")
    draft["files"][path] = "x"
    with pytest.raises(package.PackageError):
        package.write(str(tmp_path / "plugin"), draft)
    assert not os.path.exists(tmp_path / "escape.py")


def test_unsafe_test_case_names_are_refused(tmp_path):
    draft = templates.blank("acme.demo", "Demo")
    draft["fixtures"][0]["name"] = "../../x"
    with pytest.raises(package.PackageError):
        package.write(str(tmp_path), draft)


def test_windows_line_endings_are_sent_as_newlines(tmp_path):
    draft = templates.row_transform("acme.demo", "Demo")
    package.write(str(tmp_path), draft)
    (tmp_path / "src" / "main.py").write_bytes(draft["files"]["src/main.py"].replace("\n", "\r\n").encode())
    rows = tmp_path / "tests" / "fixtures" / "basic" / "inputs" / "rows.csv"
    rows.write_bytes(rows.read_bytes().replace(b"\n", b"\r\n"))
    back = package.read(str(tmp_path))
    assert back["files"]["src/main.py"] == draft["files"]["src/main.py"]
    assert package.fingerprint(back) == package.fingerprint(draft)


def test_expected_outputs_live_in_an_expected_folder(tmp_path):
    draft = templates.route_by_value("acme.demo", "Demo")
    package.write(str(tmp_path), draft)
    assert (tmp_path / "tests" / "fixtures" / "basic" / "expected" / "Gold.csv").read_text() == "id,tier\n1,gold\n3,gold\n"
    assert not (tmp_path / "tests" / "fixtures" / "basic" / "expected.csv").exists()
    back = package.read(str(tmp_path))
    basic = next(f for f in back["fixtures"] if f["name"] == "basic")
    assert basic["expectedOutputs"] == draft["fixtures"][0]["expectedOutputs"]
    assert package.fingerprint(back) == package.fingerprint(draft)


def test_an_unsafe_expected_output_name_is_refused(tmp_path):
    draft = templates.route_by_value("acme.demo", "Demo")
    draft["fixtures"][0]["expectedOutputs"]["../evil"] = "x\n"
    with pytest.raises(package.PackageError, match="unsafe name"):
        package.write(str(tmp_path), draft)

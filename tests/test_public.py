"""The repository's own hygiene check: it finds what it should, and this repository is clean."""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("check_public", os.path.join(ROOT, "scripts", "check_public.py"))
check_public = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_public)


def _labels(tmp_path, text):
    path = tmp_path / "sample.txt"
    path.write_text(text)
    return [f[2] for f in check_public.scan([str(path)], check_public.RULES)]


def test_it_catches_what_must_not_be_published(tmp_path):
    # Built from parts, so this file does not itself trip the check.
    key = "dfk" + "_" + "A" * 10 + "_" + "b" * 40
    assert _labels(tmp_path, "key = " + key) == ["DataFitch API key"]
    assert _labels(tmp_path, "-----BEGIN " + "PRIVATE KEY-----") == ["private key"]
    assert _labels(tmp_path, "server 192." + "168.1.20") == ["private IPv4 address"]
    assert _labels(tmp_path, "ssh build01." + "internal") == ["internal host name"]
    assert _labels(tmp_path, "cd /Users/" + "jdoe/work") == ["home folder path"]
    assert _labels(tmp_path, "mail jane" + "@" + "acme.io") == ["e-mail address"]


def test_it_leaves_documentation_examples_alone(tmp_path):
    assert _labels(tmp_path, "DF_URL=https://acme.datafitch.com and someone@example.com, 127.0.0.1, /Users/<you>/") == []


def test_this_repository_is_clean():
    cwd = os.getcwd()
    os.chdir(ROOT)
    try:
        findings = check_public.scan(check_public.tracked_files(), check_public.RULES)
    finally:
        os.chdir(cwd)
    assert findings == []

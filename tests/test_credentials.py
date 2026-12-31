"""Where the address and key come from, and how the saved file is protected."""
import os
import stat
import sys

import pytest

from datafitch_cli import credentials


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    for name in ("DF_URL", "DF_API_KEY", "DF_PROFILE"):
        monkeypatch.delenv(name, raising=False)


def test_the_environment_wins(monkeypatch):
    credentials.save(None, "https://saved.example.com", "saved-key")
    monkeypatch.setenv("DF_URL", "https://env.example.com")
    monkeypatch.setenv("DF_API_KEY", "env-key")
    assert credentials.resolve()[:2] == ("https://env.example.com", "env-key")


def test_profiles_are_kept_apart():
    credentials.save("sit", "https://sit.example.com", "k1")
    credentials.save(None, "https://prod.example.com", "k2")
    assert credentials.resolve("sit")[:2] == ("https://sit.example.com", "k1")
    assert credentials.resolve()[:2] == ("https://prod.example.com", "k2")
    assert credentials.profiles() == {"sit": "https://sit.example.com", "default": "https://prod.example.com"}


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_the_file_is_private_and_a_shared_one_is_refused():
    path = credentials.save(None, "https://x.example.com", "k")
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    os.chmod(path, 0o644)
    with pytest.raises(credentials.CredentialsError, match="chmod 600"):
        credentials.resolve()


def test_plain_http_is_for_localhost_only():
    with pytest.raises(credentials.CredentialsError, match="https"):
        credentials.normalise_url("http://acme.example.com")
    assert credentials.normalise_url("http://localhost:8080/") == "http://localhost:8080"


def test_nothing_saved_says_how_to_log_in():
    with pytest.raises(credentials.CredentialsError, match="datafitch login"):
        credentials.resolve()


def test_login_offers_the_hosted_service_when_enter_is_pressed(monkeypatch, tmp_path):
    from datafitch_cli import cli

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    prompts, seen = [], []
    monkeypatch.setattr("builtins.input", lambda prompt: prompts.append(prompt) or "")
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt: "test-key")

    class FakeClient(object):
        def __init__(self, url, key):
            seen.append(url)

        def whoami(self):
            return {"runAs": "jane", "namespaceName": "Finance", "scopes": ["streams:write"], "canPublish": False}

    monkeypatch.setattr(cli, "Client", FakeClient)
    assert cli.main(["login"]) == 0
    assert prompts == ["DataFitch address [https://app.datafitch.io]: "]
    assert seen == ["https://app.datafitch.io"]
    assert credentials.resolve(None)[0] == "https://app.datafitch.io"

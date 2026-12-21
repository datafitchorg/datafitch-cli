"""
push, pull, status and publish against a small stand-in for the DataFitch plugin API.

The stand-in keeps one namespace's plugins in memory and applies the rules that matter to the CLI:
the API key, the clash check on updateDate, and publishing only with the publish scope.
"""
import json
import threading
import uuid
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from datafitch_cli import cli

KEY = "test-key-not-a-real-secret"
BASE = "/api/external/v1/plugins"


class FakeServer(object):
    def __init__(self):
        self.plugins = {}
        self.scopes = ["plugins:write", "plugins:publish"]
        self.clock = datetime(2026, 12, 20, 9, 0, 0, 123456)

    def tick(self):
        self.clock += timedelta(seconds=1)
        return self.clock.isoformat()

    def handle(self, method, path, query, body, key):
        if key != KEY:
            return 401, {"detail": "That API key is not valid."}
        if not path.startswith(BASE):
            return 404, {}
        rest = path[len(BASE):]
        if rest == "/whoami":
            return 200, {"runAs": "dev", "namespaceId": "ns-1", "keyPrefix": "df_", "name": "laptop", "scopes": self.scopes,
                         "canPublish": "plugins:publish" in self.scopes}
        if rest == "" and method == "GET":
            return 200, [{"pluginKey": p["pluginKey"], "name": p["name"]} for p in self.plugins.values()]
        if rest == "/by-key":
            key_ = query.get("key", [""])[0]
            found = [p for p in self.plugins.values() if p["pluginKey"] == key_]
            return (200, found[0]) if found else (404, {"message": "No plugin"})
        if rest == "" and method == "POST":
            pid = str(uuid.uuid4())
            self.plugins[pid] = self._apply({"id": pid, "pluginKey": body["manifest"]["id"]}, body, "CLI")
            return 201, self.plugins[pid]
        parts = rest.strip("/").split("/")
        plugin = self.plugins.get(parts[0])
        if plugin is None:
            return 404, {"message": "No plugin"}
        if len(parts) == 1 and method == "GET":
            return 200, plugin
        if len(parts) == 1 and method == "PUT":
            base = body.get("baseUpdateDate")
            if query.get("force", ["false"])[0] != "true" and base and base != plugin["updateDate"]:
                return 409, {"message": "Saved since", "updateDate": plugin["updateDate"], "updateBy": "sam", "editedFrom": plugin["editedFrom"]}
            return 200, self._apply(plugin, body, "CLI")
        if parts[1:] == ["test"]:
            return 200, {"checks": [{"level": "L1_MANIFEST", "status": "PASS", "id": "manifest.valid", "message": "ok"}], "fixtures": []}
        if parts[1:] == ["versions"] and method == "POST":
            if "plugins:publish" not in self.scopes:
                return 403, {"detail": "Publishing needs the 'plugins:publish' scope."}
            plugin["latestVersion"] = plugin["manifest"]["version"]
            plugin.setdefault("published", []).append(body.get("changelog"))
            return 201, {"pluginKey": plugin["pluginKey"], "version": plugin["latestVersion"]}
        return 404, {}

    def _apply(self, plugin, body, source):
        plugin.update({"manifest": body["manifest"], "files": body["files"], "fixtures": body["fixtures"],
                       "name": body["manifest"].get("name"), "updateDate": self.tick(), "updateBy": "dev", "editedFrom": source})
        return plugin

    def browser_edit(self, pid):
        """Someone saves the draft in the browser."""
        self.plugins[pid]["files"]["README.md"] = "changed in the browser\n"
        self.plugins[pid]["updateDate"] = self.tick()
        self.plugins[pid]["editedFrom"] = "WIZARD"


@pytest.fixture()
def server(monkeypatch, tmp_path):
    fake = FakeServer()

    class Handler(BaseHTTPRequestHandler):
        def _go(self):
            url = urlparse(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"null") if length else None
            status, payload = fake.handle(self.command, url.path, parse_qs(url.query), body, self.headers.get("X-API-Key"))
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_PUT = _go

        def log_message(self, *args):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("DF_URL", "http://127.0.0.1:%d" % httpd.server_address[1])
    monkeypatch.setenv("DF_API_KEY", KEY)
    yield fake
    httpd.shutdown()


def _new_plugin(tmp_path):
    folder = str(tmp_path / "plugin")
    assert cli.main(["plugin", "init", folder, "--id", "acme.demo", "--template", "row-transform"]) == 0
    return folder


def test_push_creates_then_updates(server, tmp_path):
    folder = _new_plugin(tmp_path)
    assert cli.main(["plugin", "push", folder]) == 0
    (pid, plugin), = server.plugins.items()
    assert plugin["pluginKey"] == "acme.demo"
    with open(folder + "/README.md", "a") as f:
        f.write("More.\n")
    assert cli.main(["plugin", "push", folder]) == 0
    assert server.plugins[pid]["files"]["README.md"].endswith("More.\n")


def test_a_browser_save_in_between_is_a_conflict_not_an_overwrite(server, tmp_path, capsys):
    folder = _new_plugin(tmp_path)
    cli.main(["plugin", "push", folder])
    pid = next(iter(server.plugins))
    server.browser_edit(pid)
    with open(folder + "/README.md", "a") as f:
        f.write("Mine.\n")
    assert cli.main(["plugin", "push", folder]) == cli.CONFLICT
    assert "in the browser by sam" in capsys.readouterr().err
    assert server.plugins[pid]["files"]["README.md"] == "changed in the browser\n"
    assert cli.main(["plugin", "push", folder, "--force"]) == 0
    assert server.plugins[pid]["files"]["README.md"].endswith("Mine.\n")


def test_pull_refuses_to_overwrite_unpushed_work(server, tmp_path, capsys):
    folder = _new_plugin(tmp_path)
    cli.main(["plugin", "push", folder])
    with open(folder + "/README.md", "a") as f:
        f.write("Unpushed.\n")
    assert cli.main(["plugin", "pull", "acme.demo", folder]) == cli.USAGE
    assert "not on the server" in capsys.readouterr().err
    assert cli.main(["plugin", "pull", "acme.demo", folder, "--force"]) == 0
    with open(folder + "/README.md") as f:
        assert "Unpushed." not in f.read()


def test_pull_into_a_new_folder_then_test_locally(server, tmp_path):
    folder = _new_plugin(tmp_path)
    cli.main(["plugin", "push", folder])
    other = str(tmp_path / "elsewhere")
    assert cli.main(["plugin", "pull", "acme.demo", other]) == 0
    assert cli.main(["plugin", "test", other]) == 0


def test_an_existing_plugin_is_not_replaced_by_an_unrelated_folder(server, tmp_path, capsys):
    folder = _new_plugin(tmp_path)
    cli.main(["plugin", "push", folder])
    twin = str(tmp_path / "twin")
    cli.main(["plugin", "init", twin, "--id", "acme.demo"])
    assert cli.main(["plugin", "push", twin]) == cli.USAGE
    assert "already exists" in capsys.readouterr().err


def test_publish_needs_the_pushed_state_and_the_scope(server, tmp_path, capsys):
    folder = _new_plugin(tmp_path)
    assert cli.main(["plugin", "publish", folder, "-m", "First"]) == cli.USAGE  # never pushed
    cli.main(["plugin", "push", folder])
    with open(folder + "/README.md", "a") as f:
        f.write("Untested change.\n")
    assert cli.main(["plugin", "publish", folder, "-m", "First"]) == cli.USAGE  # local changes not pushed
    cli.main(["plugin", "push", folder])
    server.scopes = ["plugins:write"]
    assert cli.main(["plugin", "publish", folder, "-m", "First"]) == cli.SERVER
    server.scopes = ["plugins:write", "plugins:publish"]
    assert cli.main(["plugin", "publish", folder]) == 0  # notes from CHANGELOG.md's "## 1.0.0"
    assert next(iter(server.plugins.values()))["published"] == ["- First version."]


def test_a_wrong_key_is_reported_as_such(server, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("DF_API_KEY", "wrong")
    assert cli.main(["whoami"]) == cli.SERVER
    assert "did not accept the API key" in capsys.readouterr().err

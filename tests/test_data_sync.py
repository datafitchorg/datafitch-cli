"""
data push, data sync and the local agent against a small stand-in for the DataFitch upload and agent API.

The stand-in keeps uploads in memory and applies the rules the CLI relies on: chunks must start at
the offset the server holds (409 with ``received`` otherwise), complete needs every byte and the
right SHA-256, and an agent's heartbeat hands out queued commands.
"""
import hashlib
import json
import os
import stat
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from datafitch_cli import agent, cli, sync
from datafitch_cli.client import ApiError
from datafitch_cli.transfer import PendingUploads, TransferClient

KEY = "test-key-not-a-real-secret"
AGENT_KEY = "agent-key-not-a-real-secret"


class FakeServer(object):
    def __init__(self):
        self.uploads = {}
        self.instances = {}
        self.chunk_size = 4
        self.put_calls = 0
        self.drop_next_put = False  # the server takes a chunk but the answer is "lost" (5xx)
        self.lose_bytes_once = None  # on the first PUT, pretend to hold only this many bytes
        self.agents = {}
        self.commands = []
        self.acks = []
        self.heartbeats = []
        self.agent_status = "ACTIVE"
        self.revoked = False
        self.puts_before_outage = None  # after this many PUTs the server stops answering them (503)
        self.completing_polls = 0  # complete answers COMPLETING; status says so this many times more

    def handle(self, method, path, query, body, raw, key):
        if path.startswith("/api/external/v1/agents/") and not path.endswith("/register"):
            if key != AGENT_KEY or self.revoked:
                return 401, {"message": "That API key is not valid."}
        elif key not in (KEY, AGENT_KEY):
            return 401, {"message": "That API key is not valid."}
        if path == "/api/external/v1/uploads" and method == "POST":
            uid = str(uuid.uuid4())
            self.uploads[uid] = {"body": body, "data": bytearray(), "status": "OPEN", "key": key}
            return 201, {"uploadId": uid, "chunkSize": self.chunk_size, "maxChunkSize": 64, "received": 0,
                         "size": body["size"], "status": "OPEN"}
        if path.startswith("/api/external/v1/uploads/"):
            parts = path[len("/api/external/v1/uploads/"):].split("/")
            up = self.uploads.get(parts[0])
            if up is None:
                return 404, {"message": "No upload"}
            if len(parts) == 1 and method == "PUT":
                if self.puts_before_outage is not None:
                    if self.puts_before_outage <= 0:
                        return 503, {"message": "down"}
                    self.puts_before_outage -= 1
                self.put_calls += 1
                if self.lose_bytes_once is not None:
                    del up["data"][self.lose_bytes_once:]
                    self.lose_bytes_once = None
                offset = int(query["offset"][0])
                if offset != len(up["data"]):
                    return 409, {"message": "offset", "received": len(up["data"])}
                up["data"].extend(raw)
                if self.drop_next_put:
                    self.drop_next_put = False
                    return 503, {"message": "busy"}
                return 200, {"uploadId": parts[0], "received": len(up["data"]), "size": up["body"]["size"], "status": "OPEN"}
            if len(parts) == 1 and method == "GET":
                if up["status"] == "COMPLETING":
                    if self.completing_polls > 0:
                        self.completing_polls -= 1
                    else:
                        self._finish(up)
                return 200, {"uploadId": parts[0], "size": up["body"]["size"], "received": len(up["data"]), "status": up["status"]}
            if parts[1:] == ["complete"]:
                if len(up["data"]) != up["body"]["size"]:
                    return 409, {"message": "incomplete", "received": len(up["data"])}
                if up["body"].get("sha256") and hashlib.sha256(bytes(up["data"])).hexdigest() != up["body"]["sha256"]:
                    return 422, {"message": "sha256 mismatch"}
                if up["status"] == "OPEN" and self.completing_polls:
                    # Another node is loading it (or this answer stands for a timed-out one).
                    up["status"] = "COMPLETING"
                if up["status"] == "COMPLETING":
                    return 202, {"uploadId": parts[0], "status": "COMPLETING", "size": up["body"]["size"],
                                 "received": len(up["data"])}
                if up["status"] != "COMPLETE":
                    self._finish(up)
                return 200, {"uploadId": parts[0], "status": "COMPLETE", "instanceId": up["instanceId"],
                             "instance": self.instances[up["instanceId"]]}
        if path.startswith("/api/external/v1/streams/instances/"):
            inst = self.instances.get(path.rsplit("/", 1)[1])
            return (200, inst) if inst else (404, {})
        if path == "/api/external/v1/agents/register":
            aid = "agent-%d" % (len(self.agents) + 1)
            self.agents[aid] = body
            return 201, {"agentId": aid, "agentKey": AGENT_KEY, "namespaceId": "ns-1", "name": body["name"]}
        if path.endswith("/heartbeat"):
            self.heartbeats.append(body)
            commands, self.commands = self.commands, []
            return 200, {"status": self.agent_status, "pollSeconds": 30, "commands": commands}
        if "/commands/" in path and path.endswith("/ack"):
            self.acks.append((path.split("/")[-2], body.get("error")))
            return 204, None
        return 404, {}

    def _finish(self, up):
        up["status"] = "COMPLETE"
        up["instanceId"] = "inst-%d" % (len(self.instances) + 1)
        self.instances[up["instanceId"]] = {"id": up["instanceId"], "status": "ACTIVE"}

    def completed(self):
        return [u for u in self.uploads.values() if u["status"] == "COMPLETE"]


@pytest.fixture()
def server(monkeypatch, tmp_path):
    fake = FakeServer()

    class Handler(BaseHTTPRequestHandler):
        def _go(self):
            url = urlparse(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            data = self.rfile.read(length) if length else b""
            body, raw = None, None
            if self.headers.get("Content-Type") == "application/octet-stream":
                raw = data
            elif data:
                body = json.loads(data)
            status, payload = fake.handle(self.command, url.path, parse_qs(url.query), body, raw, self.headers.get("X-API-Key"))
            out = json.dumps(payload).encode() if payload is not None else b""
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        do_GET = do_POST = do_PUT = do_DELETE = _go

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    fake.url = "http://127.0.0.1:%d" % httpd.server_address[1]
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("DF_AGENT_HOME", str(tmp_path / "agent-home"))
    monkeypatch.setenv("DF_URL", fake.url)
    monkeypatch.setenv("DF_API_KEY", KEY)
    yield fake
    httpd.shutdown()


def _client(server):
    return TransferClient(server.url, KEY, backoff=0, sleep=lambda s: None)


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # newline="": the bytes as written, not \r\n on Windows; tests compare what the server got.
    with open(path, "w", newline="") as f:
        f.write(text)


# --------------------------------------------------------------------- uploads

def test_upload_is_sent_in_server_sized_chunks(server, tmp_path):
    f = tmp_path / "a.csv"
    f.write_text("id,name\n1,x\n2,y\n")
    answer = _client(server).upload_file(str(f), stream="Sales")
    assert answer["instanceId"] == "inst-1"
    up, = server.completed()
    assert bytes(up["data"]) == f.read_bytes()
    assert server.put_calls == -(-len(f.read_bytes()) // server.chunk_size)
    assert up["body"]["stream"] == "Sales" and up["body"]["sha256"] == hashlib.sha256(f.read_bytes()).hexdigest()


def test_a_lost_answer_is_retried_and_the_409_resumes_from_the_server_count(server, tmp_path):
    f = tmp_path / "a.csv"
    f.write_text("0123456789abcdef")
    server.drop_next_put = True  # chunk lands, the answer is a 503: the retry gets 409 received=4
    _client(server).upload_file(str(f), stream="Sales")
    up, = server.completed()
    assert bytes(up["data"]) == b"0123456789abcdef"


def test_server_losing_bytes_is_caught_up_from_its_received(server, tmp_path):
    f = tmp_path / "a.csv"
    f.write_text("0123456789abcdef")
    client = _client(server)
    started = client.start("a.csv", 16, stream="Sales")
    client.put_chunk(started["uploadId"], 0, b"01234567")
    server.lose_bytes_once = 4  # a restart lost the second chunk
    client.upload_file(str(f), stream="Sales", resume_upload_id=started["uploadId"])
    assert bytes(server.uploads[started["uploadId"]]["data"]) == b"0123456789abcdef"
    assert server.uploads[started["uploadId"]]["status"] == "COMPLETE"


def test_resume_continues_an_open_upload(server, tmp_path):
    f = tmp_path / "a.csv"
    f.write_text("0123456789")
    client = _client(server)
    started = client.start("a.csv", 10, stream="Sales")
    client.put_chunk(started["uploadId"], 0, b"0123")
    before = server.put_calls
    client.upload_file(str(f), stream="Sales", resume_upload_id=started["uploadId"])
    assert len(server.uploads) == 1
    assert server.put_calls - before == 1  # only the rest, 456789 (status names no chunk size: the default)
    assert server.uploads[started["uploadId"]]["status"] == "COMPLETE"


def test_4xx_is_not_retried(server, tmp_path, monkeypatch):
    monkeypatch.setenv("DF_API_KEY", "wrong")
    f = tmp_path / "a.csv"
    f.write_text("x,y\n")
    with pytest.raises(ApiError) as e:
        TransferClient(server.url, "wrong", backoff=0, sleep=lambda s: None).upload_file(str(f), stream="S")
    assert e.value.status == 401


# --------------------------------------------------------------------- data push / sync

def test_data_push_folder(server, tmp_path):
    folder = tmp_path / "out"
    _write(str(folder / "a.csv"), "a\n1\n")
    _write(str(folder / "sub" / "b.csv"), "b\n2\n")
    _write(str(folder / "notes.txt"), "skip me")
    _write(str(folder / "~$a.csv"), "lock")
    assert cli.main(["data", "push", str(folder), "--stream", "Sales", "--pattern", "*.csv", "-r", "--wait", "5"]) == 0
    names = sorted(u["body"]["fileName"] for u in server.completed())
    assert names == ["a.csv", "b.csv"]


def test_data_push_stopped_part_way_continues_on_the_next_run(server, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "TransferClient", lambda url, key: TransferClient(url, key, backoff=0, sleep=lambda s: None))
    f = tmp_path / "big.csv"
    f.write_text("0123456789abcdefghij")  # 20 bytes: five 4-byte chunks
    server.puts_before_outage = 2
    assert cli.main(["data", "push", str(f), "--stream", "Sales"]) != 0
    assert server.completed() == []
    (pending,) = [v for v in json.load(open(PendingUploads().path)).values()]
    assert len(server.uploads[pending["uploadId"]]["data"]) == 8

    server.puts_before_outage = None
    server.put_calls = 0
    assert cli.main(["data", "push", str(f), "--stream", "Sales"]) == 0
    assert len(server.uploads) == 1  # the same upload, not a new one
    assert server.put_calls == 1  # one chunk: the 12 bytes it was missing (status gives no chunk size here)
    assert bytes(server.completed()[0]["data"]) == b"0123456789abcdefghij"
    assert json.load(open(PendingUploads().path)) == {}


def test_data_push_sends_a_changed_file_anew(server, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "TransferClient", lambda url, key: TransferClient(url, key, backoff=0, sleep=lambda s: None))
    f = tmp_path / "a.csv"
    f.write_text("0123456789")
    server.puts_before_outage = 1
    assert cli.main(["data", "push", str(f), "--stream", "Sales"]) != 0
    server.puts_before_outage = None
    f.write_text("abcdefghijKL")
    assert cli.main(["data", "push", str(f), "--stream", "Sales"]) == 0
    assert len(server.uploads) == 2
    assert bytes(server.completed()[0]["data"]) == b"abcdefghijKL"


def test_complete_waits_while_the_server_is_still_loading(server, tmp_path):
    f = tmp_path / "a.csv"
    f.write_text("abcdefgh")
    server.completing_polls = 2
    answer = _client(server).upload_file(str(f), stream="Sales")
    assert answer["status"] == "COMPLETE"
    assert answer["instanceId"] == "inst-1"
    assert len(server.instances) == 1


def test_resume_of_an_upload_the_server_is_completing_does_not_resend(server, tmp_path):
    client = _client(server)
    f = tmp_path / "a.csv"
    f.write_text("abcdefgh")
    server.completing_polls = 1
    started = client.start("a.csv", 8, stream="Sales")
    client.put_chunk(started["uploadId"], 0, b"abcd")
    client.put_chunk(started["uploadId"], 4, b"efgh")
    server.uploads[started["uploadId"]]["status"] = "COMPLETING"
    server.put_calls = 0
    answer = client.upload_file(str(f), stream="Sales", resume_upload_id=started["uploadId"])
    assert answer["instanceId"] == "inst-1"
    assert server.put_calls == 0
    assert len(server.uploads) == 1


def test_data_sync_skips_what_was_sent_and_resends_changes(server, tmp_path):
    folder = tmp_path / "out"
    _write(str(folder / "a.csv"), "a\n1\n")
    args = ["data", "sync", str(folder), "--stream", "Sales", "--settle", "0"]
    assert cli.main(args) == 0
    assert len(server.completed()) == 1
    manifest = json.loads((folder / sync.MANIFEST_NAME).read_text())
    assert manifest["files"]["a.csv"]["status"] == "COMPLETE" and manifest["files"]["a.csv"]["instanceId"] == "inst-1"

    assert cli.main(args) == 0
    assert len(server.completed()) == 1  # unchanged: not sent again

    os.utime(folder / "a.csv", (1, 1))  # touched only: same content, not sent
    assert cli.main(args) == 0
    assert len(server.completed()) == 1

    _write(str(folder / "a.csv"), "a\n1\n2\n")
    assert cli.main(args) == 0
    assert len(server.completed()) == 2


def test_manifest_for_another_stream_is_refused_without_reset(server, tmp_path):
    folder = tmp_path / "out"
    _write(str(folder / "a.csv"), "a\n1\n")
    assert cli.main(["data", "sync", str(folder), "--stream", "Sales", "--settle", "0"]) == 0
    assert cli.main(["data", "sync", str(folder), "--stream", "Other", "--settle", "0"]) == cli.USAGE
    assert cli.main(["data", "sync", str(folder), "--stream", "Other", "--settle", "0", "--reset"]) == 0
    assert len(server.completed()) == 2


def test_a_file_still_changing_is_not_sent(server, tmp_path):
    folder = tmp_path / "out"
    _write(str(folder / "a.csv"), "a\n")
    engine = sync.SyncEngine(str(folder), "Sales", _client(server))
    first = engine.step()
    assert first["pending"] == ["a.csv"] and not server.uploads
    _write(str(folder / "a.csv"), "a\n1\n2\n")  # grew between checks
    second = engine.step()
    assert second["pending"] == ["a.csv"] and not server.uploads
    third = engine.step()  # held still since the last check
    assert third["sent"] == ["a.csv"]
    assert bytes(server.completed()[0]["data"]) == b"a\n1\n2\n"


def test_temp_and_hidden_files_are_ignored(tmp_path):
    for name in (".DS_Store", ".~lock.a.csv#", "~$book.xlsx", "x.part", "y.tmp", "z.crdownload", ".hidden.csv"):
        assert sync.ignored(name), name
    assert not sync.ignored("sales.csv")


def test_partial_upload_in_manifest_is_resumed(server, tmp_path):
    folder = tmp_path / "out"
    _write(str(folder / "a.csv"), "0123456789")
    client = _client(server)
    engine = sync.SyncEngine(str(folder), "Sales", client)
    st = os.stat(folder / "a.csv")
    sig = (st.st_size, int(st.st_mtime * 1000))
    started = client.start("a.csv", 10, stream="Sales")
    client.put_chunk(started["uploadId"], 0, b"0123")
    digest = hashlib.sha256(b"0123456789").hexdigest()
    engine.manifest.files["a.csv"] = {"size": sig[0], "mtime": sig[1], "sha256": digest, "uploadId": started["uploadId"], "status": "OPEN"}
    engine.manifest.save()
    engine = sync.SyncEngine(str(folder), "Sales", client)
    result = engine.run_once(settle=0, sleep=lambda s: None)
    assert result["sent"] == ["a.csv"]
    assert len(server.uploads) == 1 and server.uploads[started["uploadId"]]["status"] == "COMPLETE"


# --------------------------------------------------------------------- agent

def _register(server, tmp_path):
    folder = tmp_path / "Sales"
    folder.mkdir()
    assert cli.main(["agent", "register", "--name", "laptop", "--folder", "sales=%s:Sales Feed:*.csv" % folder]) == 0
    return folder


def test_register_saves_own_key_privately_and_sends_no_paths(server, tmp_path):
    folder = _register(server, tmp_path)
    sent, = server.agents.values()
    assert sent["folders"] == [{"name": "sales", "stream": "Sales Feed", "pattern": "*.csv", "recursive": True}]
    assert str(folder) not in json.dumps(sent)
    config = agent.load_config()
    assert config["agentKey"] == AGENT_KEY and config["agentId"] == "agent-1"
    if sys.platform != "win32":  # POSIX file modes; on Windows the profile folder's ACL protects it
        assert stat.S_IMODE(os.stat(agent.config_path()).st_mode) == 0o600
    assert cli.main(["agent", "register", "--name", "laptop", "--folder", "sales=%s:Sales Feed" % folder]) == cli.USAGE


def test_parse_folder_specs(tmp_path):
    f = agent.parse_folder("s=%s:Sales Feed" % tmp_path)
    assert f["path"] == str(tmp_path) and f["stream"] == "Sales Feed" and f["pattern"] is None
    with pytest.raises(agent.AgentError):
        agent.parse_folder("bad name=%s:S" % tmp_path)
    with pytest.raises(agent.AgentError):
        agent.parse_folder("s=%s" % tmp_path)


def _agent(server, tmp_path):
    clock = [1000.0]
    a = agent.Agent(agent.load_config(), clock=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s), settle=0)
    a.client.sleep = lambda s: None
    return a, clock


def test_agent_syncs_heartbeats_and_acks_sync_now(server, tmp_path):
    folder = _register(server, tmp_path)
    _write(str(folder / "a.csv"), "a\n1\n")
    a, clock = _agent(server, tmp_path)
    assert a.cycle() is True
    up, = server.completed()
    assert up["body"]["source"]["agentId"] == "agent-1" and up["body"]["source"]["folder"] == "sales"
    assert up["body"]["source"]["relativePath"] == "a.csv"
    hb = server.heartbeats[-1]
    assert hb["folders"][0]["name"] == "sales" and hb["folders"][0]["files"] == 1
    assert str(folder) not in json.dumps(hb)
    # manifests live with the agent, never in the watched folder
    assert not (folder / sync.MANIFEST_NAME).exists()

    _write(str(folder / "b.csv"), "b\n2\n")
    server.commands = [{"id": "c1", "type": "SYNC_NOW"}]
    assert a.cycle() is True
    assert ("c1", None) in server.acks
    assert len(server.completed()) == 2


def test_agent_stops_when_disabled_or_revoked(server, tmp_path):
    _register(server, tmp_path)
    a, _ = _agent(server, tmp_path)
    server.agent_status = "DISABLED"
    assert a.run(max_cycles=5) == "The agent was disabled in DataFitch."
    server.agent_status = "ACTIVE"
    server.revoked = True
    a, _ = _agent(server, tmp_path)
    reason = a.run(max_cycles=5)
    assert "refused" in reason


def test_agent_stop_command(server, tmp_path):
    _register(server, tmp_path)
    a, _ = _agent(server, tmp_path)
    server.commands = [{"id": "c9", "type": "STOP"}]
    assert a.run(max_cycles=5) == "DataFitch asked the agent to stop."
    assert ("c9", None) in server.acks


def test_folders_add_remove_and_service_file(server, tmp_path, capsys):
    _register(server, tmp_path)
    other = tmp_path / "Other"
    other.mkdir()
    assert cli.main(["agent", "folders", "add", "other=%s:Other Feed" % other]) == 0
    assert [f["name"] for f in agent.load_config()["folders"]] == ["sales", "other"]
    assert cli.main(["agent", "folders", "remove", "other"]) == 0
    assert [f["name"] for f in agent.load_config()["folders"]] == ["sales"]
    assert cli.main(["agent", "install-service", "--print"]) == 0
    printed = capsys.readouterr().out
    assert "datafitch_cli" in printed and "agent" in printed
    assert cli.main(["agent", "status"]) == 0

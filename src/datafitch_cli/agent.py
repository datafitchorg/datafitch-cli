"""
The local agent: folders on this machine as DataFitch sources, with no inbound connection.

The agent only ever connects out. It holds a long-poll heartbeat to DataFitch, so the server can ask
it to sync now, and it sends new and changed files from the folders listed in its own config, each
to the stream named there. The server never names a path: it only sees the folder names.

Its config, ``~/.datafitch/agent.json`` (``DF_AGENT_HOME`` moves the folder), is readable by you
alone and holds the agent's OWN API key, which the server issued at registration and revokes when
the agent is disabled or deleted in DataFitch:

    {"server": "https://acme.datafitch.com", "agentId": "…", "agentKey": "dfk_…", "name": "finance-laptop",
     "namespaceId": "…", "intervalSeconds": 60,
     "folders": [{"name": "sales", "path": "~/Sales", "stream": "Sales Feed", "pattern": "*.csv",
                  "recursive": true}]}

Each folder's manifest is kept next to the config (``manifests/<name>.json``), so the agent needs
only read access to the folders it watches.
"""
import json
import os
import platform
import re
import socket
import stat
import sys
import time

from . import __version__, credentials
from .client import ApiError
from .sync import SyncEngine, SyncError
from .transfer import MAX_WAIT, TransferClient

DEFAULT_INTERVAL = 60
SETTLE_SECONDS = 3.0
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class AgentError(Exception):
    """The agent cannot do what was asked: not registered, a bad folder spec, a readable config."""


# --------------------------------------------------------------------- config

def home():
    return os.environ.get("DF_AGENT_HOME") or os.path.join(os.path.expanduser("~"), ".datafitch")


def config_path():
    return os.path.join(home(), "agent.json")


def manifest_path(folder_name):
    return os.path.join(home(), "manifests", "%s.json" % folder_name)


def load_config(required=True):
    path = config_path()
    if not os.path.isfile(path):
        if required:
            raise AgentError("This machine has no agent yet. Run `datafitch agent register --name <name> --folder NAME=PATH:STREAM`.")
        return None
    if sys.platform != "win32":
        mode = stat.S_IMODE(os.stat(path).st_mode)
        if mode & (stat.S_IRWXG | stat.S_IRWXO):
            raise AgentError("%s can be read by other users (mode %o). Run: chmod 600 %s" % (path, mode, path))
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except ValueError:
        raise AgentError("%s is not valid JSON." % path) from None
    data.setdefault("folders", [])
    return data


def save_config(data):
    path = config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if sys.platform != "win32":
        os.chmod(os.path.dirname(path), 0o700)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)
    if sys.platform != "win32":
        os.chmod(path, 0o600)
    return path


def parse_folder(spec, recursive=True):
    """
    ``NAME=PATH:STREAM[:PATTERN]`` -> folder dict. A Windows drive (``C:\\data``) is part of the path.
    PATTERN may list several globs separated by commas.
    """
    if "=" not in spec:
        raise AgentError("A folder is NAME=PATH:STREAM[:PATTERN], e.g. sales=~/Sales:Sales Feed:*.csv (got %r)." % spec)
    name, rest = spec.split("=", 1)
    name = name.strip()
    if not _NAME.match(name):
        raise AgentError("Folder name %r: use letters, digits, '.', '_' or '-' (at most 64)." % name)
    drive = ""
    if re.match(r"^[A-Za-z]:[\\/]", rest):
        drive, rest = rest[:2], rest[2:]
    parts = rest.split(":")
    if len(parts) < 2 or not parts[0] or not parts[1].strip():
        raise AgentError("A folder is NAME=PATH:STREAM[:PATTERN] (got %r)." % spec)
    path = os.path.abspath(os.path.expanduser(drive + parts[0]))
    if not os.path.isdir(path):
        raise AgentError("%s is not a folder." % path)
    pattern = ":".join(parts[2:]).strip() or None
    return {"name": name, "path": path, "stream": parts[1].strip(), "pattern": pattern, "recursive": bool(recursive)}


def public_folder(folder):
    """What the server is told about a folder: never its path."""
    return {"name": folder["name"], "stream": folder["stream"], "pattern": folder.get("pattern"),
            "recursive": bool(folder.get("recursive", True))}


def os_description():
    if sys.platform == "darwin":
        return "macOS %s" % (platform.mac_ver()[0] or platform.release())
    return "%s %s" % (platform.system(), platform.release())


# --------------------------------------------------------------------- register

def register(url, api_key, name, folders, interval=DEFAULT_INTERVAL, client_factory=TransferClient):
    """Registers this machine with the saved login's key, then keeps only the agent's own key."""
    if not _NAME.match(name or ""):
        raise AgentError("Agent name %r: use letters, digits, '.', '_' or '-' (at most 64)." % name)
    if not folders:
        raise AgentError("Give at least one --folder NAME=PATH:STREAM.")
    names = [f["name"] for f in folders]
    if len(set(names)) != len(names):
        raise AgentError("Folder names must differ: %s." % ", ".join(names))
    existing = load_config(required=False)
    if existing and existing.get("agentId"):
        raise AgentError("This machine is already registered as agent '%s' (%s). Delete %s to register again."
                         % (existing.get("name"), existing.get("agentId"), config_path()))
    client = client_factory(url, api_key)
    answer = client.register(name, socket.gethostname(), os_description(), __version__, [public_folder(f) for f in folders])
    data = {"server": credentials.normalise_url(url), "agentId": answer["agentId"], "agentKey": answer["agentKey"],
            "name": answer.get("name") or name, "namespaceId": answer.get("namespaceId"), "intervalSeconds": interval,
            "folders": folders}
    save_config(data)
    return data


# --------------------------------------------------------------------- run

class Agent(object):
    """
    The heartbeat-and-sync loop. Injectable clock, sleep and client so tests drive it step by step.

    Each cycle: sync every folder when its interval is up (or the server asked), then hold a
    heartbeat open until the next sync is due (at most 25 s). Commands come back on the heartbeat
    and are acknowledged once done.
    """

    def __init__(self, config, client=None, log=None, clock=time.monotonic, sleep=time.sleep, settle=SETTLE_SECONDS):
        self.config = config
        self.client = client or TransferClient(config["server"], config["agentKey"])
        self.log = log or (lambda message: None)
        self.clock = clock
        self.sleep = sleep
        self.settle = settle
        self.interval = max(5, int(config.get("intervalSeconds") or DEFAULT_INTERVAL))
        self.engines = {}
        self.errors = {}
        for folder in config.get("folders") or []:
            self._engine(folder)
        self.next_sync = 0.0
        self.stopped_reason = None

    def _engine(self, folder):
        try:
            engine = SyncEngine(
                folder["path"], folder["stream"], self.client, manifest_path=manifest_path(folder["name"]),
                patterns=_patterns(folder.get("pattern")), recursive=folder.get("recursive", True),
                source={"agentId": self.config["agentId"], "folder": folder["name"]},
                log=lambda message, n=folder["name"]: self.log("[%s] %s" % (n, message)),
            )
            self.engines[folder["name"]] = engine
            self.errors.pop(folder["name"], None)
        except SyncError as e:
            self.errors[folder["name"]] = str(e)
            self.log("[%s] %s" % (folder["name"], e))

    def folder_status(self):
        out = []
        for folder in self.config.get("folders") or []:
            item = public_folder(folder)
            engine = self.engines.get(folder["name"])
            if engine:
                item.update(engine.status())
            else:
                item.update({"files": 0, "pending": 0, "lastSyncAt": None, "lastError": self.errors.get(folder["name"])})
            item.pop("pattern", None)
            item.pop("recursive", None)
            out.append(item)
        return out

    def sync_all(self):
        """Syncs every folder; returns an error summary, or None when all went through."""
        problems = []
        for folder in self.config.get("folders") or []:
            if folder["name"] not in self.engines:
                self._engine(folder)  # the folder may have appeared since (a drive mounted)
            engine = self.engines.get(folder["name"])
            if not engine:
                problems.append("%s: %s" % (folder["name"], self.errors.get(folder["name"])))
                continue
            try:
                result = engine.run_once(settle=self.settle, sleep=self.sleep)
            except ApiError as e:
                if e.status in (401, 403):
                    raise
                engine.last_error = str(e)
                problems.append("%s: %s" % (folder["name"], e))
                continue
            except OSError as e:
                engine.last_error = str(e)
                problems.append("%s: %s" % (folder["name"], e))
                continue
            if result["failed"]:
                problems.append("%s: %d file(s) failed" % (folder["name"], len(result["failed"])))
        self.next_sync = self.clock() + self.interval
        return "; ".join(problems) or None

    def cycle(self):
        """One sync-if-due plus one heartbeat. False once the agent has to stop."""
        if self.clock() >= self.next_sync:
            self.sync_all()
        wait = int(max(0, min(MAX_WAIT, self.next_sync - self.clock())))
        began = self.clock()
        try:
            answer = self.client.heartbeat(self.config["agentId"], self.folder_status(), wait=wait) or {}
        except ApiError as e:
            if e.status in (401, 403):
                self.stopped_reason = "DataFitch refused the agent's key (HTTP %d): it was disabled or deleted. %s" % (e.status, e)
                return False
            if e.status == 404:
                self.stopped_reason = "DataFitch does not know this agent any more (deleted?): %s" % e
                return False
            self.log("heartbeat failed: %s; retrying" % e)
            self.sleep(min(60, max(5, wait or 5)))
            return True
        if answer.get("status") == "DISABLED":
            self.stopped_reason = "The agent was disabled in DataFitch."
            return False
        commands = answer.get("commands") or []
        for command in commands:
            if not self._run_command(command):
                return False
        if not commands:
            # A server that answers at once (no long-poll) must not make this loop spin.
            elapsed = self.clock() - began
            poll = int(answer.get("pollSeconds") or 30)
            rest = min(poll, max(0.0, self.next_sync - self.clock())) - elapsed
            if wait and rest > 0.5:
                self.sleep(rest)
        return True

    def _run_command(self, command):
        kind, cid = command.get("type"), command.get("id")
        if kind == "SYNC_NOW":
            self.log("sync requested by DataFitch")
            try:
                error = self.sync_all()
            except ApiError as e:
                self._ack(cid, str(e))
                self.stopped_reason = "DataFitch refused the agent's key (HTTP %d): %s" % (e.status, e)
                return False
            self._ack(cid, error)
            return True
        if kind == "STOP":
            self._ack(cid, None)
            self.stopped_reason = "DataFitch asked the agent to stop."
            return False
        self._ack(cid, "This agent (version %s) does not know the command '%s'." % (__version__, kind))
        return True

    def _ack(self, command_id, error):
        if not command_id:
            return
        try:
            self.client.ack(self.config["agentId"], command_id, error)
        except ApiError as e:
            self.log("could not acknowledge command %s: %s" % (command_id, e))

    def run(self, max_cycles=None):
        cycles = 0
        while max_cycles is None or cycles < max_cycles:
            cycles += 1
            try:
                if not self.cycle():
                    break
            except ApiError as e:
                if e.status in (401, 403):
                    self.stopped_reason = "DataFitch refused the agent's key (HTTP %d): %s" % (e.status, e)
                    break
                raise
        return self.stopped_reason


def _patterns(pattern):
    return [p.strip() for p in (pattern or "").split(",") if p.strip()]


# --------------------------------------------------------------------- service files

LAUNCHD_LABEL = "io.datafitch.agent"
SYSTEMD_UNIT = "datafitch-agent.service"


def service_definition():
    """(kind, path or None, content, how to start it) for this OS."""
    exe = sys.executable
    args = [exe, "-m", "datafitch_cli", "agent", "run"]
    agent_home = os.environ.get("DF_AGENT_HOME")
    log_file = os.path.join(home(), "agent.log")
    if sys.platform == "darwin":
        path = os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents", LAUNCHD_LABEL + ".plist")
        env = ""
        if agent_home:
            env = "  <key>EnvironmentVariables</key>\n  <dict><key>DF_AGENT_HOME</key><string>%s</string></dict>\n" % _xml(agent_home)
        content = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
            '<plist version="1.0">\n<dict>\n'
            "  <key>Label</key><string>%s</string>\n"
            "  <key>ProgramArguments</key>\n  <array>\n%s  </array>\n"
            "%s"
            "  <key>RunAtLoad</key><true/>\n"
            "  <key>KeepAlive</key><true/>\n"
            "  <key>ThrottleInterval</key><integer>30</integer>\n"
            "  <key>StandardOutPath</key><string>%s</string>\n"
            "  <key>StandardErrorPath</key><string>%s</string>\n"
            "</dict>\n</plist>\n"
        ) % (LAUNCHD_LABEL, "".join("    <string>%s</string>\n" % _xml(a) for a in args), env, _xml(log_file), _xml(log_file))
        return "launchd", path, content, "launchctl load -w %s" % path
    if sys.platform.startswith("linux"):
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
        path = os.path.join(base, "systemd", "user", SYSTEMD_UNIT)
        env = "Environment=DF_AGENT_HOME=%s\n" % agent_home if agent_home else ""
        content = (
            "[Unit]\nDescription=DataFitch local agent\nAfter=network-online.target\n\n"
            "[Service]\nExecStart=%s\n%sRestart=always\nRestartSec=30\n\n"
            "[Install]\nWantedBy=default.target\n"
        ) % (" ".join(_sh(a) for a in args), env)
        return "systemd", path, content, "systemctl --user daemon-reload && systemctl --user enable --now %s" % SYSTEMD_UNIT
    command = 'schtasks /Create /TN "DataFitch Agent" /SC ONLOGON /RL LIMITED /TR "\\"%s\\" -m datafitch_cli agent run"' % exe
    return "schtasks", None, command, command


def _xml(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _sh(text):
    return text if re.match(r"^[A-Za-z0-9_./:=@+-]+$", text) else "'%s'" % text.replace("'", "'\\''")

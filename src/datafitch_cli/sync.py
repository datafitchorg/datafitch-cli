"""
Keeping a folder and a DataFitch stream in step: the engine behind ``datafitch data sync`` and the
local agent.

Each file is one delivery. A file is sent once; it is sent again only when it changes (size or
modified time, and then its content too, so a file that was merely touched is not re-sent).

What has been sent is kept in a manifest, ``.datafitch-sync.json`` in the folder for ``data sync``
(the agent keeps its manifests in its own folder so it never writes to the folders it reads):

    {"version": 1, "stream": "Sales Feed", "server": "https://…",
     "files": {"2026/12/a.csv": {"size": 1024, "mtime": 1735550000000, "sha256": "…",
                                 "uploadId": "…", "status": "COMPLETE", "instanceId": "…",
                                 "syncedAt": "…", "error": null}}}

A file still being written is not sent: it has to show the same size and modified time on two
checks in a row. An upload that was cut off is resumed from what the server holds.
"""
import fnmatch
import json
import os
import time
from datetime import datetime, timezone

from .client import ApiError
from .transfer import sha256_file

MANIFEST_NAME = ".datafitch-sync.json"
MANIFEST_VERSION = 1

# Lock files, partial downloads and editor or OS droppings: never data.
_IGNORED_NAMES = {".ds_store", "thumbs.db", "desktop.ini", MANIFEST_NAME}
_IGNORED_PREFIXES = (".", "~$", ".~lock")
_IGNORED_SUFFIXES = (".part", ".partial", ".tmp", ".temp", ".crdownload", ".download", ".swp", "~")


def ignored(name):
    low = name.lower()
    return low in _IGNORED_NAMES or low.startswith(_IGNORED_PREFIXES) or low.endswith(_IGNORED_SUFFIXES)


def _now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class SyncError(Exception):
    """The folder cannot be synced as asked (missing folder, a manifest for another stream)."""


class Manifest(object):
    def __init__(self, path, stream, server=None, reset=False):
        self.path = path
        self.data = {"version": MANIFEST_VERSION, "stream": stream, "server": server, "files": {}}
        if os.path.isfile(path) and not reset:
            try:
                with open(path, encoding="utf-8") as f:
                    loaded = json.load(f)
            except ValueError:
                raise SyncError("%s is not valid JSON. Delete it (or pass --reset) to start over." % path) from None
            if loaded.get("stream") and loaded["stream"] != stream:
                raise SyncError(
                    "%s records syncs to stream '%s', not '%s'. Pass --reset to start over for '%s' "
                    "(every file is sent again)." % (path, loaded["stream"], stream, stream)
                )
            loaded.setdefault("files", {})
            loaded["stream"] = stream
            if server:
                loaded["server"] = server
            self.data = loaded

    @property
    def files(self):
        return self.data["files"]

    def save(self):
        folder = os.path.dirname(self.path) or "."
        os.makedirs(folder, exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2, sort_keys=True)
            f.write("\n")
        os.replace(tmp, self.path)


class SyncEngine(object):
    """
    One folder feeding one stream.

    ``step()`` is one check: it lists the folder and sends every new or changed file whose size and
    modified time are the same as on the previous check. ``run_once()`` makes two checks a short
    time apart, so a one-off sync sends what is there now.
    """

    def __init__(self, folder, stream, client, manifest_path=None, patterns=None, recursive=False, source=None,
                 process_date=None, tag=None, reset=False, log=None, progress=None, stream_id=None):
        self.folder = os.path.abspath(folder)
        if not os.path.isdir(self.folder):
            raise SyncError("%s is not a folder." % folder)
        self.stream = stream
        self.stream_id = stream_id
        self.client = client
        self.manifest_path = manifest_path or os.path.join(self.folder, MANIFEST_NAME)
        self.patterns = [p for p in (patterns or []) if p] or ["*"]
        self.recursive = recursive
        self.source = source or {}
        self.process_date = process_date
        self.tag = tag
        self.log = log or (lambda message: None)
        self.progress = progress
        self.manifest = Manifest(self.manifest_path, stream, getattr(client, "url", None), reset=reset)
        self._seen = {}  # rel path -> (size, mtime) on the previous check, for files not yet sent
        self.last_sync_at = None
        self.last_error = None

    # ----------------------------------------------------------------- listing

    def scan(self):
        """{relative path: (size, mtime in ms)} of every file that matches, with '/' separators."""
        found = {}
        manifest_abs = os.path.abspath(self.manifest_path)
        for root, dirs, names in os.walk(self.folder):
            dirs[:] = sorted(d for d in dirs if not ignored(d)) if self.recursive else []
            for name in sorted(names):
                if ignored(name) or not any(fnmatch.fnmatch(name, p) for p in self.patterns):
                    continue
                full = os.path.join(root, name)
                if os.path.abspath(full) == manifest_abs or os.path.islink(full) or not os.path.isfile(full):
                    continue
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                if st.st_size == 0:
                    continue
                rel = os.path.relpath(full, self.folder).replace(os.sep, "/")
                found[rel] = (st.st_size, int(st.st_mtime * 1000))
        return found

    def _needs_sending(self, rel, sig):
        entry = self.manifest.files.get(rel)
        if not entry:
            return True
        if entry.get("status") == "COMPLETE" and entry.get("size") == sig[0] and entry.get("mtime") == sig[1]:
            return False
        return True

    # ----------------------------------------------------------------- syncing

    def step(self):
        """One check. Returns {"sent": [...], "failed": [...], "pending": [...], "unchanged": n}."""
        summary = {"sent": [], "failed": [], "pending": [], "unchanged": 0}
        current = self.scan()
        seen, self._seen = self._seen, {}
        for rel, sig in current.items():
            if not self._needs_sending(rel, sig):
                summary["unchanged"] += 1
                continue
            if seen.get(rel) != sig:
                # New or still changing: send it once it holds still for a check.
                self._seen[rel] = sig
                summary["pending"].append(rel)
                continue
            result = self._send(rel, sig)
            if result is None:
                summary["unchanged"] += 1
            elif result:
                summary["sent"].append(rel)
            else:
                summary["failed"].append(rel)
        self.last_sync_at = _now_iso()
        self.last_error = None if not summary["failed"] else "%d file(s) failed" % len(summary["failed"])
        return summary

    def run_once(self, settle=2.0, sleep=time.sleep):
        """Two checks ``settle`` seconds apart; the second's sends are what count."""
        first = self.step()
        if not first["pending"]:
            return first
        sleep(settle)
        second = self.step()
        second["sent"] = first["sent"] + second["sent"]
        second["failed"] = first["failed"] + second["failed"]
        return second

    def pending_count(self):
        return len(self._seen)

    def status(self):
        """What the agent reports for this folder: counts only, never a path."""
        files = self.manifest.files
        return {
            "files": sum(1 for e in files.values() if e.get("status") == "COMPLETE"),
            "pending": self.pending_count() + sum(1 for e in files.values() if e.get("status") != "COMPLETE"),
            "lastSyncAt": self.last_sync_at,
            "lastError": self.last_error,
        }

    def _send(self, rel, sig):
        """True sent, False failed, None content unchanged (only the timestamp moved)."""
        full = os.path.join(self.folder, rel.replace("/", os.sep))
        entry = self.manifest.files.get(rel) or {}
        try:
            digest = sha256_file(full)
        except OSError as e:
            self.log("! %s: cannot read it (%s)" % (rel, e))
            return False
        if entry.get("status") == "COMPLETE" and entry.get("sha256") == digest:
            entry.update({"size": sig[0], "mtime": sig[1]})
            self.manifest.save()
            return None
        # Resume only the upload of this very content; a changed file is a new delivery.
        resume = entry.get("uploadId") if entry.get("status") in ("OPEN", "FAILED") and entry.get("sha256") == digest else None
        entry = {"size": sig[0], "mtime": sig[1], "sha256": digest, "uploadId": resume, "status": "OPEN",
                 "instanceId": None, "syncedAt": None, "error": None}
        self.manifest.files[rel] = entry

        def started(upload_id):
            entry["uploadId"] = upload_id
            self.manifest.save()

        source = dict(self.source)
        source.update({"relativePath": rel, "modifiedTime": sig[1]})
        progress = (lambda sent, total: self.progress(rel, sent, total)) if self.progress else None
        try:
            answer = self.client.upload_file(
                full, file_name=os.path.basename(full), stream=self.stream, stream_id=self.stream_id,
                process_date=self.process_date, tag=self.tag, source=source, resume_upload_id=resume,
                sha256=digest, on_started=started, progress=progress,
            ) or {}
        except ApiError as e:
            entry.update({"status": "FAILED", "error": str(e)})
            self.manifest.save()
            self.log("! %s: %s%s" % (rel, e, "" if e.status == 0 else " (HTTP %d)" % e.status))
            if e.status in (401, 403):
                raise
            return False
        except OSError as e:
            entry.update({"status": "FAILED", "error": str(e)})
            self.manifest.save()
            self.log("! %s: %s" % (rel, e))
            return False
        entry.update({"status": "COMPLETE", "instanceId": answer.get("instanceId"), "syncedAt": _now_iso(), "error": None})
        self.manifest.save()
        self.log("sent %s -> instance %s" % (rel, answer.get("instanceId") or "?"))
        return True

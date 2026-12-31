"""
Sending files to DataFitch: resumable uploads and the local agent's calls.

- ``/api/external/v1/uploads``  start an upload, send it in chunks, complete it (``streams:write``)
- ``/api/external/v1/agents``   register an agent, heartbeat (long-poll), acknowledge commands
- ``/api/external/v1/streams/instances/{id}``  how the delivery an upload became is going

An upload is resumable: every chunk names the offset it starts at, and when the server holds a
different number of bytes it answers 409 with the count it has, so the next chunk starts there.
Chunks and completing are safe to repeat, so network errors and 5xx answers are retried with
backoff; a 4xx is the server's decision and is not retried.

Completing joins the chunks and hands the file to its stream, which takes a while for a big file. If
the answer is lost (or another request is already completing it, perhaps on another core node), the
server says COMPLETING and the client asks for the upload's status until it is COMPLETE or FAILED.

``PendingUploads`` keeps the uploads ``data push`` has not finished, so running the same command again
after it was stopped continues each file from what the server holds.

Only the Python standard library is used, as in ``client.py``.
"""
import hashlib
import json
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

from . import __version__, credentials
from .client import ApiError

UPLOADS = "/api/external/v1/uploads"
AGENTS = "/api/external/v1/agents"
INSTANCES = "/api/external/v1/streams/instances"

DEFAULT_CHUNK = 8 * 1024 * 1024
MAX_CHUNK = 64 * 1024 * 1024
READ_BLOCK = 1024 * 1024
MAX_WAIT = 25
# Completing a big file can take minutes: joining its chunks, checksumming, copying to the store.
COMPLETE_TIMEOUT = 600
# How long to keep asking about an upload the server is still completing.
COMPLETING_PATIENCE = 3600
# The server gives up on an upload nothing was added to for 24 hours; so does PendingUploads.
PENDING_HOURS = 24

# Answers worth asking again: no answer at all (0), rate limited, or the server's own trouble.
RETRYABLE = {0, 429, 500, 502, 503, 504}


def sha256_file(path, block=READ_BLOCK):
    """The file's SHA-256, read a block at a time so a large file is never held in memory."""
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(block)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


class TransferClient(object):
    def __init__(self, url, api_key, timeout=120, retries=5, backoff=1.0, sleep=time.sleep):
        self.url = credentials.normalise_url(url)
        self.api_key = api_key
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self.sleep = sleep
        cafile = os.environ.get("DF_CA_BUNDLE")
        self.context = ssl.create_default_context(cafile=cafile) if cafile else ssl.create_default_context()

    # ----------------------------------------------------------------- uploads

    def start(self, file_name, size, stream=None, stream_id=None, sha256=None, process_date=None, tag=None,
              auto_submit=None, source=None):
        body = {"fileName": file_name, "size": size}
        if stream_id:
            body["streamId"] = stream_id
        elif stream:
            body["stream"] = stream
        for key, value in (("sha256", sha256), ("processDate", process_date), ("instanceTag", tag), ("autoSubmit", auto_submit)):
            if value is not None:
                body[key] = value
        if source:
            body["source"] = {k: v for k, v in source.items() if v is not None}
        # Not retried: a repeated start would leave an orphan upload behind (it expires, but still).
        return self._request("POST", UPLOADS, body, retry=False)

    def put_chunk(self, upload_id, offset, data):
        path = "%s/%s?offset=%d" % (UPLOADS, _quote(upload_id), offset)
        return self._request("PUT", path, raw=data)

    def status(self, upload_id):
        return self._request("GET", "%s/%s" % (UPLOADS, _quote(upload_id)))

    def complete(self, upload_id):
        """Completes the upload and waits while the server (any of its nodes) is loading it."""
        answer = self._request("POST", "%s/%s/complete" % (UPLOADS, _quote(upload_id)), {}, timeout=COMPLETE_TIMEOUT) or {}
        if answer.get("status") == "COMPLETING":
            return self.await_completed(upload_id)
        return answer

    def await_completed(self, upload_id):
        """Asks for the status of an upload being completed until it settles; returns complete's answer."""
        waited, delay = 0.0, 1.0
        while waited < COMPLETING_PATIENCE:
            self.sleep(delay)
            waited += delay
            delay = min(delay * 2, 10.0)
            st = self.status(upload_id) or {}
            if st.get("status") == "COMPLETE":
                # Completing a completed upload answers with its instance again.
                return self._request("POST", "%s/%s/complete" % (UPLOADS, _quote(upload_id)), {}, timeout=COMPLETE_TIMEOUT)
            if st.get("status") != "COMPLETING":
                raise ApiError(422, st.get("error") or "The upload ended %s." % st.get("status"), st)
        raise ApiError(0, "The server is still loading upload %s after %d minutes; check it later with its id."
                       % (upload_id, COMPLETING_PATIENCE // 60))

    def abort(self, upload_id):
        return self._request("DELETE", "%s/%s" % (UPLOADS, _quote(upload_id)))

    def instance(self, instance_id):
        return self._request("GET", "%s/%s" % (INSTANCES, _quote(instance_id)))

    def upload_file(self, path, file_name=None, stream=None, stream_id=None, process_date=None, tag=None,
                    auto_submit=None, source=None, resume_upload_id=None, sha256=None, on_started=None, progress=None):
        """
        Sends one file and completes the upload; returns the server's answer to complete.

        ``resume_upload_id`` picks up an upload an earlier attempt started: if the server still has
        it open for a file of this size, sending continues from what it holds. ``on_started(id)`` is
        called as soon as the upload has an id, so a caller can save it before any bytes go.
        ``progress(sent, total)`` follows every chunk.
        """
        size = os.path.getsize(path)
        if size <= 0:
            raise ApiError(400, "%s is empty: there is nothing to send." % path)
        digest = sha256 or sha256_file(path)
        upload_id, received, chunk = None, 0, DEFAULT_CHUNK
        if resume_upload_id:
            try:
                st = self.status(resume_upload_id)
            except ApiError as e:
                if e.status not in (404, 410):
                    raise
                st = None
            if st and st.get("status") in ("COMPLETE", "COMPLETING") and st.get("size") == size:
                # Sent in full already; only the answer was lost.
                return self.complete(resume_upload_id)
            if st and st.get("status") == "OPEN" and st.get("size") == size:
                upload_id, received = resume_upload_id, int(st.get("received") or 0)
                chunk = max(1, min(int(st.get("chunkSize") or DEFAULT_CHUNK), int(st.get("maxChunkSize") or MAX_CHUNK)))
        if upload_id is None:
            started = self.start(file_name or os.path.basename(path), size, stream=stream, stream_id=stream_id, sha256=digest,
                                 process_date=process_date, tag=tag, auto_submit=auto_submit, source=source)
            upload_id = started["uploadId"]
            received = int(started.get("received") or 0)
            chunk = int(started.get("chunkSize") or DEFAULT_CHUNK)
            chunk = max(1, min(chunk, int(started.get("maxChunkSize") or MAX_CHUNK)))
        if on_started:
            on_started(upload_id)
        if progress:
            progress(received, size)
        for _ in range(3):
            received = self._send_from(path, upload_id, received, size, chunk, progress)
            try:
                return self.complete(upload_id)
            except ApiError as e:
                held = e.body.get("received") if e.status == 409 else None
                if held is None or int(held) >= size:
                    raise
                # The server lost the tail (or never had it): send from what it holds and try again.
                received = int(held)
        raise ApiError(409, "The server kept losing parts of %s; try again later." % path)

    def _send_from(self, path, upload_id, received, size, chunk, progress):
        conflicts = 0
        with open(path, "rb") as f:
            while received < size:
                f.seek(received)
                data = f.read(min(chunk, size - received))
                if not data:
                    raise ApiError(400, "%s got shorter while it was being sent (%d of %d bytes)." % (path, received, size))
                try:
                    answer = self.put_chunk(upload_id, received, data)
                    received = int(answer.get("received", received + len(data)))
                except ApiError as e:
                    if e.status != 409 or e.body.get("received") is None:
                        raise
                    conflicts += 1
                    if conflicts > 20:
                        raise
                    # The server holds a different count (a retried chunk that did land, or a restart):
                    # carry on from what it has.
                    received = int(e.body["received"])
                if progress:
                    progress(received, size)
        return received

    # ----------------------------------------------------------------- agents

    def register(self, name, hostname, os_name, version, folders):
        body = {"name": name, "hostname": hostname, "os": os_name, "version": version, "folders": folders}
        return self._request("POST", AGENTS + "/register", body, retry=False)

    def heartbeat(self, agent_id, folders, wait=MAX_WAIT, version=__version__):
        wait = max(0, min(int(wait), MAX_WAIT))
        body = {"version": version, "wait": wait, "folders": folders}
        # One attempt: the agent's own loop decides how long to back off.
        return self._request("POST", "%s/%s/heartbeat" % (AGENTS, _quote(agent_id)), body, timeout=wait + 30, retry=False)

    def ack(self, agent_id, command_id, error=None):
        path = "%s/%s/commands/%s/ack" % (AGENTS, _quote(agent_id), _quote(command_id))
        return self._request("POST", path, {"error": error})

    # ----------------------------------------------------------------- plumbing

    def _request(self, method, path, body=None, raw=None, timeout=None, retry=True):
        attempts = (self.retries if retry else 0) + 1
        delay = self.backoff
        for attempt in range(attempts):
            try:
                return self._once(method, path, body, raw, timeout)
            except ApiError as e:
                if e.status not in RETRYABLE or attempt == attempts - 1:
                    raise
            self.sleep(delay)
            delay = min(delay * 2, 60)
        raise AssertionError("unreachable")

    def _once(self, method, path, body, raw, timeout):
        if raw is not None:
            data, content_type = raw, "application/octet-stream"
        elif body is not None:
            data, content_type = json.dumps(body).encode("utf-8"), "application/json"
        else:
            data, content_type = None, None
        req = urllib.request.Request(self.url + path, data=data, method=method)  # noqa: S310 (scheme checked in __init__)
        req.add_header("X-API-Key", self.api_key)
        req.add_header("Accept", "application/json")
        req.add_header("User-Agent", "datafitch-cli/%s" % __version__)
        if content_type:
            req.add_header("Content-Type", content_type)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout, context=self.context) as resp:  # noqa: S310
                text = resp.read()
                return json.loads(text.decode("utf-8")) if text else None
        except urllib.error.HTTPError as e:
            text = e.read()
            try:
                payload = json.loads(text.decode("utf-8")) if text else {}
            except ValueError:
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            message = payload.get("message") or payload.get("detail") or payload.get("title") or ("HTTP %d" % e.code)
            raise ApiError(e.code, message, payload) from None
        except urllib.error.URLError as e:
            raise ApiError(0, "Could not reach %s: %s" % (self.url, e.reason)) from None
        except OSError as e:
            raise ApiError(0, "Could not reach %s: %s" % (self.url, e)) from None


class PendingUploads(object):
    """
    The uploads ``data push`` started and has not finished, so a run that was stopped (or lost the
    network for good) continues next time instead of sending every byte again.

    Kept in ``pending-uploads.json`` in the CLI's config folder. An entry is for one file as it was:
    server, stream, path, size and modification time; change any of them and the file is sent anew.
    Losing the file only costs a resend, so it is written without locking.
    """

    def __init__(self, path=None):
        self.path = path or os.path.join(credentials.config_dir(), "pending-uploads.json")

    @staticmethod
    def key(server, stream, stream_id, path):
        st = os.stat(path)
        return json.dumps([server, stream_id or stream, os.path.abspath(path), st.st_size, st.st_mtime_ns])

    def get(self, key):
        return self._load().get(key)

    def put(self, key, upload_id, sha256):
        data = self._load()
        data[key] = {"uploadId": upload_id, "sha256": sha256, "at": time.time()}
        self._save(data)

    def drop(self, key):
        data = self._load()
        if data.pop(key, None) is not None:
            self._save(data)

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        cutoff = time.time() - PENDING_HOURS * 3600
        return {k: v for k, v in data.items() if isinstance(v, dict) and v.get("at", 0) > cutoff}

    def _save(self, data):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = "%s.%d.tmp" % (self.path, os.getpid())
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=1)
            os.replace(tmp, self.path)
        except OSError:
            pass  # Only resuming is lost.


def _quote(value):
    return urllib.parse.quote(str(value), safe="")

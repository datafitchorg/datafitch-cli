"""
The DataFitch plugin API, as an API key reaches it: ``/api/external/v1/plugins``.

A key works in exactly one namespace, the one it was issued for; the server takes the namespace
from the key and never from the request. Saving drafts needs the ``plugins:write`` scope and
publishing needs ``plugins:publish`` as well.

Only the Python standard library is used (urllib), with certificate checks always on. For a
company certificate authority, point ``DF_CA_BUNDLE`` at its PEM file.
"""
import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request

from . import __version__, credentials

BASE = "/api/external/v1/plugins"


class ApiError(Exception):
    """The server refused, or could not be reached. ``status`` is the HTTP status (0: no answer)."""

    def __init__(self, status, message, body=None):
        Exception.__init__(self, message)
        self.status = status
        self.body = body or {}


class Client(object):
    def __init__(self, url, api_key, timeout=600):
        # Every request URL starts with this, so checking it once rules out file: and other schemes.
        self.url = credentials.normalise_url(url)
        self.api_key = api_key
        self.timeout = timeout
        cafile = os.environ.get("DF_CA_BUNDLE")
        self.context = ssl.create_default_context(cafile=cafile) if cafile else ssl.create_default_context()

    # ----------------------------------------------------------------- calls

    def whoami(self):
        return self._request("GET", "/whoami")

    def list(self):
        return self._request("GET", "")

    def get(self, plugin_id):
        return self._request("GET", "/" + _quote(plugin_id))

    def by_key(self, plugin_key):
        """The plugin with this manifest id, or None when the key's namespace has none."""
        try:
            return self._request("GET", "/by-key?" + urllib.parse.urlencode({"key": plugin_key}))
        except ApiError as e:
            if e.status == 404:
                return None
            raise

    def create(self, draft):
        return self._request("POST", "", _push_body(draft, None))

    def update(self, plugin_id, draft, base_update_date, force=False):
        query = "?force=true" if force else ""
        return self._request("PUT", "/" + _quote(plugin_id) + query, _push_body(draft, base_update_date))

    def validate(self, draft):
        return self._request("POST", "/validate", _push_body(draft, None))

    def test(self, plugin_id):
        return self._request("POST", "/" + _quote(plugin_id) + "/test", {})

    def versions(self, plugin_id):
        return self._request("GET", "/" + _quote(plugin_id) + "/versions")

    def publish(self, plugin_id, changelog):
        return self._request("POST", "/" + _quote(plugin_id) + "/versions", {"changelog": changelog})

    # ----------------------------------------------------------------- plumbing

    def _request(self, method, path, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.url + BASE + path, data=data, method=method)  # noqa: S310 (scheme checked in __init__)
        req.add_header("X-API-Key", self.api_key)
        req.add_header("Accept", "application/json")
        req.add_header("User-Agent", "datafitch-cli/%s" % __version__)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self.context) as resp:  # noqa: S310 (scheme checked in __init__)
                raw = resp.read()
                return json.loads(raw.decode("utf-8")) if raw else None
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else {}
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


def _push_body(draft, base_update_date):
    body = {"manifest": draft.get("manifest"), "files": draft.get("files") or {}, "fixtures": draft.get("fixtures") or []}
    if base_update_date:
        body["baseUpdateDate"] = base_update_date
    return body


def _quote(value):
    return urllib.parse.quote(str(value), safe="")

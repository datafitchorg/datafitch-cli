"""
datafitch_sdk as the platform provides it at run time: the Context a plugin's run() receives.

The published SDK (pip install datafitch-cli) has the same names, so code written against it runs
here unchanged. This copy is loaded into the run by the harness; it is not linted, which is why the
network goes through ctx.http and not through the plugin's own imports.
"""
import json as _json
import urllib.error as _urlerror
import urllib.parse as _urlparse
import urllib.request as _urlrequest

__all__ = ["Context", "PluginError"]

_HTTP_TIMEOUT_SECONDS = 30
_MAX_RESPONSE_BYTES = 20 * 1024 * 1024


class PluginError(Exception):
    """Raise this to fail the run with a message meant for the pipeline's user."""


class _Log:
    def __init__(self, name):
        self._name = name

    def _emit(self, level, msg, *args):
        text = (msg % args) if args else str(msg)
        print("[%s] %s: %s" % (level, self._name, text), flush=True)

    def debug(self, msg, *args):
        self._emit("DEBUG", msg, *args)

    def info(self, msg, *args):
        self._emit("INFO", msg, *args)

    def warning(self, msg, *args):
        self._emit("WARN", msg, *args)

    warn = warning

    def error(self, msg, *args):
        self._emit("ERROR", msg, *args)


class _Http:
    """Calls to the hosts the manifest lists under permissions.network, and nowhere else."""

    def __init__(self, allowed_hosts):
        self._allowed = {h.lower() for h in (allowed_hosts or [])}

    def _check(self, url):
        parts = _urlparse.urlsplit(url)
        if parts.scheme != "https":
            raise PluginError("ctx.http only calls https:// URLs, not %r" % url)
        host = (parts.hostname or "").lower()
        if host not in self._allowed:
            raise PluginError(
                "ctx.http cannot call %s: it is not in this plugin's permissions.network (%s)"
                % (host, ", ".join(sorted(self._allowed)) or "none")
            )

    def request(self, method, url, params=None, headers=None, json=None, data=None):
        if params:
            url = url + ("&" if "?" in url else "?") + _urlparse.urlencode(params, doseq=True)
        self._check(url)
        body = None
        hdrs = dict(headers or {})
        if json is not None:
            body = _json.dumps(json).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        elif data is not None:
            body = data if isinstance(data, bytes) else str(data).encode("utf-8")
        hdrs.setdefault("User-Agent", "datafitch-plugin/1")
        req = _urlrequest.Request(url, data=body, headers=hdrs, method=method.upper())
        try:
            with _urlrequest.urlopen(req, timeout=_HTTP_TIMEOUT_SECONDS) as resp:
                raw = resp.read(_MAX_RESPONSE_BYTES + 1)
                if len(raw) > _MAX_RESPONSE_BYTES:
                    raise PluginError("The response from %s is over 20 MB" % url)
                return resp.status, raw
        except _urlerror.HTTPError as e:
            raise PluginError("%s %s answered HTTP %s" % (method.upper(), url, e.code)) from None
        except _urlerror.URLError as e:
            raise PluginError("%s %s failed: %s" % (method.upper(), url, e.reason)) from None

    def get_json(self, url, params=None, headers=None):
        _, raw = self.request("GET", url, params=params, headers=headers)
        return _json.loads(raw.decode("utf-8"))

    def post_json(self, url, payload, headers=None):
        _, raw = self.request("POST", url, headers=headers, json=payload)
        return _json.loads(raw.decode("utf-8")) if raw else None

    def get_text(self, url, params=None, headers=None):
        _, raw = self.request("GET", url, params=params, headers=headers)
        return raw.decode("utf-8")


class Context:
    """What a plugin can reach besides its inputs and settings."""

    def __init__(self, plugin_id="", version="", variables=None, run_id=None, test_run=False,
                 network=None, secrets=None, preview=False, row_columns=None):
        self.plugin_id = plugin_id
        self.version = version
        self.variables = dict(variables or {})
        self.run_id = run_id
        self.test_run = bool(test_run)
        self.preview = bool(preview)
        self.log = _Log(plugin_id or "plugin")
        self.http = _Http(network)
        self._secrets = dict(secrets or {})
        self._row_columns = dict(row_columns or {})

    def secret(self, key):
        """The value of a setting declared with type: secret."""
        if key not in self._secrets:
            raise PluginError("%r is not a secret setting of this plugin" % key)
        return self._secrets[key]

    def connector(self, name):
        raise PluginError("Connector access arrives with the sandboxed plugin runner.")

    def variable(self, name, default=None):
        return self.variables.get(name, default)

    def row_columns(self, setting):
        """The output column names of each row of a list setting, for columns declared with forEach.

        One dict per row, in the setting's order, from each column's name pattern to the name it has
        in that row: for rules [{"valueColumn": "km", "toUnit": "m"}] and the pattern
        "{valueColumn}_{toUnit}", ctx.row_columns("rules")[0]["{valueColumn}_{toUnit}"] is "km_m".
        A list with no rows, or no repeated columns, gives [].
        """
        return [dict(r) for r in self._row_columns.get(setting, [])]


def _make_context(execution_context, spec, config):
    """Called by the harness. spec: {pluginId, version, network, secretKeys}."""
    ec = execution_context or {}
    variables = {}
    for key in ("trainVars", "pipelineVars", "variables", "contextVars"):
        value = ec.get(key) if hasattr(ec, "get") else None
        if isinstance(value, dict):
            variables.update(value)
    secrets = {k: config.get(k) for k in spec.get("secretKeys", []) if k in config}
    return Context(
        plugin_id=spec.get("pluginId", ""),
        version=spec.get("version", ""),
        variables=variables,
        run_id=ec.get("executionId") if hasattr(ec, "get") else None,
        test_run=bool(ec.get("testRun")) if hasattr(ec, "get") else False,
        preview=bool(ec.get("previewMode")) if hasattr(ec, "get") else False,
        network=spec.get("network", []),
        secrets=secrets,
        row_columns=spec.get("rowColumns") or {},
    )

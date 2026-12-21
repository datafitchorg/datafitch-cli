"""
Type hints for datafitch_sdk, for your editor's completions and checks.

The module itself (__init__.py) is the same file the DataFitch platform loads into every plugin
run, so code that works here works there. This stub only describes it.
"""
from collections.abc import Mapping
from typing import Any

__all__ = ["Context", "PluginError"]


class PluginError(Exception):
    """Raise this to fail the run with a message meant for the pipeline's user."""


class _Log:
    """Lines written here show in the block's run log and in the editor's Logs tab."""

    def debug(self, msg: str, *args: Any) -> None:
        """Log at DEBUG. msg may use %-placeholders filled from args."""

    def info(self, msg: str, *args: Any) -> None:
        """Log at INFO, e.g. ctx.log.info("%d rows", len(df))."""

    def warning(self, msg: str, *args: Any) -> None:
        """Log at WARN."""

    def warn(self, msg: str, *args: Any) -> None:
        """Same as warning()."""

    def error(self, msg: str, *args: Any) -> None:
        """Log at ERROR. To fail the run, raise PluginError instead."""


class _Http:
    """HTTPS calls to the hosts listed under permissions.network, and nowhere else. 30 s timeout, 20 MB answers."""

    def request(
        self,
        method: str,
        url: str,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        json: Any = None,
        data: bytes | str | None = None,
    ) -> tuple[int, bytes]:
        """Any method; returns (status, body bytes). Raises PluginError on an HTTP error."""

    def get_json(self, url: str, params: Mapping[str, Any] | None = None, headers: Mapping[str, str] | None = None) -> Any:
        """GET and parse the JSON answer."""

    def post_json(self, url: str, payload: Any, headers: Mapping[str, str] | None = None) -> Any:
        """POST payload as JSON and parse the JSON answer (None for an empty body)."""

    def get_text(self, url: str, params: Mapping[str, Any] | None = None, headers: Mapping[str, str] | None = None) -> str:
        """GET and return the body as text."""


class Context:
    """What a plugin can reach besides its inputs and settings."""

    plugin_id: str
    """The plugin's id, e.g. acme.currency-convert."""
    version: str
    """The version running, e.g. 1.2.0."""
    run_id: str | None
    """The pipeline run, or None in a test."""
    test_run: bool
    """True in tests and in the editor's runs: answer from fixed data instead of calling out."""
    preview: bool
    """True when the pipeline editor previews the block."""
    variables: dict[str, Any]
    log: _Log
    """Logging: ctx.log.info(...), warning(...), error(...)."""
    http: _Http
    """HTTPS calls to the hosts in permissions.network."""

    def secret(self, key: str) -> str:
        """The value of a setting declared with type: secret."""

    def variable(self, name: str, default: Any = None) -> Any:
        """A pipeline variable by its exact name, or default."""

    def connector(self, name: str) -> Any:
        """Not available yet: arrives with the sandboxed plugin runner."""

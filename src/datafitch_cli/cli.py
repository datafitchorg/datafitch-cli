"""
The ``datafitch`` command.

    datafitch login                          save the address and an API key
    datafitch plugin init my-plugin --id acme.my-plugin
    datafitch plugin test                    every check and test case, on this machine
    datafitch plugin run --input rows=sample.csv
    datafitch plugin push                    save the draft on the server and run the checks there
    datafitch plugin publish -m "What changed"

Run ``datafitch <command> --help`` for each command's options. Exit codes: 0 done, 1 checks or tests
failed, 2 bad usage or local problem, 3 the server refused or could not be reached, 4 the plugin was
changed on the server since your last pull or push.
"""
import argparse
import fnmatch
import getpass
import json
import os
import re
import subprocess
import sys
import time

from . import __version__, agent, compare, credentials, manifest, package, rules, runner, static, sync, templates
from .client import ApiError, Client
from .report import FAIL, LEVEL_NAMES, PASS, SKIPPED, WARN, Report
from .transfer import RETRYABLE, PendingUploads, TransferClient, sha256_file

OK, CHECKS_FAILED, USAGE, SERVER, CONFLICT = 0, 1, 2, 3, 4


class Stop(Exception):
    """Ends the command with a message and an exit code."""

    def __init__(self, message, code=USAGE):
        Exception.__init__(self, message)
        self.code = code


# --------------------------------------------------------------------- output

class Out(object):
    def __init__(self, color):
        self.color = color
        encoding = (getattr(sys.stdout, "encoding", None) or "").lower()
        fancy = encoding.startswith("utf")
        self.marks = {PASS: "✔" if fancy else "+", FAIL: "✖" if fancy else "x", WARN: "!", SKIPPED: "-"}

    def paint(self, text, code):
        return "\033[%sm%s\033[0m" % (code, text) if self.color else text

    def ok(self, text):
        print(self.paint(text, "32"))

    def bad(self, text):
        print(self.paint(text, "31"), file=sys.stderr)

    def warn(self, text):
        print(self.paint(text, "33"))

    def dim(self, text):
        print(self.paint(text, "2"))

    def mark(self, status):
        code = {PASS: "32", FAIL: "31", WARN: "33", SKIPPED: "2"}.get(status, "0")
        return self.paint(self.marks.get(status, "?"), code)


def _use_color(args):
    if getattr(args, "no_color", False) or os.environ.get("NO_COLOR"):
        return False
    return sys.stdout.isatty()


def print_report(out, report, verbose=False):
    """A check run, level by level, with each failing test case's differences and logs."""
    checks = report["checks"] if isinstance(report, dict) else report.checks
    fixtures = report.get("fixtures", []) if isinstance(report, dict) else report.fixtures
    by_fixture = {f.get("name"): f for f in fixtures or []}
    for level in (rules.L1, rules.L2, rules.L3):
        in_level = [c for c in checks if c.get("level") == level]
        if not in_level:
            continue
        print("\n" + out.paint(LEVEL_NAMES[level], "1"))
        for c in in_level:
            if c["status"] == PASS and not verbose and c.get("id") not in ("fixture", "manifest.valid", "static"):
                continue
            where = ""
            if c.get("file"):
                where = out.paint("  %s%s" % (c["file"], ":%s" % c["line"] if c.get("line") else ""), "2")
            print("  %s %s%s" % (out.mark(c["status"]), c.get("message"), where))
            fx = by_fixture.get(c.get("fixture")) if c.get("fixture") else None
            if fx and c["status"] == FAIL:
                if fx.get("outputs"):
                    # Several outputs: which matched and which did not, then the differences.
                    print("      " + ", ".join("%s %s" % (out.mark(PASS if o.get("passed") else FAIL), o.get("label") or o.get("name"))
                                              for o in fx["outputs"]))
                for d in fx.get("differences") or []:
                    print("      - " + d)
                logs = "\n".join(fx.get("logs") or []).strip()
                if logs:
                    tail = logs.splitlines()[-15:]
                    print(out.paint("      log:", "2"))
                    for line in tail:
                        print(out.paint("        " + line, "2"))
            if fx and verbose and c["status"] == PASS and fx.get("outputs"):
                for o in fx["outputs"]:
                    print("      %s (%d row%s)" % (o.get("label") or o.get("name"), o.get("totalRows") or 0, "" if o.get("totalRows") == 1 else "s"))
                    print_table(o.get("columns") or [], o.get("rows") or [], o.get("totalRows"), limit=5, indent="        ")
            elif fx and verbose and c["status"] == PASS and fx.get("columns"):
                print_table(fx["columns"], fx.get("rows") or [], fx.get("totalRows"), limit=5, indent="      ")
    fails = sum(1 for c in checks if c["status"] == FAIL)
    warns = sum(1 for c in checks if c["status"] == WARN)
    print()
    if fails:
        # stdout, not stderr: the summary belongs after the report it sums up.
        print(out.paint("%d check(s) failed, %d warning(s)." % (fails, warns), "31"))
    else:
        out.ok("All checks passed%s." % (" (%d warning(s))" % warns if warns else ""))


def print_table(columns, rows, total, limit=20, indent="  "):
    shown = rows[:limit]
    cells = [[_cell(v) for v in row] for row in shown]
    widths = [max([len(str(c))] + [len(r[i]) for r in cells]) for i, c in enumerate(columns)]
    print((indent + "  ".join(str(c).ljust(w) for c, w in zip(columns, widths))).rstrip())
    print(indent + "  ".join("-" * w for w in widths))
    for r in cells:
        print((indent + "  ".join(v.ljust(w) for v, w in zip(r, widths))).rstrip())
    if total is not None and total > len(shown):
        print(indent + "... %d rows in all" % total)


def _cell(v):
    text = "" if v is None else compare.java_value(v)
    return text if len(text) <= 30 else text[:27] + "..."


# --------------------------------------------------------------------- helpers

def _shown(path):
    """A path as short as is clear: relative to the current folder, unless that is on another drive."""
    try:
        rel = os.path.relpath(path)
    except ValueError:  # Windows: a path on another drive has no relative form
        return os.path.abspath(path)
    return os.path.abspath(path) if rel.startswith(os.pardir + os.sep + os.pardir) else rel


def _folder(args):
    return os.path.abspath(getattr(args, "dir", None) or ".")


def _read(folder):
    try:
        draft = package.read(folder)
    except package.PackageError as e:
        raise Stop(str(e)) from None
    # .datafitch/ is not committed, so a fresh clone has no schema for the editor: put it back.
    if not os.path.exists(os.path.join(folder, package.SCHEMA_FILE)):
        try:
            package.ensure_support_files(folder)
        except OSError:
            pass
    return draft


def _client(args):
    try:
        url, key, _ = credentials.resolve(args.profile)
    except credentials.CredentialsError as e:
        raise Stop(str(e)) from None
    return Client(url, key), url


def _python_check(python):
    """Fails early, and clearly, when the Python that runs plugins has no pandas."""
    exe = python or sys.executable
    try:
        done = subprocess.run(
            [exe, "-c", "import sys, pandas; print('%d.%d.%d' % sys.version_info[:3], pandas.__version__)"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60, check=False,
        )
    except OSError as e:
        raise Stop("Cannot run %s: %s" % (exe, e)) from None
    text = done.stdout.decode("utf-8", "replace").strip()
    if done.returncode != 0:
        raise Stop("pandas is not installed for %s. Install it there (pip install pandas), or pass --python with an interpreter that has it." % exe)
    return text.splitlines()[-1].split()


def _api(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except ApiError as e:
        if e.status == 409:
            raise
        if e.status == 401:
            raise Stop("The server did not accept the API key: %s" % e, SERVER) from None
        if e.status == 403:
            raise Stop(str(e), SERVER) from None
        if e.status == 422 and e.body.get("report"):
            raise _ReportStop(str(e), e.body["report"]) from None
        raise Stop("%s%s" % (str(e), "" if e.status == 0 else " (HTTP %d)" % e.status), SERVER) from None


class _ReportStop(Stop):
    def __init__(self, message, report):
        Stop.__init__(self, message, CHECKS_FAILED)
        self.report = report


def _same_server(state, url):
    return bool(state) and state.get("server") == url


def _conflict_message(e):
    who = e.body.get("updateBy") or "someone"
    where = "from the command line" if e.body.get("editedFrom") == "CLI" else "in the browser"
    return (
        "The plugin was saved %s by %s since your last pull or push (%s).\n"
        "  - to keep their changes: commit or copy yours, then `datafitch plugin pull --force` and redo yours on top;\n"
        "  - to replace their version with yours: `datafitch plugin push --force`."
        % (where, who, e.body.get("updateDate") or "time unknown")
    )


# --------------------------------------------------------------------- account commands

def cmd_login(args, out):
    # Enter takes DataFitch's hosted service; an on-premises install types its own address.
    url = args.url or input("DataFitch address [%s]: " % credentials.DEFAULT_URL).strip() or credentials.DEFAULT_URL
    try:
        url = credentials.normalise_url(url)
    except credentials.CredentialsError as e:
        raise Stop(str(e)) from None
    print("Paste an API key (Settings > API Keys): plugins:write for plugins, streams:write for data and the agent. It is not shown as you type.")
    key = getpass.getpass("API key: ").strip()
    if not key:
        raise Stop("No key entered.")
    who = _api(Client(url, key).whoami)
    path = credentials.save(args.profile, url, key)
    out.ok("Logged in to %s as %s, namespace %s." % (url, who.get("runAs"), who.get("namespaceName") or who.get("namespaceId")))
    print("Scopes: %s%s" % (", ".join(who.get("scopes") or []), "" if who.get("canPublish") else "  (no plugins:publish: you can push and test, not publish)"))
    if who.get("expiresDate"):
        print("The key expires %s." % who["expiresDate"])
    out.dim("Saved to %s (readable by you only)." % path)
    return OK


def cmd_logout(args, out):
    if credentials.remove(args.profile):
        out.ok("Removed profile '%s'." % credentials.profile_name(args.profile))
    else:
        print("No saved profile '%s'." % credentials.profile_name(args.profile))
    return OK


def cmd_whoami(args, out):
    client, url = _client(args)
    who = _api(client.whoami)
    print("Server:     %s" % url)
    print("Runs as:    %s" % who.get("runAs"))
    print("Namespace:  %s" % (who.get("namespaceName") or who.get("namespaceId")))
    print("Key:        %s… (%s)" % (who.get("keyPrefix"), who.get("name")))
    print("Scopes:     %s" % ", ".join(who.get("scopes") or []))
    if who.get("expiresDate"):
        print("Expires:    %s" % who["expiresDate"])
    return OK


def cmd_profiles(args, out):
    saved = credentials.profiles()
    if not saved:
        print("No saved profiles. Run `datafitch login`.")
    for name, url in sorted(saved.items()):
        print("%-12s %s" % (name, url))
    return OK


# --------------------------------------------------------------------- local commands

def cmd_templates(args, out):
    for key, (description, _) in templates.TEMPLATES.items():
        print("%-15s %s" % (key, description))
    return OK


def cmd_init(args, out):
    folder = os.path.abspath(args.dir)
    if os.path.exists(os.path.join(folder, package.MANIFEST_FILE)):
        raise Stop("%s already has a plugin.yaml." % folder)
    if not manifest.PLUGIN_ID.match(args.id):
        raise Stop("--id must be <publisher>.<name> in lower case, e.g. acme.currency-normalize.")
    if args.template not in templates.TEMPLATES:
        raise Stop("No template '%s'. Run `datafitch plugin templates` to list them." % args.template)
    name = args.name or args.id.split(".", 1)[1].replace("-", " ").capitalize()
    draft = templates.TEMPLATES[args.template][1](args.id, name)
    package.write(folder, draft)
    out.ok("Created %s from the '%s' template." % (args.dir, args.template))
    print("Next:")
    print("  cd %s" % args.dir)
    print("  datafitch plugin test                 run its checks and test cases (they pass)")
    print("  then edit plugin.yaml, src/main.py and tests/fixtures/, and test again")
    print("Walkthrough: https://github.com/datafitchorg/datafitch-cli/blob/main/docs/walkthrough.md")
    return OK


def _local_checks(folder, draft, python, for_publish=False):
    report = Report()
    report.levels.append(rules.L1)
    manifest.validate(draft["manifest"], draft["files"], draft["fixtures"], for_publish, report)
    if draft["manifest"] is None or not report.passed(rules.L1):
        return report
    report.levels.append(rules.L2)
    static.check(draft["manifest"], draft["files"], report, python=python)
    return report


def cmd_validate(args, out):
    folder = _folder(args)
    draft = _read(folder)
    report = _local_checks(folder, draft, args.python)
    if args.json:
        print(json.dumps(report.as_dict(), indent=2))
    else:
        print_report(out, report, verbose=args.verbose)
    return OK if report.passed() else CHECKS_FAILED


def cmd_test(args, out):
    folder = _folder(args)
    draft = _read(folder)
    py, pd = _python_check(args.python)
    if not args.json:
        out.dim("Running with Python %s, pandas %s (%s)" % (py, pd, args.python or sys.executable))
    report = _local_checks(folder, draft, args.python, for_publish=args.publish_checks)
    if report.passed(rules.L1) and report.passed(rules.L2):
        report.levels.append(rules.L3)
        unknown = [c for c in args.case or [] if c not in {f.get("name") for f in draft["fixtures"]}]
        if unknown:
            raise Stop("No test case named %s. They are: %s" % (", ".join(unknown), ", ".join(f["name"] for f in draft["fixtures"]) or "(none)"))
        compare.run_all((draft["manifest"] or {}).get("id"), draft["manifest"], draft["files"], draft["fixtures"], report,
                        python=args.python, only=set(args.case or []))
    if args.json:
        print(json.dumps(report.as_dict(), indent=2, default=str))
    else:
        print_report(out, report, verbose=args.verbose)
    return OK if report.passed() else CHECKS_FAILED


def _parse_value(text):
    try:
        return json.loads(text)
    except ValueError:
        return text


def _read_env_file(path):
    values = {}
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            if k.startswith("export "):
                k = k[len("export "):].strip()
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            values[k] = v
    return values


def secret_env_name(key):
    return "DATAFITCH_SECRET_" + re.sub(r"[^A-Za-z0-9]", "_", key).upper()


def cmd_run(args, out):
    folder = _folder(args)
    draft = _read(folder)
    m = draft["manifest"] or {}
    report = _local_checks(folder, draft, args.python)
    if not report.passed():
        print_report(out, report)
        raise Stop("Fix the checks above before running.", CHECKS_FAILED)
    py, pd = _python_check(args.python)

    aliases = [i.get("alias") for i in m.get("inputs") or [] if isinstance(i, dict)]
    inputs = {}
    for item in args.input or []:
        if "=" in item:
            alias, path = item.split("=", 1)
        elif len(aliases) == 1:
            alias, path = aliases[0], item
        else:
            raise Stop("Name the input: --input alias=file.csv (this plugin has %s)." % ", ".join(aliases))
        if alias not in aliases:
            raise Stop("'%s' is not an input of this plugin (it has %s)." % (alias, ", ".join(aliases)))
        try:
            with open(path, encoding="utf-8", newline="") as f:
                inputs[alias] = f.read()
        except OSError as e:
            raise Stop("Cannot read %s: %s" % (path, e)) from None

    settings = {}
    if args.config:
        try:
            with open(args.config, encoding="utf-8") as f:
                settings.update(json.load(f))
        except (OSError, ValueError) as e:
            raise Stop("Cannot read settings from %s: %s" % (args.config, e)) from None
    for item in args.set or []:
        if "=" not in item:
            raise Stop("--set takes key=value, not %r" % item)
        k, v = item.split("=", 1)
        settings[k.strip()] = _parse_value(v)

    # Secrets: from the environment or an env file, never from a command-line argument.
    env_values = dict(os.environ)
    env_file = args.env_file or (os.path.join(folder, ".env") if os.path.isfile(os.path.join(folder, ".env")) else None)
    if env_file:
        try:
            env_values.update(_read_env_file(env_file))
        except OSError as e:
            raise Stop("Cannot read %s: %s" % (env_file, e)) from None
        out.dim("Secrets and variables may come from %s" % _shown(env_file))
    for f in m.get("config") or []:
        if isinstance(f, dict) and f.get("type") == "secret":
            value = env_values.get(secret_env_name(f["key"]))
            if value:
                settings[f["key"]] = value

    variables = {}
    if args.variables:
        try:
            with open(args.variables, encoding="utf-8") as f:
                variables = json.load(f)
        except (OSError, ValueError) as e:
            raise Stop("Cannot read variables from %s: %s" % (args.variables, e)) from None

    out_csv = os.path.abspath(args.output) if args.output else None
    if out_csv:
        os.makedirs(os.path.dirname(out_csv), exist_ok=True)
    context = {"testRun": bool(args.test_run), "previewMode": False, "variables": variables}
    out.dim("Running with Python %s, pandas %s; ctx.test_run is %s" % (py, pd, bool(args.test_run)))
    result = runner.run(m, draft["files"], settings, inputs, execution_context=context, python=args.python, full_output_path=out_csv)
    logs = "\n".join(result.logs).strip()
    if logs:
        print(out.paint("log:", "2"))
        for line in logs.splitlines():
            print("  " + line)
    if not result.success:
        out.bad("The run failed: %s" % compare.last_line(((result.error or "") + "\n" + logs).strip()))
        return CHECKS_FAILED
    if result.no_result:
        out.warn("The run returned nothing.")
        return OK
    if result.outputs is not None:
        main = manifest.main_output(m, manifest.declared_outputs(m, runner.with_defaults(m, settings)))
        return _print_outputs(out, result, main["name"] if main else None, args.rows, out_csv)
    print()
    print_table(result.columns, result.rows or [], result.total_rows, limit=args.rows)
    if out_csv:
        out.ok("\nWrote all %d rows to %s" % (result.total_rows, _shown(out_csv)))
    return OK


def _print_outputs(out, result, main, limit, out_csv):
    """A run of a plugin with several outputs: each output's rows under its label, main output first."""
    if not result.outputs:
        out.warn("The block has no outputs with these settings.")
        return OK
    stem, ext = os.path.splitext(out_csv) if out_csv else (None, None)
    for o in sorted(result.outputs, key=lambda o: o["name"] != main):
        title = o["label"] if o["label"] == o["name"] else "%s (%s)" % (o["label"], o["name"])
        print()
        print(out.paint("%s%s: %d row%s" % (title, ", main" if o["name"] == main else "", o["totalRows"], "" if o["totalRows"] == 1 else "s"), "1"))
        print_table(o["columns"], o["rows"] or [], o["totalRows"], limit=limit)
        if out_csv:
            path = out_csv if o["name"] == main else stem + "." + o["name"] + (ext or ".csv")
            out.ok("Wrote all %d rows to %s" % (o["totalRows"], _shown(path)))
    return OK


def cmd_bump(args, out):
    folder = _folder(args)
    path = os.path.join(folder, package.MANIFEST_FILE)
    if not os.path.isfile(path):
        raise Stop("%s has no plugin.yaml." % folder)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    found = re.search(r"^version:\s*['\"]?(\d+)\.(\d+)\.(\d+)(?:-[0-9A-Za-z.]+)?['\"]?\s*$", text, re.M)
    if not found:
        raise Stop("plugin.yaml has no plain `version: MAJOR.MINOR.PATCH` line to change.")
    major, minor, patch = (int(x) for x in found.groups())
    new = {"major": (major + 1, 0, 0), "minor": (major, minor + 1, 0), "patch": (major, minor, patch + 1)}[args.part]
    version = "%d.%d.%d" % new
    text = text[: found.start()] + "version: %s" % version + text[found.end():]
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    out.ok("version: %s" % version)
    changelog = os.path.join(folder, "CHANGELOG.md")
    if os.path.isfile(changelog):
        print("Add a '## %s' section to CHANGELOG.md; publish uses it as the version's notes." % version)
    return OK


# --------------------------------------------------------------------- server commands

def cmd_list(args, out):
    client, _ = _client(args)
    items = _api(client.list) or []
    if not items:
        print("No plugins in this key's namespace yet.")
    for p in items:
        state = "v" + p["latestVersion"] if p.get("latestVersion") else "draft"
        checks = {True: "checks pass", False: "checks fail"}.get(p.get("lastReportPassed"), "not checked")
        print("%-40s %-10s %-12s %s" % (p.get("pluginKey"), state, checks, p.get("name")))
    return OK


def cmd_pull(args, out):
    client, url = _client(args)
    folder = os.path.abspath(args.dir or args.key.split(".", 1)[-1])
    plugin = _api(client.by_key, args.key)
    if plugin is None:
        raise Stop("No plugin '%s' in this key's namespace. `datafitch plugin list` shows what is there." % args.key, SERVER)
    if os.path.isfile(os.path.join(folder, package.MANIFEST_FILE)) and not args.force:
        state = package.load_state(folder)
        local = _read(folder)
        if not state or package.fingerprint(local) != state.get("fingerprint"):
            raise Stop("%s has changes that are not on the server. Push them first, or pull with --force to replace them." % _shown(folder))
    draft = package.draft_of(plugin)
    try:
        package.write(folder, draft)
    except package.PackageError as e:
        raise Stop(str(e)) from None
    local = _read(folder)
    package.save_state(folder, url, plugin, local)
    extra = sorted(set(local["files"]) - set(draft["files"]))
    out.ok("Pulled %s into %s." % (args.key, _shown(folder)))
    if extra:
        out.warn("These local files are not on the server and were left alone: %s" % ", ".join(extra))
    return OK


def cmd_status(args, out):
    folder = _folder(args)
    draft = _read(folder)
    state = package.load_state(folder)
    if not state:
        print("Not linked to a server plugin yet: `datafitch plugin push` creates it, or `pull` links an existing one.")
        return OK
    local_changed = package.fingerprint(draft) != state.get("fingerprint")
    print("Plugin:      %s" % state.get("pluginKey"))
    print("Server:      %s" % state.get("server"))
    print("This folder: %s" % ("changed since the last pull/push" if local_changed else "same as the last pull/push"))
    client, url = _client(args)
    if url != state.get("server"):
        out.warn("Your login points at %s, not the server this folder came from." % url)
        return OK
    remote = _api(client.get, state["pluginId"])
    server_changed = not _same_moment(remote.get("updateDate"), state.get("updateDate"))
    by = remote.get("updateBy") or "someone"
    where = "the command line" if remote.get("editedFrom") == "CLI" else "the browser"
    print("Its draft:   %s" % ("changed since (saved from %s by %s)" % (where, by) if server_changed else "same as the last pull/push"))
    if remote.get("latestVersion"):
        print("Published:   v%s" % remote["latestVersion"])
    return OK


def _same_moment(a, b):
    """Two updateDate strings, to the millisecond (the server compares the same way)."""
    def cut(s):
        if not s:
            return s
        s = str(s)
        if "." in s:
            head, frac = s.split(".", 1)
            return head + "." + (frac + "000")[:3]
        return s + ".000"
    return cut(a) == cut(b)


def cmd_push(args, out):
    folder = _folder(args)
    draft = _read(folder)
    m = draft["manifest"] or {}
    if not isinstance(m, dict) or not m.get("id"):
        raise Stop("plugin.yaml needs an id before it can be pushed.")
    local = _local_checks(folder, draft, None)
    if not local.passed(rules.L1):
        out.warn("plugin.yaml has problems; pushing the draft anyway so you can see it in the browser.")
    client, url = _client(args)
    state = package.load_state(folder)
    try:
        if _same_server(state, url) and state.get("pluginId"):
            plugin = _api(client.update, state["pluginId"], draft, state.get("updateDate"), force=args.force)
            action = "Updated"
        else:
            existing = _api(client.by_key, m["id"])
            if existing is not None and not args.force:
                raise Stop(
                    "%s already exists on %s, and this folder was not pulled from it. Pull it first to see what is there, "
                    "or push --force to replace it with this folder." % (m["id"], url)
                )
            if existing is not None:
                plugin = _api(client.update, existing["id"], draft, None, force=True)
                action = "Replaced"
            else:
                plugin = _api(client.create, draft)
                action = "Created"
    except ApiError as e:
        if e.status == 409:
            raise Stop(_conflict_message(e), CONFLICT) from None
        raise
    package.save_state(folder, url, plugin, draft)
    out.ok("%s %s on %s." % (action, plugin.get("pluginKey"), url))
    if args.skip_tests:
        return OK
    print("Running the checks on the server...")
    report = _api(client.test, plugin["id"])
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_report(out, report, verbose=args.verbose)
    return OK if not any(c["status"] == FAIL for c in report.get("checks") or []) else CHECKS_FAILED


def _changelog_section(folder, version):
    path = os.path.join(folder, "CHANGELOG.md")
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        text = f.read()
    found = re.search(r"^##\s*\[?v?%s\]?[^\n]*\n(.*?)(?=^##\s|\Z)" % re.escape(version), text, re.M | re.S)
    return found.group(1).strip() if found else None


def cmd_publish(args, out):
    folder = _folder(args)
    draft = _read(folder)
    state = package.load_state(folder)
    client, url = _client(args)
    if not _same_server(state, url):
        raise Stop("Push this folder to %s first: publish publishes the draft saved there." % url)
    if package.fingerprint(draft) != state.get("fingerprint"):
        raise Stop("This folder has changes the server does not have. Push first, so you publish what you tested.")
    remote = _api(client.get, state["pluginId"])
    if not _same_moment(remote.get("updateDate"), state.get("updateDate")):
        raise Stop("The draft on the server changed since your last push. Pull it and check it before publishing.", CONFLICT)
    version = (draft["manifest"] or {}).get("version")
    if args.changelog_file:
        with open(args.changelog_file, encoding="utf-8") as f:
            notes = f.read().strip()
    else:
        notes = args.message or _changelog_section(folder, version)
    if not notes:
        raise Stop("Say what changed: -m \"...\", --changelog-file, or a '## %s' section in CHANGELOG.md." % version)
    print("Publishing %s %s (the server runs every check again first)..." % (remote.get("pluginKey"), version))
    try:
        published = _api(client.publish, state["pluginId"], notes)
    except _ReportStop as e:
        print_report(out, e.report, verbose=args.verbose)
        raise
    out.ok("Published %s %s. Pipelines can pick it now." % (published.get("pluginKey"), published.get("version")))
    # Publishing saves the draft's last report, which moves its updateDate.
    refreshed = _api(client.get, state["pluginId"])
    package.save_state(folder, url, refreshed, draft)
    return OK


def cmd_versions(args, out):
    folder = _folder(args)
    state = package.load_state(folder)
    client, url = _client(args)
    if not _same_server(state, url):
        raise Stop("This folder is not linked to a plugin on %s. Pull or push it first." % url)
    for v in _api(client.versions, state["pluginId"]) or []:
        print("%-12s %-11s %s  %s" % (v.get("version"), v.get("state"), (v.get("publishDate") or "")[:16], v.get("publishedBy") or ""))
    return OK


# --------------------------------------------------------------------- parser

# --------------------------------------------------------------------- data commands

TERMINAL_BAD = ("FAILED", "DQ_FAILED", "REJECTED", "ERROR")


def _transfer(args):
    try:
        url, key, _ = credentials.resolve(args.profile)
    except credentials.CredentialsError as e:
        raise Stop(str(e)) from None
    return TransferClient(url, key), url


def _progress_printer():
    """A one-line progress meter on a terminal; nothing otherwise (the 'sent' line follows)."""
    if not sys.stdout.isatty():
        return None
    def show(name, sent, total):
        pct = 100.0 * sent / total if total else 100.0
        sys.stdout.write("\r  %-40s %6.1f%%  %s / %s" % (name[-40:], pct, _size(sent), _size(total)))
        if sent >= total:
            sys.stdout.write("\n")
        sys.stdout.flush()
    return show


def _size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0
    return str(n)


def _files_to_push(target, patterns, recursive):
    if os.path.isfile(target):
        return [(target, os.path.basename(target))]
    if not os.path.isdir(target):
        raise Stop("%s is neither a file nor a folder." % target)
    found = []
    for root, dirs, names in os.walk(target):
        dirs[:] = sorted(d for d in dirs if not sync.ignored(d)) if recursive else []
        for name in sorted(names):
            if sync.ignored(name) or not any(fnmatch.fnmatch(name, p) for p in patterns):
                continue
            full = os.path.join(root, name)
            if os.path.isfile(full) and not os.path.islink(full) and os.path.getsize(full) > 0:
                found.append((full, os.path.relpath(full, target).replace(os.sep, "/")))
    return found


def _await_instance(client, instance_id, seconds, sleep=time.sleep):
    deadline = time.monotonic() + seconds
    latest = None
    while True:
        try:
            latest = client.instance(instance_id)
        except ApiError as e:
            if e.status not in (0, 404):
                raise
        if latest and latest.get("status") not in (None, "IN_PROGRESS"):
            return latest
        if time.monotonic() >= deadline:
            return latest
        sleep(2)


def cmd_data_push(args, out):
    client, url = _transfer(args)
    patterns = [p.strip() for p in (args.pattern or "*").split(",") if p.strip()]
    files = _files_to_push(args.target, patterns, args.recursive)
    if not files:
        raise Stop("No files to send in %s (pattern %s)." % (args.target, ",".join(patterns)))
    show = _progress_printer()
    pending = PendingUploads()
    failed = bad = 0
    for full, label in files:
        key = PendingUploads.key(url, args.stream, args.stream_id, full)
        earlier = pending.get(key) or {}
        digest = earlier.get("sha256") or sha256_file(full)
        if earlier.get("uploadId"):
            out.dim("%s: continuing the upload an earlier run started" % label)
        try:
            answer = client.upload_file(
                full, stream=args.stream, stream_id=args.stream_id, process_date=args.process_date, tag=args.tag,
                resume_upload_id=earlier.get("uploadId"), sha256=digest,
                on_started=lambda uid, k=key, d=digest: pending.put(k, uid, d),
                progress=(lambda s, t, n=label: show(n, s, t)) if show else None,
            ) or {}
        except ApiError as e:
            if e.status in RETRYABLE:
                # Kept: the same command continues from what the server holds.
                out.bad("%s: %s. Run the same command again to continue where it stopped." % (label, e))
            else:
                pending.drop(key)
                if e.status in (401, 403):
                    raise Stop("%s: %s (HTTP %d). The key needs the streams:write scope." % (label, e, e.status), SERVER) from None
                out.bad("%s: %s (HTTP %d)" % (label, e, e.status))
            failed += 1
            continue
        pending.drop(key)
        instance_id = answer.get("instanceId")
        status = (answer.get("instance") or {}).get("status") or answer.get("status")
        if args.wait and instance_id:
            final = _await_instance(client, instance_id, args.wait) or {}
            status = final.get("status") or status
            if status in TERMINAL_BAD:
                bad += 1
                out.bad("%s -> instance %s: %s" % (label, instance_id, status))
                continue
        out.ok("sent %s (%s) -> instance %s%s" % (label, _size(os.path.getsize(full)), instance_id or "?", " [%s]" % status if status else ""))
    print("%d sent, %d failed%s." % (len(files) - failed, failed, ", %d did not load" % bad if bad else ""))
    if failed:
        return SERVER
    return CHECKS_FAILED if bad else OK


def cmd_data_sync(args, out):
    client, url = _transfer(args)
    show = _progress_printer()
    patterns = [p.strip() for p in (args.pattern or "*").split(",") if p.strip()]
    try:
        engine = sync.SyncEngine(
            args.dir, args.stream, client, patterns=patterns, recursive=args.recursive, process_date=args.process_date,
            tag=args.tag, reset=args.reset, log=lambda m: (out.bad if m.startswith("!") else out.ok)(m), stream_id=args.stream_id,
            progress=show,
        )
    except sync.SyncError as e:
        raise Stop(str(e)) from None

    def once():
        try:
            return engine.run_once(settle=args.settle)
        except ApiError as e:
            raise Stop("%s (HTTP %d). The key needs the streams:write scope." % (e, e.status), SERVER) from None

    if not args.watch:
        result = once()
        print("%d sent, %d failed, %d unchanged%s." % (
            len(result["sent"]), len(result["failed"]), result["unchanged"],
            ", %d still being written (run again)" % len(result["pending"]) if result["pending"] else ""))
        return SERVER if result["failed"] else OK
    out.dim("Watching %s every %ds -> stream '%s'. Ctrl-C to stop." % (engine.folder, args.interval, args.stream))
    while True:
        result = engine.step()
        if result["sent"] or result["failed"]:
            print("%s  %d sent, %d failed" % (time.strftime("%H:%M:%S"), len(result["sent"]), len(result["failed"])))
        time.sleep(args.interval)


# --------------------------------------------------------------------- agent commands

def _agent_api(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except agent.AgentError as e:
        raise Stop(str(e)) from None
    except sync.SyncError as e:
        raise Stop(str(e)) from None
    except ApiError as e:
        raise Stop("%s%s" % (e, "" if e.status == 0 else " (HTTP %d)" % e.status), SERVER) from None


def cmd_agent_register(args, out):
    try:
        url, key, _ = credentials.resolve(args.profile)
    except credentials.CredentialsError as e:
        raise Stop(str(e)) from None
    folders = [_agent_api(agent.parse_folder, spec, not args.no_recursive) for spec in args.folder or []]
    data = _agent_api(agent.register, url, key, args.name, folders, args.interval)
    out.ok("Registered agent '%s' (%s) with %s." % (data["name"], data["agentId"], data["server"]))
    out.dim("Its own key is saved in %s (readable by you only); your login's key is not used by the agent." % agent.config_path())
    for f in folders:
        print("  %-16s %s -> %s%s" % (f["name"], f["path"], f["stream"], " (%s)" % f["pattern"] if f.get("pattern") else ""))
    print("Start it with `datafitch agent run`, or keep it running with `datafitch agent install-service`.")
    return OK


def cmd_agent_run(args, out):
    config = _agent_api(agent.load_config)
    if not config.get("folders"):
        raise Stop("The agent has no folders. Add one with `datafitch agent folders add NAME=PATH:STREAM`.")
    if args.interval:
        config["intervalSeconds"] = args.interval

    def log(message):
        print("%s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), message), flush=True)

    runner_ = agent.Agent(config, log=log)
    log("agent '%s' (%s) connected to %s; %d folder(s), sync every %ds" % (
        config.get("name"), config["agentId"], config["server"], len(config["folders"]), runner_.interval))
    reason = runner_.run(max_cycles=1 if args.once else None)
    if reason:
        log("stopped: %s" % reason)
        return SERVER if "refused" in reason or "does not know" in reason else OK
    return OK


def cmd_agent_status(args, out):
    config = _agent_api(agent.load_config)
    print("Agent:      %s (%s)" % (config.get("name"), config.get("agentId")))
    print("Server:     %s" % config.get("server"))
    print("Config:     %s" % agent.config_path())
    print("Interval:   %ss" % config.get("intervalSeconds", agent.DEFAULT_INTERVAL))
    print("Folders:")
    for f in config.get("folders") or []:
        sent = failed = 0
        path = agent.manifest_path(f["name"])
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                files = (json.load(fh).get("files") or {}).values()
            sent = sum(1 for e in files if e.get("status") == "COMPLETE")
            failed = sum(1 for e in files if e.get("status") == "FAILED")
        state = "" if os.path.isdir(f["path"]) else "  (folder missing)"
        print("  %-16s %s -> %s%s  sent %d, failed %d%s" % (
            f["name"], f["path"], f["stream"], " (%s)" % f["pattern"] if f.get("pattern") else "", sent, failed, state))
    kind, path, _, _ = agent.service_definition()
    if path:
        print("Service:    %s (%s)" % (path, "installed" if os.path.isfile(path) else "not installed"))
    return OK


def cmd_agent_folders_add(args, out):
    config = _agent_api(agent.load_config)
    folder = _agent_api(agent.parse_folder, args.spec, not args.no_recursive)
    if any(f["name"] == folder["name"] for f in config["folders"]):
        raise Stop("There is already a folder named '%s'. Remove it first." % folder["name"])
    config["folders"].append(folder)
    agent.save_config(config)
    out.ok("Added %s: %s -> %s. A running agent picks it up when restarted." % (folder["name"], folder["path"], folder["stream"]))
    return OK


def cmd_agent_folders_remove(args, out):
    config = _agent_api(agent.load_config)
    kept = [f for f in config["folders"] if f["name"] != args.name]
    if len(kept) == len(config["folders"]):
        raise Stop("No folder named '%s'." % args.name)
    config["folders"] = kept
    agent.save_config(config)
    path = agent.manifest_path(args.name)
    if os.path.isfile(path):
        os.remove(path)
    out.ok("Removed %s. A running agent stops syncing it when restarted." % args.name)
    return OK


def cmd_agent_install_service(args, out):
    _agent_api(agent.load_config)
    kind, path, content, start = agent.service_definition()
    if kind == "schtasks" or args.print:
        print(content)
        if kind == "schtasks":
            out.dim("Run the command above in a Command Prompt to start the agent at every logon.")
        return OK
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    out.ok("Wrote %s." % path)
    print("Start it now and at every login with:\n  %s" % start)
    return OK


DOCS = "https://github.com/datafitchorg/datafitch-cli#documentation"

GET_STARTED = """\
get started (no login needed):
  datafitch plugin templates                     list the starting points
  datafitch plugin init my-plugin --id acme.my-plugin --template row-transform
  cd my-plugin
  datafitch plugin test                          run every check and test case
  datafitch plugin run --input rows=data.csv     try it on your own data

send it to DataFitch (needs an API key from Settings > API Keys):
  datafitch login
  datafitch plugin push                          save as a draft; the server runs the checks
  datafitch plugin publish                       release the version in plugin.yaml

more help:
  datafitch plugin <command> -h                  every option of a command
  walkthrough   https://github.com/datafitchorg/datafitch-cli/blob/main/docs/walkthrough.md
  examples      https://github.com/datafitchorg/datafitch-cli/tree/main/examples
  docs          %s

send files (needs a key with streams:write):
  datafitch data push sales.csv --stream "Sales Feed"
  datafitch data sync ./exports --stream "Sales Feed" --watch
  datafitch agent register --name my-laptop --folder "sales=~/Sales:Sales Feed"

upgrade:  pipx upgrade datafitch-cli     (or: python -m pip install -U datafitch-cli)
""" % DOCS

PLUGIN_HELP = """\
a plugin folder:
  plugin.yaml            inputs, settings and output columns
  src/main.py            run(inputs, config, ctx) -> DataFrame
  src/*.py, src/<pkg>/   more modules and packages: import them by their path from src/
  tests/fixtures/<case>/ inputs/<alias>.csv, config.json, expected.csv, case.yaml
                         (several outputs: expected/<output>.csv for each)
  README.md, CHANGELOG.md

typical loop:
  datafitch plugin test          after every change
  datafitch plugin bump minor    before the next version (patch, minor or major)
  datafitch plugin push          then: datafitch plugin publish

walkthrough: https://github.com/datafitchorg/datafitch-cli/blob/main/docs/walkthrough.md
"""


DATA_HELP = """\
examples:
  datafitch data push sales.csv --stream "Sales Feed" --wait 120
  datafitch data push ./exports --stream "Sales Feed" --pattern "*.csv,*.xlsx" -r
  datafitch data sync ./exports --stream "Sales Feed"            only new and changed files
  datafitch data sync ./exports --stream "Sales Feed" --watch    keep sending as files arrive

Large files are sent in chunks and resume where they stopped. `sync` remembers what it sent in
.datafitch-sync.json in the folder. Docs: https://github.com/datafitchorg/datafitch-cli/blob/main/docs/data-sync.md
"""

AGENT_HELP = """\
set up once:
  datafitch login                                     a key with streams:write
  datafitch agent register --name finance-laptop --folder "sales=~/Sales:Sales Feed:*.csv"
  datafitch agent install-service                     start at login (or: datafitch agent run)

The agent connects out only, sends just the folders listed in its config, and uses its own key,
which DataFitch revokes when the agent is disabled. Docs: https://github.com/datafitchorg/datafitch-cli/blob/main/docs/agent.md
"""


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--profile", help="saved login to use (default: $DF_PROFILE or 'default')")
    common.add_argument("--no-color", action="store_true", help="plain output (also: NO_COLOR=1)")

    p = argparse.ArgumentParser(
        prog="datafitch",
        description="Write, test and publish DataFitch plugins from your own editor, and send files to DataFitch streams.",
        epilog=GET_STARTED,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--version", action="version", version="datafitch-cli %s (plugin rules v%s)" % (__version__, rules.RULES_VERSION))
    sub = p.add_subparsers(dest="command", metavar="<command>")

    s = sub.add_parser("login", parents=[common], help="save the DataFitch address and an API key")
    s.add_argument("--url", help="the DataFitch address (default %s)" % credentials.DEFAULT_URL)
    s.set_defaults(fn=cmd_login)
    s = sub.add_parser("logout", parents=[common], help="forget a saved login")
    s.set_defaults(fn=cmd_logout)
    s = sub.add_parser("whoami", parents=[common], help="who the API key acts as, and in which namespace")
    s.set_defaults(fn=cmd_whoami)
    s = sub.add_parser("profiles", parents=[common], help="list saved logins")
    s.set_defaults(fn=cmd_profiles)

    plugin = sub.add_parser("plugin", help="work on a plugin (run `datafitch plugin -h`)",
                            description="Create, test, run and publish a plugin.", epilog=PLUGIN_HELP,
                            formatter_class=argparse.RawDescriptionHelpFormatter)
    ps = plugin.add_subparsers(dest="plugin_command", metavar="<plugin command>")

    s = ps.add_parser("templates", parents=[common], help="list the templates init can start from")
    s.set_defaults(fn=cmd_templates)

    s = ps.add_parser("init", parents=[common], help="create a plugin folder from a template")
    s.add_argument("dir", help="folder to create")
    s.add_argument("--id", required=True, help="<publisher>.<name>, e.g. acme.currency-normalize")
    s.add_argument("--name", help="display name (default: from the id)")
    s.add_argument("--template", default="blank", help="blank, row-transform, enrich-api or route-by-value (default: blank); see `datafitch plugin templates`")
    s.set_defaults(fn=cmd_init)

    def local(parser):
        parser.add_argument("dir", nargs="?", help="plugin folder (default: the current folder)")
        parser.add_argument("--python", help="Python to run the plugin with; needs pandas (default: this one)")

    s = ps.add_parser("validate", parents=[common], help="check plugin.yaml and the code, without running it")
    local(s)
    s.add_argument("--json", action="store_true", help="print the report as JSON")
    s.add_argument("-v", "--verbose", action="store_true", help="show passing checks too")
    s.set_defaults(fn=cmd_validate)

    s = ps.add_parser("test", parents=[common], help="run every check and test case on this machine")
    local(s)
    s.add_argument("--case", action="append", metavar="NAME", help="run only this test case (repeatable)")
    s.add_argument("--publish-checks", action="store_true", help="also apply the rules publishing adds (at least one test, a README)")
    s.add_argument("--json", action="store_true", help="print the report as JSON")
    s.add_argument("-v", "--verbose", action="store_true", help="show passing checks and each case's output")
    s.set_defaults(fn=cmd_test)

    s = ps.add_parser("run", parents=[common], help="run the plugin once on your own CSV files")
    local(s)
    s.add_argument("--input", "-i", action="append", metavar="ALIAS=FILE.csv", help="an input's rows (repeatable)")
    s.add_argument("--config", "-c", metavar="FILE.json", help="settings as a JSON object")
    s.add_argument("--set", "-s", action="append", metavar="KEY=VALUE", help="one setting (repeatable; JSON values allowed)")
    s.add_argument("--variables", metavar="FILE.json", help="pipeline variables, for ctx.variable()")
    s.add_argument("--env-file", metavar="FILE", help="where DATAFITCH_SECRET_<KEY> values are (default: .env if present)")
    s.add_argument("--output", "-o", metavar="FILE.csv", help="write every row of the result here")
    s.add_argument("--rows", type=int, default=20, help="rows to print (default 20)")
    s.add_argument("--test-run", action="store_true", help="run with ctx.test_run True, as tests do")
    s.set_defaults(fn=cmd_run)

    s = ps.add_parser("bump", parents=[common], help="raise the version in plugin.yaml")
    s.add_argument("part", choices=["patch", "minor", "major"])
    s.add_argument("dir", nargs="?", help="plugin folder (default: the current folder)")
    s.set_defaults(fn=cmd_bump)

    s = ps.add_parser("list", parents=[common], help="the plugins in your key's namespace")
    s.set_defaults(fn=cmd_list)

    s = ps.add_parser("pull", parents=[common], help="download a plugin into a folder")
    s.add_argument("key", help="the plugin's id, e.g. acme.currency-normalize")
    s.add_argument("dir", nargs="?", help="folder (default: the part of the id after the dot)")
    s.add_argument("--force", action="store_true", help="replace local changes that were never pushed")
    s.set_defaults(fn=cmd_pull)

    s = ps.add_parser("status", parents=[common], help="has the folder or the server changed since the last sync?")
    s.add_argument("dir", nargs="?", help="plugin folder (default: the current folder)")
    s.set_defaults(fn=cmd_status)

    s = ps.add_parser("push", parents=[common], help="save the folder as the server's draft, then run the checks there")
    s.add_argument("dir", nargs="?", help="plugin folder (default: the current folder)")
    s.add_argument("--force", action="store_true", help="overwrite the server's draft even if it changed since your last pull or push")
    s.add_argument("--skip-tests", action="store_true", help="save only; do not run the checks on the server")
    s.add_argument("--json", action="store_true", help="print the server's report as JSON")
    s.add_argument("-v", "--verbose", action="store_true", help="show passing checks too")
    s.set_defaults(fn=cmd_push)

    s = ps.add_parser("publish", parents=[common], help="publish the pushed draft as the version in plugin.yaml")
    s.add_argument("dir", nargs="?", help="plugin folder (default: the current folder)")
    s.add_argument("-m", "--message", help="what changed in this version")
    s.add_argument("--changelog-file", metavar="FILE", help="read what changed from a file")
    s.add_argument("-v", "--verbose", action="store_true", help="show passing checks too")
    s.set_defaults(fn=cmd_publish)

    s = ps.add_parser("versions", parents=[common], help="the published versions of this plugin")
    s.add_argument("dir", nargs="?", help="plugin folder (default: the current folder)")
    s.set_defaults(fn=cmd_versions)

    data = sub.add_parser("data", help="send files to a DataFitch stream (run `datafitch data -h`)",
                          description="Send files from this machine to a DataFitch stream. Needs a key with streams:write.",
                          epilog=DATA_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    ds = data.add_subparsers(dest="data_command", metavar="<data command>")

    def data_common(parser):
        parser.add_argument("--stream", help="the stream's name")
        parser.add_argument("--stream-id", help="the stream's id (instead of --stream)")
        parser.add_argument("--pattern", help="file name glob(s), comma separated (default: every file)")
        parser.add_argument("--recursive", "-r", action="store_true", help="include subfolders")
        parser.add_argument("--process-date", metavar="YYYY-MM-DD", help="the deliveries' process date (default: the stream's date parser, else today)")
        parser.add_argument("--tag", help="instance tag for the deliveries")

    s = ds.add_parser("push", parents=[common], help="send a file, or every file in a folder, once")
    s.add_argument("target", help="a file or a folder")
    data_common(s)
    s.add_argument("--wait", type=int, metavar="SECONDS", help="wait for each delivery to finish loading and report its status")
    s.set_defaults(fn=cmd_data_push)

    s = ds.add_parser("sync", parents=[common], help="send a folder's new and changed files; remembers what was sent")
    s.add_argument("dir", help="the folder")
    data_common(s)
    s.add_argument("--watch", action="store_true", help="keep running and send files as they appear")
    s.add_argument("--interval", type=int, default=30, metavar="SECONDS", help="with --watch: how often to look (default 30)")
    s.add_argument("--settle", type=float, default=2.0, metavar="SECONDS",
                   help="a file is sent once its size and time hold still this long (default 2)")
    s.add_argument("--reset", action="store_true", help="forget what was sent (every file is sent again)")
    s.set_defaults(fn=cmd_data_sync)

    ag = sub.add_parser("agent", help="this machine's folders as DataFitch sources (run `datafitch agent -h`)",
                        description="The local agent: sends files from folders on this machine to DataFitch streams. "
                                    "It only connects out; the server can ask it to sync, never to read a path.",
                        epilog=AGENT_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    ags = ag.add_subparsers(dest="agent_command", metavar="<agent command>")

    s = ags.add_parser("register", parents=[common], help="register this machine (uses your login's key once)")
    s.add_argument("--name", required=True, help="what DataFitch calls this agent, e.g. finance-laptop")
    s.add_argument("--folder", action="append", metavar="NAME=PATH:STREAM[:PATTERN]", help="a folder to expose (repeatable)")
    s.add_argument("--no-recursive", action="store_true", help="do not include subfolders")
    s.add_argument("--interval", type=int, default=agent.DEFAULT_INTERVAL, metavar="SECONDS", help="how often to sync (default 60)")
    s.set_defaults(fn=cmd_agent_register)

    s = ags.add_parser("run", parents=[common], help="run the agent in the foreground")
    s.add_argument("--interval", type=int, metavar="SECONDS", help="override the sync interval")
    s.add_argument("--once", action="store_true", help="sync once, send one heartbeat, then exit")
    s.set_defaults(fn=cmd_agent_run)

    s = ags.add_parser("status", parents=[common], help="the agent's folders and what has been sent")
    s.set_defaults(fn=cmd_agent_status)

    fo = ags.add_parser("folders", help="add or remove a folder")
    fos = fo.add_subparsers(dest="folders_command", metavar="<add|remove>")
    s = fos.add_parser("add", parents=[common], help="expose another folder")
    s.add_argument("spec", metavar="NAME=PATH:STREAM[:PATTERN]")
    s.add_argument("--no-recursive", action="store_true", help="do not include subfolders")
    s.set_defaults(fn=cmd_agent_folders_add)
    s = fos.add_parser("remove", parents=[common], help="stop exposing a folder")
    s.add_argument("name")
    s.set_defaults(fn=cmd_agent_folders_remove)

    s = ags.add_parser("install-service", parents=[common], help="keep the agent running: launchd (macOS), systemd (Linux), Task Scheduler (Windows)")
    s.add_argument("--print", action="store_true", help="only print the service definition")
    s.set_defaults(fn=cmd_agent_install_service)

    return p, {"plugin": plugin, "data": data, "agent": ag, "folders": fo}


def main(argv=None):
    parser, groups = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "fn", None):
        group = "folders" if getattr(args, "agent_command", None) == "folders" else args.command
        groups.get(group, parser).print_help()
        return USAGE
    out = Out(_use_color(args))
    try:
        return args.fn(args, out)
    except _ReportStop as e:
        out.bad(str(e))
        return e.code
    except Stop as e:
        out.bad(str(e))
        return e.code
    except credentials.CredentialsError as e:
        out.bad(str(e))
        return USAGE
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())

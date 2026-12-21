"""
L2 static checks for a Python plugin. Reads a JSON request on argv[1] and prints a JSON list of
findings: {"id", "status": "PASS"|"FAIL"|"WARN", "message", "file", "line"}.

Request: {"files": {path: source}, "entryFile": "src/main.py", "entryFunction": "run",
          "allowedModules": [...]}

This is a guardrail for code that runs in the author's own namespace, not a sandbox: it stops the
obvious ways out (shelling out, raw sockets, eval, reading the host's files) so the gap is closed
deliberately rather than by accident. Isolation comes from the plugin runner.
"""
import ast
import json
import re
import sys

BANNED_CALLS = {
    "eval": "eval runs arbitrary text as code",
    "exec": "exec runs arbitrary text as code",
    "compile": "compile builds code at run time",
    "__import__": "imports must be written as import statements",
    "open": "plugins read their inputs, not files on the host; use ctx for anything else",
    "globals": "globals exposes the harness",
    "vars": "vars exposes the harness",
    "breakpoint": "a breakpoint would hang the run",
    "input": "there is no one to answer input()",
}
BANNED_ATTRS = {
    "__subclasses__", "__globals__", "__builtins__", "__code__", "__closure__",
    "__getattribute__", "__dict__", "__class__", "__bases__", "__mro__", "f_globals", "f_locals",
}


def finding(fid, status, message, file=None, line=None):
    out = {"id": fid, "status": status, "message": message}
    if file:
        out["file"] = file
    if line:
        out["line"] = line
    return out


IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def plugin_modules(entry_file, files):
    """{module name: path} of the plugin's importable modules.

    A file's name is its path from the entry file's folder: with the entry in src/, src/money.py is
    `money`, src/pricing/rules.py is `pricing.rules`, and src/pricing/ is the package `pricing`.
    A .py file outside that folder is importable by its file name alone. The platform's plugin
    harness (PluginHarness.pluginModules) and the datafitch CLI resolve names the same way.
    """
    entry_dir = entry_file[: entry_file.rfind("/") + 1] if "/" in entry_file else ""
    modules = {}
    for path in sorted(files):
        if not path.endswith(".py") or path == entry_file:
            continue
        rel = path[len(entry_dir):] if path.startswith(entry_dir) else path.rsplit("/", 1)[-1]
        parts = rel[:-3].split("/")
        if parts[-1] == "__init__":
            parts = parts[:-1]
        if not parts or not all(IDENTIFIER.match(p) for p in parts):
            continue
        modules[".".join(parts)] = path
        for i in range(1, len(parts)):
            modules.setdefault(".".join(parts[:i]), entry_dir + "/".join(parts[:i]) + "/")
    return modules


def lint(req):
    files = req.get("files") or {}
    entry_file = req.get("entryFile") or "src/main.py"
    entry_fn = req.get("entryFunction") or "run"
    allowed = set(req.get("allowedModules") or [])
    modules = plugin_modules(entry_file, files)
    local_modules = {name.split(".")[0] for name in modules}
    results = []
    failed = False

    for name, path in sorted(modules.items()):
        if "." not in name and (name in allowed or name == "datafitch_sdk"):
            results.append(finding(
                "imports", "FAIL",
                "%s has the same name as the '%s' module and would hide it. Rename it." % (path, name),
                path, None))
            failed = True

    for path, source in sorted(files.items()):
        if not path.endswith(".py"):
            continue
        try:
            tree = ast.parse(source or "", filename=path)
        except SyntaxError as e:
            results.append(finding("syntax", "FAIL", "%s: %s" % (type(e).__name__, e.msg), path, e.lineno))
            failed = True
            continue

        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                if isinstance(node, ast.ImportFrom) and node.level and node.level > 0:
                    continue  # relative import of the plugin's own module
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                for name in names:
                    top = name.split(".")[0]
                    if top in local_modules:
                        continue
                    if top not in allowed:
                        results.append(finding(
                            "imports", "FAIL",
                            "import of '%s' is not allowed. Allowed: %s." % (top, ", ".join(sorted(allowed))),
                            path, node.lineno))
                        failed = True
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in BANNED_CALLS:
                results.append(finding("calls", "FAIL",
                                       "%s() is not allowed: %s." % (node.func.id, BANNED_CALLS[node.func.id]),
                                       path, node.lineno))
                failed = True
            elif isinstance(node, ast.Attribute) and node.attr in BANNED_ATTRS:
                results.append(finding("attributes", "FAIL",
                                       "'%s' is not allowed: it reaches into the interpreter." % node.attr,
                                       path, node.lineno))
                failed = True
            elif isinstance(node, ast.Name) and node.id in ("__builtins__",):
                results.append(finding("attributes", "FAIL", "'__builtins__' is not allowed.", path, node.lineno))
                failed = True

    source = files.get(entry_file)
    if source is not None:
        try:
            tree = ast.parse(source, filename=entry_file)
            fns = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == entry_fn]
            if not fns:
                results.append(finding("entrypoint", "FAIL",
                                       "%s does not define a top-level function %s(inputs, config, ctx)." % (entry_file, entry_fn),
                                       entry_file))
                failed = True
            else:
                fn = fns[0]
                params = fn.args.args
                if len(params) < 3 and not fn.args.vararg:
                    results.append(finding("entrypoint", "FAIL",
                                           "%s() must take (inputs, config, ctx); it takes %d parameter(s)." % (entry_fn, len(params)),
                                           entry_file, fn.lineno))
                    failed = True
                else:
                    results.append(finding("entrypoint", "PASS", "%s(inputs, config, ctx) found." % entry_fn, entry_file, fn.lineno))
            top_level_effects = [n for n in tree.body
                                 if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)]
            if top_level_effects:
                results.append(finding("side-effects", "WARN",
                                       "Code at the top level of %s runs every time the plugin is loaded. Move it inside %s()." % (entry_file, entry_fn),
                                       entry_file, top_level_effects[0].lineno))
        except SyntaxError:
            pass

    if not failed:
        results.append(finding("static", "PASS", "Code parses and uses only allowed modules and calls."))
    return results


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as f:
        request = json.load(f)
    print(json.dumps(lint(request)))

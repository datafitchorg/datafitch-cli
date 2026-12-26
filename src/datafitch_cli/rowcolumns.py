"""
Output columns repeated for each row of a list setting (``forEach``), named by a pattern.

As the platform's RowColumnNames: ``{#}`` is the row's number from 1, ``{field}`` the row's value of
that field (its default when blank; several values joined with ``_``); a blank part goes with the
separator before it, or after it when it comes first; an empty name is ``<list key>_<#>``.
"""
import re
from decimal import Decimal

TOKEN = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*|#)\}")
ROW_NUMBER = "#"
_BLANK = "\x00"
_SEP = r"[_\-. ]*"


def fields(pattern):
    """The field keys a pattern uses, without #, in order."""
    out = []
    for m in TOKEN.finditer(pattern or ""):
        if m.group(1) != ROW_NUMBER and m.group(1) not in out:
            out.append(m.group(1))
    return out


def has_token(pattern):
    return bool(TOKEN.search(pattern or ""))


def text(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, tuple)):
        return "_".join(t for t in (text(x) for x in v) if t)
    if isinstance(v, float):
        d = Decimal(repr(v)).normalize()
        return format(d, "f")
    return str(v).strip()


def render(pattern, row, number, list_key):
    def part(m):
        value = str(number) if m.group(1) == ROW_NUMBER else text((row or {}).get(m.group(1)))
        return value if value else _BLANK

    s = TOKEN.sub(part, pattern or "")
    s = re.sub(_SEP + _BLANK, _BLANK, s)
    s = re.sub("^" + _BLANK + "+" + _SEP, "", s)
    s = s.replace(_BLANK, "").strip()
    return s if s else "%s_%d" % (list_key, number)


def rows(list_field, value):
    """The rows of a list setting, each with its fields' defaults where it leaves them blank."""
    if not isinstance(value, list):
        return []
    defaults = {f["key"]: f["default"] for f in (list_field or {}).get("fields") or []
                if isinstance(f, dict) and f.get("key") is not None and f.get("default") is not None}
    out = []
    for r in value:
        row = dict(defaults)
        if isinstance(r, dict):
            row.update({k: v for k, v in r.items() if v is not None and not (isinstance(v, str) and not v.strip())})
        out.append(row)
    return out


def expand(column, list_field, settings):
    """The columns one repeated column becomes on a block, in row order, marked with where each came from."""
    out = []
    for i, row in enumerate(rows(list_field, (settings or {}).get(column.get("forEach")))):
        one = {k: v for k, v in column.items() if k not in ("forEach", "name")}
        one["name"] = render(column.get("name"), row, i + 1, column.get("forEach"))
        one["_repeatOf"], one["_repeatList"], one["_repeatRow"] = column.get("name"), column.get("forEach"), i
        out.append(one)
    return out


def _schemas(outputs):
    if not isinstance(outputs, dict):
        return []
    return [outputs.get("schema")] + [p.get("schema") for p in outputs.get("ports") or [] if isinstance(p, dict)]


def by_row(named_manifest):
    """For ctx.row_columns: per list setting, one dict per row from each pattern to its name there."""
    out = {}
    for s in _schemas(named_manifest.get("outputs")):
        if not isinstance(s, dict):
            continue
        for c in (s.get("add") or []) + (s.get("columns") or []):
            if isinstance(c, dict) and c.get("_repeatList") is not None:
                per_row = out.setdefault(c["_repeatList"], [])
                while len(per_row) <= c["_repeatRow"]:
                    per_row.append({})
                per_row[c["_repeatRow"]][c["_repeatOf"]] = c["name"]
    return out


def clashes(manifest, settings):
    """Columns a block's settings would give the same name in one output, each said with where it comes from."""
    problems = []
    by_key = {f.get("key"): f for f in manifest.get("config") or [] if isinstance(f, dict)}
    for s in _schemas(manifest.get("outputs")):
        if not isinstance(s, dict):
            continue
        cols = s.get("add") if s.get("passthrough") else s.get("columns")
        cols = [c for c in cols or [] if isinstance(c, dict)]
        if not any(c.get("forEach") for c in cols):
            continue
        seen = {}
        for c in cols:
            if not c.get("forEach"):
                seen.setdefault(str(c.get("name") or "").lower(), "the column %s" % c.get("name"))
                continue
            lf = by_key.get(c["forEach"])
            label = (lf or {}).get("label") or c["forEach"]
            for i, row in enumerate(rows(lf, (settings or {}).get(c["forEach"]))):
                name = render(c.get("name"), row, i + 1, c["forEach"])
                where = "'%s' row %d" % (label, i + 1)
                before = seen.setdefault(name.lower(), where)
                if before != where:
                    problems.append("%s and %s both name the output column '%s'. Change one so each column has its own name." % (before, where, name))
    return problems

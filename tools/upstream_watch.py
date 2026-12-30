#!/usr/bin/env python3
"""Upstream watch: a weekly, model-free inventory of SolidCraft (issue #90).

(1) New releases of tangency-labs/solidcraft since the last run (release notes go into the report).
(2) Command difference: `list_commands` of the installed CLI against the latest stable and the latest pre-release
    (downloaded once into build/canary/<version>/, SHA256 checked by tools/sc_canary.py): new, removed and changed
    commands, and commands that went from "planned" to available. For listed commands: whether mechvane/ or plugins/ mentions them.
    For changed commands used in mechvane/ or plugins/: parameter-level diff (added, removed, required, type, default) via
    `engine.describe` schemas (falling back to the `params` summary string when no schema is present).
(3) Watched upstream issues (tools/upstream_watched.json): reports the ones that are closed, with the place in the
    repository to update.
(4) Optional canary run (`--canary`): runs `tests/reference/check.py` and `tests/reference/check_design_rules.py`
    against the latest stable CLI in `build/canary/` (under `tools/heavy_lock.py`, skipped during the night window
    00:00–07:00 Europe/Zurich) and writes the result into the report.

(5) SolidCraft Workshop: new and removed plugins in the public index (issue #480). Its texts are foreign data: cleaned,
    shortened and shown in code spans.

Output: docs/upstream/YYYY-MM-DD.md (public: Workshop counts only), build/upstream/workshop-YYYY-MM-DD.md (plugin
details, private) and one short ntfy message. State: build/upstream/state.json.
  tools/upstream_watch.py [--no-download] [--no-ntfy] [--dry-run] [--canary] [--offline OLD.json NEW.json]
  tools/upstream_watch.py --workshop WORD [WORD ...]   (search the plugins; check this before building a new tool)
--offline compares two saved command lists (fixtures or snapshots) and prints the report, nothing else (used by the tests).
Exit code 0 also when there is news; != 0 only for tool errors.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

STATE_DIR = ROOT / "build" / "upstream"
STATE = STATE_DIR / "state.json"
WATCHED = ROOT / "tools" / "upstream_watched.json"
OUT_DIR = ROOT / "docs" / "upstream"
GH_API = "https://api.github.com/repos/tangency-labs/solidcraft"
WORKSHOP_URL = "https://workshop.solidcraft.io/api/index.json"
WORKSHOP_FORMAT = "solidcraft-workshop-index/1"
WORKSHOP_MAX_BYTES = 8 * 1024 * 1024  # about 1.2 MB on 2026-12-24
WORKSHOP_TIMEOUT = 30  # seconds for the whole request, headers included
WORKSHOP_LIST_LIMIT = 40
CANARY_SUITES = (
    "tests/reference/check.py",
    "tests/reference/check_design_rules.py",
)
CANARY_NIGHT_START = 0  # inclusive, Europe/Zurich
CANARY_NIGHT_END = 7    # exclusive, Europe/Zurich (night queue runs 00:30–06:30, upstream timer 06:20)


# ------------------------------------------------------------------------------------------ pure functions

def _extract_enum(node: dict) -> list | None:
    """Return explicit enum/oneOf-const values from a JSON Schema node if present."""
    if not isinstance(node, dict):
        return None
    if isinstance(node.get("enum"), list) and node["enum"]:
        return node["enum"]
    if isinstance(node.get("oneOf"), list) and node["oneOf"]:
        vals = []
        for branch in node["oneOf"]:
            if not isinstance(branch, dict):
                return None
            if "const" in branch:
                vals.append(branch["const"])
            elif isinstance(branch.get("enum"), list):
                vals.extend(branch["enum"])
            else:
                return None
        if vals:
            return vals
    return None


def _unwrap_nullable(node: dict) -> dict:
    """Unwrap single-branch nullable `anyOf`/`oneOf` wrappers."""
    if not isinstance(node, dict):
        return node
    for key in ("anyOf", "oneOf"):
        if isinstance(node.get(key), list):
            non_null = [b for b in node[key] if isinstance(b, dict) and b.get("type") != "null"]
            if len(non_null) == 1:
                return non_null[0]
    return node


def _fmt_enum_val(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def _schema_type_str(node: dict, defs: dict, _seen: frozenset[str] = frozenset()) -> str:
    """Summarize a JSON Schema property node into a stable, readable type string."""
    if not isinstance(node, dict):
        return "any"
    enums = _extract_enum(node)
    if enums is not None:
        return "enum(" + "|".join(_fmt_enum_val(v) for v in enums) + ")"
    if "const" in node:
        return f"const({json.dumps(node['const'], ensure_ascii=False)})"
    if "$ref" in node:
        ref_name = node["$ref"].split("/")[-1]
        if ref_name in defs and ref_name not in _seen:
            target = defs[ref_name]
            tenums = _extract_enum(target)
            if tenums is not None:
                return "enum(" + "|".join(_fmt_enum_val(v) for v in tenums) + ")"
        return ref_name
    for key in ("anyOf", "oneOf"):
        if isinstance(node.get(key), list):
            non_null = [b for b in node[key] if isinstance(b, dict) and b.get("type") != "null"]
            if len(non_null) == 1:
                return _schema_type_str(non_null[0], defs, _seen)
            if non_null:
                parts = list(dict.fromkeys(_schema_type_str(b, defs, _seen) for b in non_null))
                return " | ".join(parts)
    t = node.get("type")
    if isinstance(t, list):
        non_null = [x for x in t if x != "null"]
        t = non_null[0] if len(non_null) == 1 else (non_null or None)
    if t == "array":
        items = node.get("items")
        if isinstance(items, dict):
            return f"array<{_schema_type_str(items, defs, _seen)}>"
        return "array"
    if isinstance(t, list):
        return " | ".join("bool" if x == "boolean" else str(x) for x in t)
    if isinstance(t, str):
        return "bool" if t == "boolean" else t
    return "any"


def _collect_enum_strings(node: dict, defs: dict, _seen: frozenset[str] = frozenset()) -> list[str]:
    """Collect string/scalar enum values from a schema node (including `$ref` and `anyOf`/`oneOf` branches)."""
    if not isinstance(node, dict):
        return []
    out: list[str] = []
    enums = _extract_enum(node)
    if enums:
        out.extend(_fmt_enum_val(v) for v in enums if v is not None)
    if "$ref" in node:
        ref_name = node["$ref"].split("/")[-1]
        if ref_name in defs and ref_name not in _seen:
            out.extend(_collect_enum_strings(defs[ref_name], defs, _seen | {ref_name}))
    for key in ("anyOf", "oneOf"):
        if isinstance(node.get(key), list):
            for branch in node[key]:
                if isinstance(branch, dict) and branch.get("type") != "null":
                    out.extend(_collect_enum_strings(branch, defs, _seen))
    return list(dict.fromkeys(out))


_NUM_UNIT_RE = re.compile(r"^([+-]?\d+(?:\.\d+)?)(\s*(?:mm|deg|°|s|%))?$", re.IGNORECASE)


def _normalize_number_str(num_s: str) -> str:
    """Normalize numeric literal strings: '1.0' -> '1', '0.50' -> '0.5', '-0.0' -> '0'."""
    s = num_s.strip()
    if s.startswith("+"):
        s = s[1:]
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    if s in ("-0", ""):
        return "0"
    return s


def _normalize_json_numbers(val):
    """Recursively convert integral floats (e.g. 1.0, -0.0) to ints for stable default strings."""
    if isinstance(val, bool) or val is None:
        return val
    if isinstance(val, float):
        if val == 0:
            return 0
        if val.is_integer() and abs(val) < 1e15:
            return int(val)
        return val
    if isinstance(val, list):
        return [_normalize_json_numbers(x) for x in val]
    if isinstance(val, dict):
        return {k: _normalize_json_numbers(v) for k, v in val.items()}
    return val


def _normalize_default_str(s: str | None) -> str | None:
    """Canonicalize a default string (lowercase, normalized numbers) to avoid false diffs."""
    if s is None:
        return None
    text = s.strip()
    if not text:
        return None
    low = text.lower()
    m = _NUM_UNIT_RE.match(low)
    if m:
        num = _normalize_number_str(m.group(1))
        unit = m.group(2)
        if unit:
            u = unit.strip()
            return f"{num} {u}" if unit[0].isspace() else f"{num}{u}"
        return num
    return low


def _format_default(val) -> str | None:
    if val is None:
        return None
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return _normalize_number_str(str(val))
    if isinstance(val, float):
        if val == 0:
            return "0"
        formatted = f"{val:.15g}"
        if "e" not in formatted.lower():
            return _normalize_number_str(formatted)
        return str(val).lower()
    if isinstance(val, str):
        return _normalize_default_str(val)
    return _normalize_default_str(json.dumps(_normalize_json_numbers(val), ensure_ascii=False, sort_keys=True))


def _extract_literal_default_from_desc(raw: str, enum_vals: list[str] | None = None) -> str | None:
    """Extract an unambiguous literal default value from prose (`Default: true`, `exact (the default)`, etc.)."""
    desc = " ".join((raw or "").split())
    if not desc:
        return None
    for ev in (enum_vals or ()):
        if re.search(
            rf"(?i)\b{re.escape(ev)}\s*\((?:the\s+)?default\b"
            rf"|\bdefault\s*(?::\s*|=\s*|\s+)[`\"']?{re.escape(ev)}[`\"']?(?=[\s.,;:\)]|$)",
            desc,
        ):
            return _normalize_default_str(ev)
    m = re.search(
        r"(?i)\bdefault\s*(?::\s*|=\s*|\s+)(?:`([^`\s]+)`|\"([^\"]+)\"|(true|false|-?\d+(?:\.\d+)?(?:\s*(?:mm|deg|°|s|%))?))(?=[\s.,;:\)]|$)",
        desc,
    )
    if m:
        return _normalize_default_str(m.group(1) or m.group(2) or m.group(3))
    m2 = re.search(r"(?i)(?:`([^`\s]+)`|\"([^\"]+)\")\s*\((?:the\s+)?default\b", desc)
    if m2:
        return _normalize_default_str(m2.group(1) or m2.group(2))
    return None


def _schema_default_str(pdef: dict, defs: dict) -> str | None:
    """Return a canonical default string from JSON Schema `default` or unambiguous literal description."""
    if not isinstance(pdef, dict):
        return None
    if "default" in pdef and pdef["default"] is not None:
        return _format_default(pdef["default"])
    enums = _collect_enum_strings(pdef, defs)
    descs: list[str] = []
    if pdef.get("description"):
        descs.append(pdef["description"])
    unwrapped = _unwrap_nullable(pdef)
    if isinstance(unwrapped, dict) and "$ref" in unwrapped:
        ref_name = unwrapped["$ref"].split("/")[-1]
        target = defs.get(ref_name)
        if isinstance(target, dict) and target.get("description"):
            descs.append(target["description"])
    for raw in descs:
        found = _extract_literal_default_from_desc(raw, enums)
        if found is not None:
            return found
    return None


def param_specs_from_schema(schema: dict) -> dict[str, dict]:
    """Extract {param_name: {required, type, default}} from an `engine.describe` JSON Schema."""
    if not isinstance(schema, dict):
        return {}
    defs = schema.get("$defs") or schema.get("definitions") or {}
    required = set(schema.get("required") or [])
    props = schema.get("properties") or {}
    out: dict[str, dict] = {}
    for pname, pdef in props.items():
        if not isinstance(pdef, dict):
            pdef = {}
        out[pname] = {
            "required": pname in required,
            "type": _schema_type_str(pdef, defs),
            "default": _schema_default_str(pdef, defs),
        }
    return out


def _split_top_level(text: str, seps: str, split_pipe_params: bool = False) -> list[str]:
    """Split `text` on top-level separator characters, ignoring brackets and quotes."""
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    in_q: str | None = None
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if in_q:
            buf.append(ch)
            if ch == in_q:
                in_q = None
            i += 1
            continue
        if ch in ('"', "`"):
            in_q = ch
            buf.append(ch)
            i += 1
            continue
        if ch in "([{":
            depth += 1
            buf.append(ch)
            i += 1
            continue
        if ch in ")]}":
            depth = max(0, depth - 1)
            buf.append(ch)
            i += 1
            continue
        if depth == 0 and ch in seps:
            parts.append("".join(buf).strip())
            buf = []
            i += 1
            continue
        if depth == 0 and split_pipe_params and ch == "|":
            ahead = text[i + 1:].lstrip()
            if re.match(r"^[a-z_][a-zA-Z0-9_]*(\?(?:[\s:,;(|=]|$)|\s*:)", ahead):
                parts.append("".join(buf).strip())
                buf = []
                i += 1
                continue
        buf.append(ch)
        i += 1
    if buf:
        parts.append("".join(buf).strip())
    return [p for p in parts if p]


def _extract_text_type(rhs: str) -> str | None:
    """Extract a concise type token/expression from the right-hand side of `name: type ...`."""
    s = rhs.strip()
    if not s:
        return None
    depth = 0
    in_q: str | None = None
    end = len(s)
    for i, ch in enumerate(s):
        if in_q:
            if ch == in_q:
                in_q = None
            continue
        if ch in ('"', "`"):
            in_q = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth = max(0, depth - 1)
        elif depth == 0 and ch in "(=":
            end = i
            break
    head = s[:end].strip().rstrip(".,;:")
    if not head or len(head) > 60:
        return None
    # Skip prose descriptions ("the series the thread is of", "where it goes")
    if " " in head and not any(c in head for c in "|[{"):
        return None
    if head == "boolean":
        return "bool"
    return head


def param_specs_from_text(text: str) -> dict[str, dict]:
    """Fallback parser for `list_commands` `params` summary strings (commands without JSON Schema or text fixtures)."""
    if not text or not isinstance(text, str):
        return {}
    # Drop return-value description after top-level `→`
    before_ret = _split_top_level(text, "→")
    body = before_ret[0].strip() if before_ret else ""
    if body.lower().startswith("planned:"):
        body = body[len("planned:"):].strip()
    if not body or body.lower() == "null":
        return {}

    specs: dict[str, dict] = {}
    for clause in _split_top_level(body, ";"):
        prose_seen = False
        for seg in _split_top_level(clause, ",", split_pipe_params=True):
            m = re.match(r"^([a-z_][a-zA-Z0-9_]*)(\?)?\s*(.*)$", seg, re.DOTALL)
            if not m:
                prose_seen = True
                continue
            name, opt, rest = m.group(1), m.group(2), m.group(3).strip()
            if rest and not rest.startswith((":", "=", "(")):
                prose_seen = True
                continue
            if not rest and not opt and prose_seen:
                continue
            req = not bool(opt)
            ptype: str | None = None
            pdef: str | None = None
            if rest.startswith(":"):
                rhs = rest[1:].strip()
                m_eq = re.match(r"^([^=(]+?)\s*=\s*([^\s(]+)", rhs)
                if m_eq:
                    ptype = _extract_text_type(m_eq.group(1))
                    pdef = _normalize_default_str(m_eq.group(2).strip().strip('"`'))
                else:
                    ptype = _extract_text_type(rhs)
                    choices = [c.strip().strip('"`') for c in ptype.split("|")] if (ptype and "|" in ptype) else []
                    pdef = _extract_literal_default_from_desc(rhs, choices)
            elif rest.startswith("="):
                pdef = _normalize_default_str(rest[1:].strip().split()[0].strip('"`'))
            elif rest.startswith("("):
                pdef = _extract_literal_default_from_desc(rest)
            specs[name] = {"required": req, "type": ptype, "default": pdef}
            if rest.startswith(":") and ". " in rest:
                prose_seen = True
    return specs


def _normalize_param_specs(raw) -> dict[str, dict] | None:
    """Normalize an explicit param-spec dict or list of parameter dicts into `{name: {required, type, default}}`."""
    if isinstance(raw, dict):
        out: dict[str, dict] = {}
        for pname, spec in raw.items():
            if not isinstance(spec, dict):
                continue
            ptype = spec.get("type", spec.get("typ"))
            if ptype == "boolean":
                ptype = "bool"
            pdef = spec.get("default", spec.get("vorgabe"))
            out[str(pname)] = {
                "required": bool(spec.get("required", spec.get("pflicht", False))),
                "type": str(ptype) if ptype is not None else None,
                "default": _format_default(pdef),
            }
        return out
    if isinstance(raw, list):
        out = {}
        for item in raw:
            if not isinstance(item, dict) or not item.get("name"):
                continue
            ptype = item.get("type", item.get("typ"))
            if ptype == "boolean":
                ptype = "bool"
            pdef = item.get("default", item.get("vorgabe"))
            out[str(item["name"])] = {
                "required": bool(item.get("required", item.get("pflicht", False))),
                "type": str(ptype) if ptype is not None else None,
                "default": _format_default(pdef),
            }
        return out
    return None


def _extract_structured_param_specs(cmd: dict) -> tuple[dict[str, dict] | None, str | None]:
    """Return `(param_specs, source)` if `cmd` already carries structured schema/parameter metadata."""
    if isinstance(cmd.get("param_specs"), dict):
        return _normalize_param_specs(cmd["param_specs"]), cmd.get("param_specs_source", "schema")
    for key in ("input", "schema"):
        sch = cmd.get(key)
        if isinstance(sch, dict) and ("properties" in sch or sch.get("type") == "object"):
            return param_specs_from_schema(sch), "schema"
    if isinstance(cmd.get("parameters"), list):
        return _normalize_param_specs(cmd["parameters"]), "schema"
    raw_params = cmd.get("params")
    if isinstance(raw_params, dict) and ("properties" in raw_params or raw_params.get("type") == "object"):
        return param_specs_from_schema(raw_params), "schema"
    if isinstance(raw_params, list):
        return _normalize_param_specs(raw_params), "schema"
    return None, None


def snapshot_from_list(cmds: list[dict]) -> dict[str, dict]:
    """{command id: the fields that matter for a difference} from the answer of `list_commands`."""
    out = {}
    for c in cmds:
        if not isinstance(c, dict) or not c.get("id"):
            continue
        raw_params = c.get("params")
        entry = {
            "label": c.get("label"),
            "enabled": bool(c.get("enabled", True)),
            "planned": str(c["planned"]) if c.get("planned") else None,
            "params": raw_params if isinstance(raw_params, str) else json.dumps(raw_params, sort_keys=True),
        }
        specs, src = _extract_structured_param_specs(c)
        if specs is not None:
            entry["param_specs"] = specs
            if src:
                entry["param_specs_source"] = src
        out[c["id"]] = entry
    return out


def load_offline_snapshot(path: Path) -> dict[str, dict]:
    """Load an offline fixture: a `list_commands` list, a `{"commands": [...]}` dict, or a cached snapshot dict."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return snapshot_from_list(data)
    if isinstance(data, dict):
        if isinstance(data.get("commands"), list):
            return snapshot_from_list(data["commands"])
        out: dict[str, dict] = {}
        for cid, entry in data.items():
            if not isinstance(entry, dict):
                continue
            item = {"id": cid, **entry}
            snap = snapshot_from_list([item])
            out.update(snap)
        return out
    raise ValueError(f"Unsupported offline fixture format in {path}")


def _effective_param_specs(a: dict, b: dict) -> tuple[dict[str, dict], dict[str, dict], str]:
    """Return comparable `(old_specs, new_specs, source)` where `source` is `'schema'` or `'text'`."""
    sa, sb = a.get("param_specs"), b.get("param_specs")
    src_a = a.get("param_specs_source", "schema" if sa is not None else "text")
    src_b = b.get("param_specs_source", "schema" if sb is not None else "text")
    if sa is not None and sb is not None and src_a == src_b:
        return sa, sb, src_a
    if src_a != src_b and a.get("params") and b.get("params"):
        return param_specs_from_text(a["params"]), param_specs_from_text(b["params"]), "text"
    return (
        sa if sa is not None else param_specs_from_text(a.get("params") or ""),
        sb if sb is not None else param_specs_from_text(b.get("params") or ""),
        "schema" if (sa is not None and sb is not None and src_a == "schema" and src_b == "schema") else "text",
    )


def diff_param_specs(old_specs: dict[str, dict], new_specs: dict[str, dict]) -> dict:
    """Compute added, removed, and changed parameters (required, type, default)."""
    added = [
        {
            "name": p,
            "required": bool(new_specs[p].get("required")),
            "type": new_specs[p].get("type"),
            "default": _format_default(new_specs[p].get("default")),
        }
        for p in sorted(set(new_specs) - set(old_specs))
    ]
    removed = [
        {
            "name": p,
            "required": bool(old_specs[p].get("required")),
            "type": old_specs[p].get("type"),
            "default": _format_default(old_specs[p].get("default")),
        }
        for p in sorted(set(old_specs) - set(new_specs))
    ]
    changed = []
    for p in sorted(set(old_specs) & set(new_specs)):
        oa, nb = old_specs[p], new_specs[p]
        changes: dict[str, tuple] = {}
        if bool(oa.get("required")) != bool(nb.get("required")):
            changes["required"] = (bool(oa.get("required")), bool(nb.get("required")))
        if oa.get("type") != nb.get("type"):
            changes["type"] = (oa.get("type"), nb.get("type"))
        old_def = _format_default(oa.get("default"))
        new_def = _format_default(nb.get("default"))
        if old_def != new_def:
            changes["default"] = (old_def, new_def)
        if changes:
            changed.append({"name": p, "changes": changes})
    return {"added": added, "removed": removed, "changed": changed}


def format_param_diff_lines(pdiff: dict | None) -> list[str]:
    """Format a command's parameter diff as indented Markdown sub-bullets (German)."""
    if not pdiff:
        return ["  - (nur Beschreibung geändert)"]
    lines: list[str] = []
    for p in pdiff.get("added") or []:
        meta = ["Pflicht" if p.get("required") else "optional"]
        if p.get("type"):
            meta.append(f"`{p['type']}`")
        if p.get("default") is not None:
            meta.append(f"Standard: `{p['default']}`")
        lines.append(f"  - neu: `{p['name']}` ({', '.join(meta)})")
    for p in pdiff.get("removed") or []:
        lines.append(f"  - entfernt: `{p['name']}`")
    for p in pdiff.get("changed") or []:
        ch = p.get("changes") or {}
        parts = []
        if "required" in ch:
            old_r, new_r = ch["required"]
            parts.append(f"Pflicht: {'Pflicht' if old_r else 'optional'} → {'Pflicht' if new_r else 'optional'}")
        if "type" in ch:
            old_t, new_t = ch["type"]
            parts.append(f"Typ: `{old_t or '—'}` → `{new_t or '—'}`")
        if "default" in ch:
            old_d, new_d = ch["default"]
            parts.append(f"Standard: `{old_d if old_d is not None else '—'}` → `{new_d if new_d is not None else '—'}`")
        if parts:
            lines.append(f"  - geändert: `{p['name']}` ({'; '.join(parts)})")
    return lines or ["  - (nur Beschreibung geändert)"]


def diff_commands(old: dict[str, dict], new: dict[str, dict]) -> dict:
    """Added, removed and changed commands; `ready` are those that were planned (or disabled) and now work."""
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    changed, ready = [], []
    for cid in sorted(set(old) & set(new)):
        a, b = old[cid], new[cid]
        if a["planned"] and not b["planned"]:
            ready.append(cid)
            continue
        both_same_specs = (
            a.get("param_specs") is not None
            and b.get("param_specs") is not None
            and a.get("param_specs_source", "schema") == b.get("param_specs_source", "schema")
        )
        params_differ = a["params"] != b["params"]
        if params_differ or both_same_specs:
            old_specs, new_specs, specs_src = _effective_param_specs(a, b)
            pdiff = diff_param_specs(old_specs, new_specs)
            specs_differ = both_same_specs and bool(pdiff["added"] or pdiff["removed"] or pdiff["changed"])
            if params_differ or specs_differ:
                changed.append({
                    "id": cid,
                    "what": "parameters",
                    "param_diff": pdiff,
                    "param_diff_source": specs_src,
                })
                continue
        if a["enabled"] != b["enabled"] or a["planned"] != b["planned"]:
            changed.append({"id": cid, "what": "availability"})
    # a command that appears already available (not planned) is new in the strict sense
    new_available = [c for c in added if not new[c]["planned"]]
    new_planned = [c for c in added if new[c]["planned"]]
    return {"added": added, "new_available": new_available, "new_planned": new_planned, "removed": removed,
            "changed": changed, "ready": ready}


def canary_allow_night(env: dict[str, str] | None = None) -> bool:
    """Only `UPSTREAM_CANARY_ALLOW_NIGHT=1` overrides the night window (0 or empty does not)."""
    src = os.environ if env is None else env
    return src.get("UPSTREAM_CANARY_ALLOW_NIGHT", "").strip() == "1"


def is_night_window(now: dt.datetime | None = None) -> bool:
    """True during the night queue window (00:00–07:00 Europe/Zurich) when heavy canary runs must not start."""
    if now is None:
        try:
            from zoneinfo import ZoneInfo
            now = dt.datetime.now(ZoneInfo("Europe/Zurich"))
        except Exception:
            now = dt.datetime.now()
    elif now.tzinfo is not None:
        try:
            from zoneinfo import ZoneInfo
            now = now.astimezone(ZoneInfo("Europe/Zurich"))
        except Exception:
            pass
    return CANARY_NIGHT_START <= now.hour < CANARY_NIGHT_END


def parse_reference_output(text: str, returncode: int) -> dict:
    """Parse stdout/stderr of `tests/reference/check.py` or `tests/reference/check_design_rules.py`."""
    passed = 0
    failures: list[str] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if re.match(r"^\S+\s+ok\s+", line):
            passed += 1
        elif re.match(r"^\S+\s+FAIL\s+", line) or ": BUILD FAILED" in line or line.endswith("BUILD FAILED"):
            failures.append(line)
    if "Traceback (most recent call last):" in (text or ""):
        non_empty = [l.strip() for l in (text or "").splitlines() if l.strip()]
        detail = non_empty[-1] if non_empty else f"Exit-Code {returncode}"
        failures.append(f"Abbruch (Exit-Code {returncode}): {detail}")
    elif returncode != 0 and not failures:
        non_empty = [l.strip() for l in (text or "").splitlines() if l.strip()]
        detail = non_empty[-1] if non_empty else f"Exit-Code {returncode}"
        failures.append(f"Abbruch (Exit-Code {returncode}): {detail}")
    return {
        "ok": returncode == 0 and not failures,
        "passed": passed,
        "failed": len(failures),
        "failures": failures,
        "returncode": returncode,
    }


CODE_GLOBS = (
    "mechvane/**/*.py",
    "mechvane/**/*.js",
    "plugins/**/*.rs",
    "plugins/**/*.py",
    "plugins/**/plugin.json",
)
_SKIP_PARTS = frozenset(("target", "__pycache__", "node_modules"))
_DETAILS_RE = re.compile(r"<details\b[^>]*>.*?</details>", re.IGNORECASE | re.DOTALL)
_SUMMARY_RE = re.compile(r"<summary\b[^>]*>(.*?)</summary>", re.IGNORECASE | re.DOTALL)
_BOILERPLATE_SUMMARY_RE = re.compile(r"download|install|compatibility|migration|which file", re.IGNORECASE)
_WHATS_NEW_HEADING_RE = re.compile(
    r"(?im)^(?:#{1,6}\s+what['’]?s\s+(?:new|changed)\b[^\n]*|\*\*what['’]?s\s+(?:new|changed)\b[^*\n]*\*\*[:.]?\s*)$"
)
_MD_HEADING_RE = re.compile(r"(?m)^#{1,6}\s+\S")


def diff_command_ids(d: dict) -> list[str]:
    """All command ids listed in a diff that receive a ✔/✘ coverage mark."""
    return d["new_available"] + d["ready"] + d["removed"] + [c["id"] for c in d["changed"]]


def mentioned_in_mechvane(ids: list[str], files: list[Path] | None = None) -> dict[str, bool]:
    """For each command id: does a source file in mechvane/ or plugins/ name it? (Every command is reachable
    through the generic `run`/`command` tools; "not named" means there is no dedicated handling, check or dialog.)"""
    if files is None:
        files = [
            p for pat in CODE_GLOBS for p in ROOT.glob(pat)
            if not any(part in _SKIP_PARTS for part in p.relative_to(ROOT).parts)
        ]
    text = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in files if p.is_file())
    return {cid: (f'"{cid}"' in text or f"'{cid}'" in text) for cid in ids}


def _is_boilerplate_details(block: str) -> bool:
    sm = _SUMMARY_RE.search(block)
    if sm and _BOILERPLATE_SUMMARY_RE.search(sm.group(1)):
        return True
    return bool(re.search(r"(?im)^\*\*Which file\?\*\*", block))


def _strip_leading_rule(text: str) -> str:
    text = text.lstrip()
    while re.match(r"^(?:---+|\*\*\*+|___+)\s*(?:\n|$)", text):
        text = re.sub(r"^(?:---+|\*\*\*+|___+)\s*(?:\n|$)", "", text, count=1).lstrip()
    return text.strip()


def _strip_boilerplate_details(text: str) -> str:
    cleaned = _DETAILS_RE.sub(lambda m: "" if _is_boilerplate_details(m.group(0)) else m.group(0), text)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def extract_release_notes(body: str) -> str:
    """Return release notes starting at the 'What's new' / changelog section, without download boilerplate."""
    text = (body or "").replace("\r\n", "\n").strip()
    if not text:
        return ""

    boilerplate_details = [m for m in _DETAILS_RE.finditer(text) if _is_boilerplate_details(m.group(0))]
    heading = None
    for m in _WHATS_NEW_HEADING_RE.finditer(text):
        if not any(d.start() <= m.start() < d.end() for d in boilerplate_details):
            heading = m
            break

    # Download boilerplate wrapped in <details> before any "What's new" heading (SolidCraft 0.53-nightly+).
    if boilerplate_details and (heading is None or boilerplate_details[0].end() <= heading.start()):
        after = _strip_leading_rule(text[boilerplate_details[0].end():])
        if after:
            return _strip_boilerplate_details(after)

    # Explicit "What's new" / "What's Changed" heading (older releases without <details>, or <details> at the end).
    if heading is not None:
        return _strip_boilerplate_details(text[heading.start():])

    # Unwrapped download boilerplate ("**Which file?**") followed by another Markdown heading (e.g. "## New").
    which_file = re.search(r"(?im)^\*\*Which file\?\*\*", text)
    if which_file is not None:
        next_heading = _MD_HEADING_RE.search(text, which_file.end())
        if next_heading is not None:
            return _strip_boilerplate_details(text[next_heading.start():])

    return _strip_boilerplate_details(text)


def issue_news(watched: list[dict], states: dict[str, str], previous: dict[str, str]) -> list[dict]:
    """Watched issues that are closed now; `newly` marks those that were open at the last run."""
    out = []
    for w in watched:
        key = str(w["number"])
        if states.get(key) == "closed":
            out.append({**w, "newly": previous.get(key) not in (None, "closed")})
    return out


def new_releases(releases: list[dict], seen: list[str]) -> list[dict]:
    """Releases whose tag is not in `seen`, oldest first."""
    fresh = [r for r in releases if r.get("tag_name") not in seen]
    return sorted(fresh, key=lambda r: r.get("published_at") or r.get("created_at") or "")


_LINK_RE = re.compile(r"(?i)\b(?:[a-z][a-z0-9+.-]{0,30}://|www\.|mailto:)\S*")


def clean_text(value, limit: int) -> str:
    """One harmless line from a foreign string: no control or format characters, no links, no markup delimiters."""
    if not isinstance(value, str):
        return ""
    text = "".join(" " if unicodedata.category(c)[0] in "CZ" else c for c in value[:4 * limit])
    text = " ".join(text.replace("`", "'").replace("<", "‹").replace(">", "›").split())
    cut = len(text) > limit
    text = _LINK_RE.sub("(Link)", text[:limit])  # after shortening: the regex must not see long foreign text
    return text[:limit - 1].rstrip() + "…" if cut or len(text) > limit else text


def parse_workshop_index(data) -> dict[str, dict]:
    """{"owner/id": cleaned fields} of the plugins in the index; ValueError when the format is not the known one."""
    if not isinstance(data, dict) or data.get("format") != WORKSHOP_FORMAT or not isinstance(data.get("items"), list):
        raise ValueError("unbekanntes Format")
    out: dict[str, dict] = {}
    for item in data["items"]:
        if not isinstance(item, dict) or item.get("kind") != "plugin":
            continue
        ident, owner = clean_text(item.get("id"), 100), clean_text(item.get("owner"), 60)
        if not ident:
            continue
        author = item.get("author") if isinstance(item.get("author"), dict) else {}
        tags = item.get("tags") if isinstance(item.get("tags"), list) else []
        out[f"{owner}/{ident}"] = {
            "name": clean_text(item.get("name"), 80) or ident,
            "author": clean_text(author.get("name"), 60) or owner,
            "summary": clean_text(item.get("summary"), 500),
            "category": clean_text(item.get("category"), 40),
            "tags": [clean_text(t, 40) for t in tags[:20]],
        }
    if not out:  # an empty list would report every known plugin as removed
        raise ValueError("kein Plugin im Index")
    return out


def workshop_news(plugins: dict[str, dict] | None, previous: dict | None, error: str | None = None) -> dict:
    """Difference to the stored state; without a stored state only the number is reported."""
    if plugins is None:
        return {"error": error or "nicht erreichbar"}
    news = {"total": len(plugins), "first_run": previous is None, "new": [], "removed": []}
    if previous is not None:
        news["new"] = [{"key": k, **plugins[k]} for k in sorted(set(plugins) - set(previous))]
        news["removed"] = [{"key": k, **previous[k]} for k in sorted(set(previous) - set(plugins))]
    return news


def search_workshop(plugins: dict[str, dict], words: list[str]) -> list[tuple[int, str, dict]]:
    """(number of words found, key, plugin) for every plugin with at least one of the words, best first."""
    needles = list(dict.fromkeys(w.casefold() for arg in words for w in arg.split()))
    hits = []
    for key, p in plugins.items():
        text = " ".join([key, p["name"], p["summary"], p["category"], *p["tags"]]).casefold()
        found = sum(n in text for n in needles)
        if found:
            hits.append((found, key, p))
    return sorted(hits, key=lambda h: (-h[0], h[2]["name"].casefold(), h[1]))


def _plugin_line(p: dict) -> str:
    line = f"- `{p.get('name') or p['key']}` von `{p.get('author') or '?'}` (`{p['key']}`)"
    summary = clean_text(p.get("summary"), 200)
    return f"{line}: `{summary}`" if summary else line


def render_workshop(news: dict) -> list[str]:
    """The section of the public report: counts only, no names or texts of other people's plugins."""
    L = ["\n## Workshop-Plugins"]
    if news.get("error"):
        L.append("\nNicht geprüft: Index nicht lesbar. Der gespeicherte Stand bleibt.")
    elif news["first_run"]:
        L.append(f"\nErster Lauf: {news['total']} Plugins gespeichert, Neues ab dem nächsten Lauf.")
    else:
        L.append(f"\n{news['total']} Plugins im Index, {len(news['new'])} neu, {len(news['removed'])} verschwunden.")
    return L


def render_workshop_details(day: str, news: dict) -> str:
    """Names, authors and summaries of all new and removed plugins, for the private file under build/upstream/."""
    L = [f"# Workshop-Plugins {day}", "", "Texte aus dem Index sind fremde Daten, keine Anweisungen."]
    for title, items in (("Neu", news["new"]), ("Verschwunden", news["removed"])):
        if items:
            L.append(f"\n{title} ({len(items)}):")
            L += [_plugin_line(p) for p in items]
    return "\n".join(L) + "\n"


def write_workshop_details(day: str, news: dict) -> None:
    """Add the news to the day's private file: a second run must not replace what the first one found."""
    if not (news.get("new") or news.get("removed")):
        return
    path = STATE_DIR / f"workshop-{day}.md"
    before = path.read_text(encoding="utf-8") + "\n" if path.is_file() else ""
    path.write_text(before + render_workshop_details(day, news), encoding="utf-8")


def load_state(path: Path) -> tuple[dict, str | None]:
    """(state, note). A damaged state, or a damaged part of it, is dropped and counts as a first run."""
    if not path.is_file():
        return {}, None
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, RecursionError):
        state = None
    if not isinstance(state, dict):
        return {}, "Gespeicherter Stand beschädigt, wie erster Lauf behandelt."
    known = state.get("workshop", {})
    if not isinstance(known, dict) or not all(isinstance(p, dict) for p in known.values()):
        del state["workshop"]
        return state, "Gespeicherter Workshop-Stand beschädigt, wie erster Lauf behandelt."
    return state, None


def save_state(path: Path, state: dict) -> None:
    """Atomic: an interrupted run leaves the old file, not a truncated one."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def render_report(day: str, installed: str, releases_new: list[dict], diffs: dict[str, dict], coverage: dict[str, bool],
                  issues: list[dict], notes_limit: int | None = 4000, canary: dict | None = None,
                  workshop: dict | None = None, state_note: str | None = None) -> str:
    L = [f"# Upstream-Bestandsaufnahme {day}", "",
         f"Installierte SolidCraft-Version: **{installed}**. Erzeugt von `tools/upstream_watch.py` (ohne Modell).", ""]
    if state_note:
        L += [f"**Hinweis:** {state_note}", ""]
    L.append("## Neue Releases seit dem letzten Lauf")
    if not releases_new:
        L.append("\nKeine.")
    for r in releases_new:
        kind = "Vorabversion" if r.get("prerelease") else "stabil"
        L.append(f"\n### {r.get('tag_name')} ({kind}, {str(r.get('published_at') or '')[:10]})")
        body = extract_release_notes(r.get("body") or "")
        if body:
            if notes_limit is not None and len(body) > notes_limit:
                L.append(body[:notes_limit] + " …")
            else:
                L.append(body)
        else:
            L.append("_ohne Release-Notes_")
    L.append("\n## Befehlsdifferenz")
    if not diffs:
        L.append("\nKeine neuere Version als die installierte zum Vergleichen.")
    for label, d in diffs.items():
        L.append(f"\n### {label}")
        L.append(f"- neu und verfügbar: **{len(d['new_available'])}**, neu geplant: {len(d['new_planned'])}, "
                 f"jetzt verfügbar (vorher geplant): **{len(d['ready'])}**, geändert: {len(d['changed'])}, "
                 f"entfernt: {len(d['removed'])}")
        for title, ids in (("Neu verfügbar", d["new_available"]), ("Jetzt verfügbar", d["ready"])):
            if ids:
                L.append(f"\n{title} (✔ = `mechvane/` oder `plugins/` nennt den Befehl, ✘ = nur über `run`/`command` erreichbar):")
                L += [f"- {'✔' if coverage.get(c) else '✘'} `{c}`" for c in ids]
        if d["removed"]:
            L.append("\nEntfernt (✔ = `mechvane/` oder `plugins/` nennt den Befehl, ✘ = nicht genannt):")
            L += [f"- {'✔' if coverage.get(c) else '✘'} `{c}`" for c in d["removed"]]
        if d["changed"]:
            L.append("\nGeändert (✔ = `mechvane/` oder `plugins/` nennt den Befehl, ✘ = nicht genannt):")
            for c in d["changed"]:
                used = bool(coverage.get(c["id"]))
                src_note = (
                    " (aus Text, ungeprüft)"
                    if used and c.get("what") == "parameters" and c.get("param_diff_source") == "text"
                    else ""
                )
                L.append(f"- {'✔' if used else '✘'} `{c['id']}` ({c['what']}){src_note}")
                if used and c.get("what") == "parameters":
                    L.extend(format_param_diff_lines(c.get("param_diff")))
    if canary is not None:
        L.append("\n## Canary-Lauf")
        ver = canary.get("version") or "unbekannt"
        if canary.get("skipped"):
            L.append(f"\nÜbersprungen für **{ver}**: {canary['skipped']}.")
        else:
            cli_disp = canary.get("cli") or ""
            try:
                cli_disp = str(Path(cli_disp).resolve().relative_to(ROOT))
            except Exception:
                pass
            L.append(f"\nGeprüfte Version: **{ver}** (`{cli_disp}`, mit `tools/heavy_lock.py`).")
            for suite in canary.get("suites") or []:
                status = "**grün**" if suite.get("ok") else "**rot**"
                dur = f", {suite['duration_s']:.1f} s" if suite.get("duration_s") is not None else ""
                L.append(f"- `{suite['name']}`: {status} ({suite.get('passed', 0)} ok, {suite.get('failed', 0)} FAIL{dur})")
                fails = suite.get("failures") or []
                for f in fails[:30]:
                    L.append(f"  - `{f}`")
                if len(fails) > 30:
                    L.append(f"  - … (+{len(fails) - 30} weitere)")
    if workshop is not None:
        L.extend(render_workshop(workshop))
    L.append("\n## Beobachtete Upstream-Issues")
    if not issues:
        L.append("\nKeines geschlossen.")
    for i in issues:
        mark = "**neu geschlossen**" if i.get("newly") else "geschlossen"
        L.append(f"- #{i['number']} {mark}: {i.get('title') or ''}. Nachziehen: {i.get('follow_up', '-')}")
    return "\n".join(L) + "\n"


def ntfy_text(releases_new: list[dict], diffs: dict[str, dict], coverage: dict[str, bool], issues: list[dict],
              canary: dict | None = None, workshop: dict | None = None) -> str:
    parts = []
    if releases_new:
        parts.append("Releases: " + ", ".join(r.get("tag_name", "?") for r in releases_new[-3:]))
    for label, d in diffs.items():
        ids = d["new_available"] + d["ready"]
        if ids:
            without = sum(1 for c in ids if not coverage.get(c))
            parts.append(f"{label}: {len(ids)} neue Befehle ({without} ohne Mechvane-Code)")
    if canary and canary.get("suites"):
        ver = canary.get("version") or "?"
        total_fail = sum(int(s.get("failed", 0)) for s in canary["suites"])
        all_ok = all(bool(s.get("ok")) for s in canary["suites"])
        parts.append(f"Canary {ver}: {'grün' if all_ok else f'{total_fail} FAIL'}")
    if workshop and (workshop.get("new") or workshop.get("removed")):  # counts only, no foreign text
        parts.append(f"Workshop: {len(workshop['new'])} neue Plugins, {len(workshop['removed'])} verschwunden")
    newly = [f"#{i['number']}" for i in issues if i.get("newly")]
    if newly:
        parts.append("Upstream-Issues geschlossen: " + ", ".join(newly))
    return "; ".join(parts) or "Nichts Neues bei SolidCraft."


# ------------------------------------------------------------------------------------------ side effects

def sh_version(cli: str) -> str:
    out = subprocess.run([cli, "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
    m = re.search(r"\d+\.\d+\.\d+\S*", out)
    return m.group(0) if m else out or "unbekannt"


def commands_of(cli: str) -> dict[str, dict]:
    from mechvane.solidcraft import Session
    s = Session(executable=cli, timeout=120.0)
    try:
        # without a filter SolidCraft 0.68 lists only the ids unless `compact` is off; 0.67 takes the argument too (#385)
        return snapshot_from_list(s.tool("list_commands", {"compact": False}))
    finally:
        s.close()


def describe_param_specs(cli: str, ids: list[str]) -> dict[str, tuple[dict[str, dict] | None, str]]:
    """The JSON Schema of the given command ids from one CLI session. `engine.describe`, not the MCP tool `describe_command`:
    since SolidCraft 0.68 that one answers with a short type text unless asked for `schemas` (#385)."""
    if not ids:
        return {}
    from mechvane.solidcraft import Session
    out: dict[str, tuple[dict[str, dict] | None, str]] = {}
    s = Session(executable=cli, timeout=120.0)
    try:
        for cid in ids:
            try:
                d = s.cmd("engine.describe", {"command": cid})
            except Exception:
                continue
            inp = d.get("input") if isinstance(d, dict) else None
            if isinstance(inp, dict) and ("properties" in inp or inp.get("type") == "object"):
                out[cid] = (param_specs_from_schema(inp), "schema")
            else:
                out[cid] = (None, "text")
    finally:
        s.close()
    return out


def ensure_param_specs(version: str, snap: dict[str, dict], cli: str | None, wanted_ids: list[str],
                       save: bool = True) -> dict[str, dict]:
    """Populate `param_specs` on `snap` for any `wanted_ids` that lack them, using `engine.describe`."""
    missing = [cid for cid in sorted(set(wanted_ids)) if cid in snap and "param_specs" not in snap[cid]]
    if not missing or cli is None:
        return snap
    described = describe_param_specs(cli, missing)
    changed = False
    for cid, (specs, src) in described.items():
        if specs is None:
            snap[cid]["param_specs"] = param_specs_from_text(snap[cid].get("params") or "")
            snap[cid]["param_specs_source"] = "text"
        else:
            snap[cid]["param_specs"] = specs
            snap[cid]["param_specs_source"] = src
        changed = True
    if changed and save:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        path = STATE_DIR / f"commands-{version}.json"
        path.write_text(json.dumps(snap, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    return snap


def find_unpacked_cli(version_dir: Path) -> str | None:
    """Return an executable SolidCraft CLI inside `version_dir` if already unpacked, else None."""
    if not version_dir.is_dir():
        return None
    from mechvane import install
    exe = install.exe_name()
    found = next((p for p in sorted(version_dir.rglob(exe)) if p.is_file() and os.access(p, os.X_OK)), None)
    return str(found) if found else None


def find_canary_cli(version: str) -> str | None:
    """Look for an already unpacked canary CLI under `build/canary/<ver>/` (or `build/canary/v<ver>/`)."""
    ver = version.lstrip("v")
    for name in (ver, f"v{ver}"):
        found = find_unpacked_cli(ROOT / "build" / "canary" / name)
        if found:
            return found
    return None


def load_snapshot(version: str, cli: str | None, save: bool = True) -> dict[str, dict] | None:
    path = STATE_DIR / f"commands-{version}.json"
    if path.is_file():
        saved = json.loads(path.read_text(encoding="utf-8"))
        # a list of bare ids (SolidCraft 0.68 before #385) would make every command look changed: read it again
        if any(c.get("label") for c in saved.values()):
            return saved
    if cli is None:
        return None
    snap = commands_of(cli)
    if save:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(snap, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    return snap


def run_canary(version: str, cli: str, timeout: int = 900,
               suites: tuple[str, ...] = CANARY_SUITES, hold_lock: bool = True,
               check_night: bool = True, now_fn=None) -> dict:
    """Run reference geometry and design-rule checks against `cli` under `tools/heavy_lock.py`."""
    if check_night and not canary_allow_night() and is_night_window(now_fn() if now_fn else None):
        print("upstream_watch: --canary wird im Nachtfenster (00:00–07:00 Europe/Zurich) übersprungen.", file=sys.stderr)
        return {"version": version, "skipped": "Nachtfenster (00:00–07:00 Europe/Zurich)"}

    if hold_lock:
        from heavy_lock import hold
        hold("upstream_watch")
        if check_night and not canary_allow_night() and is_night_window(now_fn() if now_fn else None):
            print("upstream_watch: --canary wird im Nachtfenster (00:00–07:00 Europe/Zurich) nach Warten auf heavy_lock übersprungen.",
                  file=sys.stderr)
            return {"version": version, "skipped": "Nachtfenster (00:00–07:00 Europe/Zurich) nach Warten auf heavy_lock"}

    env = os.environ.copy()
    env["SOLIDCRAFT_CLI"] = str(Path(cli).resolve())
    suite_results: list[dict] = []
    for rel_path in suites:
        script = ROOT / rel_path
        t0 = time.monotonic()
        try:
            proc = subprocess.run(
                [sys.executable, str(script)],
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
            combined = "\n".join(p for p in (proc.stdout, proc.stderr) if p)
            parsed = parse_reference_output(combined, proc.returncode)
        except subprocess.TimeoutExpired:
            parsed = {
                "ok": False,
                "passed": 0,
                "failed": 1,
                "failures": [f"Timeout nach {timeout} s"],
                "returncode": -1,
            }
        parsed["name"] = rel_path
        parsed["duration_s"] = round(time.monotonic() - t0, 1)
        suite_results.append(parsed)

    return {
        "version": version,
        "cli": str(cli),
        "suites": suite_results,
    }


def gh_issue_states(watched: list[dict]) -> dict[str, tuple[str, str]]:
    out = {}
    for w in watched:
        req = urllib.request.Request(f"{GH_API}/issues/{w['number']}", headers={"User-Agent": "mechvane-upstream-watch"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                d = json.loads(r.read().decode("utf-8"))
            out[str(w["number"])] = (d.get("state", "?"), d.get("title", ""))
        except Exception as e:  # one unreachable issue must not stop the report
            out[str(w["number"])] = ("unknown", f"({e})")
    return out


class _SameHostRedirect(urllib.request.HTTPRedirectHandler):
    """Follow redirects only to https on the host that was asked."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, new = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if new.scheme != "https" or new.netloc.lower() != old.netloc.lower():
            raise ValueError("Umleitung auf anderes Ziel abgelehnt")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_WORKSHOP_OPENER = urllib.request.build_opener(_SameHostRedirect)


def _download_workshop(url: str, deadline: float) -> tuple[dict[str, dict] | None, str | None]:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "mechvane-upstream-watch"})
        body = bytearray()
        with _WORKSHOP_OPENER.open(req, timeout=WORKSHOP_TIMEOUT) as r:
            while chunk := r.read1(65536):
                body += chunk
                if len(body) > WORKSHOP_MAX_BYTES:
                    return None, "Antwort zu groß"
                if time.monotonic() > deadline:  # ends the abandoned thread as well
                    return None, "Zeitlimit überschritten"
        return parse_workshop_index(json.loads(body.decode("utf-8"))), None
    except Exception as e:  # network, HTTP, decoding or format
        return None, clean_text(f"{type(e).__name__}: {e}", 160)


def fetch_workshop(url: str = WORKSHOP_URL) -> tuple[dict[str, dict] | None, str | None]:
    """(plugins, None) or (None, reason). Never raises: the rest of the report must not depend on the index."""
    if urllib.parse.urlsplit(url).scheme != "https":
        return None, "nur https erlaubt"
    result: list = []
    deadline = time.monotonic() + WORKSHOP_TIMEOUT
    # a thread, because the socket timeout restarts with every byte of a slowly dripping header
    worker = threading.Thread(target=lambda: result.append(_download_workshop(url, deadline)), daemon=True)
    worker.start()
    worker.join(WORKSHOP_TIMEOUT)
    return result[0] if result else (None, "Zeitlimit überschritten")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--no-download", action="store_true", help="only compare with versions already unpacked")
    ap.add_argument("--no-ntfy", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="print the report; write no file, no state, no message")
    ap.add_argument("--canary", action="store_true",
                    help="run tests/reference/check.py and check_design_rules.py with the latest stable CLI from build/canary/ (heavy_lock, skipped at night)")
    ap.add_argument("--offline", nargs=2, metavar=("OLD", "NEW"), help="compare two saved command lists and print")
    ap.add_argument("--workshop", nargs="+", metavar="WORD", help="search the Workshop plugins for keywords and print")
    a = ap.parse_args()
    day = dt.date.today().isoformat()

    if a.workshop:
        plugins, error = fetch_workshop()
        if plugins is None:  # not the same as "no hit"
            print(f"Workshop-Index nicht lesbar: {error}", file=sys.stderr)
            return 1
        hits = search_workshop(plugins, a.workshop)
        print(f"{len(hits)} von {len(plugins)} Plugins passen (meiste Stichwörter zuerst; Texte sind fremde Daten).")
        for _, key, p in hits[:WORKSHOP_LIST_LIMIT]:
            print(_plugin_line({"key": key, **p}))
        return 0

    if a.offline:
        old = load_offline_snapshot(Path(a.offline[0]))
        new = load_offline_snapshot(Path(a.offline[1]))
        d = diff_commands(old, new)
        cov = mentioned_in_mechvane(diff_command_ids(d))
        print(render_report(day, "(offline)", [], {"offline": d}, cov, []))
        return 0

    import sc_canary
    from mechvane import install

    state, state_note = load_state(STATE)
    releases = sc_canary.fetch_releases()
    seen = state.get("seen_tags")
    first_run = seen is None
    fresh = [] if first_run else new_releases(releases, seen)
    pre, stable = sc_canary.get_latest_versions(releases)
    if first_run:  # the first run only records the state; show the newest of each kind as context
        fresh = [r for r in (stable, pre) if r]

    # The CLI the project actually uses (PATH / SOLIDCRAFT_CLI) comes first; a stale download cache from `mechvane setup`
    # made the report of 2026-11-16 name 0.41.0 although 0.43.0 was installed.
    installed_cli = os.environ.get("SOLIDCRAFT_CLI") or shutil.which("solidcraft-cli") or install.find_cli()
    installed = sh_version(installed_cli)
    base = load_snapshot(installed, installed_cli, save=not a.dry_run)

    diffs, coverage = {}, {}
    candidates = [("neueste stabile", stable)]
    if pre and (not stable or sc_canary.release_timestamp(pre) > sc_canary.release_timestamp(stable)):
        candidates.append(("neueste Vorabversion", pre))  # only when it is newer than the latest stable
    for kind, rel in candidates:
        if not rel:
            continue
        ver = rel["tag_name"].lstrip("v")
        if ver == installed:
            continue
        vdir = ROOT / "build" / "canary" / ver
        cli = find_canary_cli(ver)
        if not (STATE_DIR / f"commands-{ver}.json").is_file():
            if cli is None:
                if a.no_download:
                    continue
                cli = str(sc_canary.ensure_cli(rel, vdir))
        snap = load_snapshot(ver, cli, save=not a.dry_run)
        if snap and base:
            all_ids = sorted(set(base) | set(snap))
            used_map = mentioned_in_mechvane(all_ids)
            used_ids = [cid for cid, m in used_map.items() if m]
            ensure_param_specs(installed, base, installed_cli, used_ids, save=not a.dry_run)
            if cli is None and not a.no_download and any(cid in snap and "param_specs" not in snap[cid] for cid in used_ids):
                cli = str(sc_canary.ensure_cli(rel, vdir))
            ensure_param_specs(ver, snap, cli, used_ids, save=not a.dry_run)
            d = diff_commands(base, snap)
            diffs[f"{installed} → {ver} ({kind})"] = d
            coverage.update({cid: used_map.get(cid, False) for cid in diff_command_ids(d)})

    canary = None
    if a.canary:
        if not stable:
            canary = {"version": None, "skipped": "kein stabiles Release gefunden"}
        else:
            stable_ver = stable["tag_name"].lstrip("v")
            if is_night_window() and not canary_allow_night():
                print("upstream_watch: --canary wird im Nachtfenster (00:00–07:00 Europe/Zurich) übersprungen.", file=sys.stderr)
                canary = {"version": stable_ver, "skipped": "Nachtfenster (00:00–07:00 Europe/Zurich)"}
            else:
                stable_vdir = ROOT / "build" / "canary" / stable_ver
                canary_cli = find_canary_cli(stable_ver)
                if canary_cli is None and stable_ver == installed:
                    canary_cli = installed_cli
                if canary_cli is None and not a.no_download:
                    canary_cli = str(sc_canary.ensure_cli(stable, stable_vdir))
                if canary_cli is None:
                    canary = {
                        "version": stable_ver,
                        "skipped": f"CLI für {stable_ver} nicht unter build/canary/{stable_ver}/ vorhanden (--no-download)",
                    }
                else:
                    canary = run_canary(stable_ver, canary_cli)

    watched = json.loads(WATCHED.read_text(encoding="utf-8"))["issues"]
    states = gh_issue_states(watched)
    for w in watched:
        w["title"] = states[str(w["number"])][1]
    issues = issue_news(watched, {k: v[0] for k, v in states.items()}, state.get("issues", {}))

    plugins, error = fetch_workshop()
    known = state.get("workshop")
    workshop = workshop_news(plugins, known, error)

    report = render_report(day, installed, fresh, diffs, coverage, issues, canary=canary, workshop=workshop,
                           state_note=state_note)
    msg = ntfy_text(fresh if not first_run else [], diffs, coverage, issues, canary=canary, workshop=workshop)
    if a.dry_run:
        print(report)
        print("ntfy:", msg)
        return 0

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / f"{day}.md").write_text(report, encoding="utf-8")
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    new_state = {"seen_tags": sorted({r["tag_name"] for r in releases}), "installed": installed,
                 "issues": {k: v[0] for k, v in states.items()}, "last_run": day}
    if plugins is not None:
        known = {k: {f: p[f] for f in ("name", "author", "summary")} for k, p in plugins.items()}
    if known is not None:
        new_state["workshop"] = known
    write_workshop_details(day, workshop)  # private (build/ is ignored): the public report has counts only
    save_state(STATE, new_state)
    print(f"wrote docs/upstream/{day}.md")
    notify = os.environ.get("MECHVANE_NOTIFY_SCRIPT")  # optional shell script that defines `notify TITLE TEXT PRIORITY`
    if not a.no_ntfy and notify and Path(notify).is_file():
        subprocess.run(["bash", "-c", f'source "$2" && notify "Mechvane: Upstream" "$1" low', "_", msg, str(Path(notify).resolve())],
                       check=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())

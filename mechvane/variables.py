"""One table of variables for several parts and their assembly (#465).

SolidCraft's parameters end at the file: `component.set_link_parameters` builds a linked part with other values, but only as this
assembly shows it, the part's own file stays as it is. Here the assembly's metadata holds the variables and which user parameter of
which part file each one drives, and setting a variable writes it into those files, all of them or none:
{"variables": {name: {"expression": "3 mm", "bindings": [{"file", "parameter", "value"}]}}}. `value` is what the parameter came to when
Mechvane last wrote it, so a parameter somebody changed in the part since is noticed instead of overwritten.
"""

import copy
import json
import math
import shutil
import tempfile
from pathlib import Path

from . import bolted, geometry as g, interference, links, modeling
from .documents import ASSEMBLY, PART, check_windows_writable, doc_of
from .inplace import _placements, resolve_occurrence
from .solidcraft import SolidCraftError

ROW = "param:"  # a parameter's column key in a part's configuration table


def _expression(session, name: str, value) -> tuple[str, bool]:
    """(expression, whether it has no unit) of a variable's value: a number, or an expression without parameter names."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)) or (isinstance(value, float) and not math.isfinite(value)):
        raise ValueError(f"variable {name!r}: give a value such as \"3 mm\" or 4, got {value!r}")
    text = str(value).strip()
    got = session.cmd("expr.evaluate", {"expression": text})
    if got.get("references"):
        raise ValueError(f"variable {name!r}: {text!r} names {', '.join(got['references'])}; a variable holds a plain value such as \"3 mm\"")
    if not got.get("ok"):
        raise ValueError(f"variable {name!r}: {text!r} is not a value ({got.get('error')})")
    return text, got.get("kind") == "unitless"


def _state(session) -> dict:
    """What a part says about its parameters: {parameters: {name: entry}, columns (of its configuration table), rolled_back}."""
    insp = session.cmd("document.inspect", {"measure": False})
    return {"parameters": {p["name"]: p for p in session.cmd("parameters.list").get("parameters", [])},
            "columns": session.cmd("config.table", {"reply": "short"}).get("columns") or [],
            "rolled_back": insp.get("marker") is not None and insp["marker"] < len(insp.get("timeline", []))}


def _read(ws, path: Path, session=None) -> dict:
    if session is not None:
        return _state(session)
    reader = ws.reader(path)
    try:
        return _state(reader)
    finally:
        reader.close()


def _linked(doc) -> dict:
    """{part file: [its links in the assembly]}"""
    out = {}
    for link in links._links(doc.session).values():
        if link.get("file"):
            out.setdefault(Path(link["file"]).resolve(), []).append(link)
    return out


def _own_values(ws, doc) -> dict:
    """{component: {parameter: expression}} the assembly's links set themselves, unsaved ones too. component.links does not tell them, the
    design's JSON does; writing that out changes nothing in the open design."""
    folder = Path(tempfile.mkdtemp(prefix=".mechvane-variables-", dir=ws.root))
    try:
        doc.session.cmd("file.export", {"path": str(folder / "copy.solidcraft"), "format": "json"})
        stored = json.loads((folder / "copy.solidcraft").read_text(encoding="utf-8")).get("links") or {}
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return {int(c): ln.get("parameters") or {} for c, ln in stored.items()}


def _overridden(parameter: str, part_links: list, own: dict, columns: list) -> str | None:
    """Why the assembly does not show the value the part's file has for `parameter`, or None."""
    for ln in part_links:
        value = own.get(ln["component"], {}).get(parameter)
        if value is not None:
            return f"is set by the link {ln['name']!r} itself ({value!r}): take it out with component.set_link_parameters"
        if ln.get("configuration") is not None and ROW + parameter in columns:
            return f"comes from a configuration row at the link {ln['name']!r}, not from the part's parameter"
    return None


def _by_hand(binding: dict, param: dict) -> str | None:
    """What somebody did to a bound parameter since Mechvane wrote it, or None."""
    if param.get("uses"):
        return f"follows the formula {param['expression']!r}"
    was, now = binding.get("value"), param.get("value")
    if was is None or (now is not None and math.isclose(was, now, rel_tol=1e-9, abs_tol=1e-9)):
        return None
    return f"was changed in the part to {param['expression']!r}"


def _bind(doc, table: dict, linked: dict, entry: dict) -> str:
    g.known_fields(entry, ("variable", "part", "parameter"), "bind")
    name, part, parameter = (entry.get(k) for k in ("variable", "part", "parameter"))
    if not (name and part and parameter):
        raise ValueError(f"bind takes variable, part (occurrence in the assembly) and parameter, got {entry!r}")
    if name not in table:
        raise ValueError(f"no variable {name!r} (there are: {', '.join(table) or 'none'}): give it a value in `values`")
    file = Path(resolve_occurrence(doc, part)["file"]).resolve()
    if file not in linked:
        raise ValueError(f"{part!r} is a subassembly: bind the parts in it (\"Sub:1/Plate:1\")")
    for other, var in table.items():
        if any(Path(b["file"]).resolve() == file and b["parameter"] == parameter for b in var["bindings"]):
            if other == name:
                return name
            raise ValueError(f"{parameter!r} of {file.name} already follows the variable {other!r}: unbind it first")
    table[name]["bindings"].append({"file": str(file), "parameter": parameter})
    return name


def _unbind(doc, table: dict, entry: dict) -> None:
    g.known_fields(entry, ("part", "parameter"), "unbind")
    part, parameter = entry.get("part"), entry.get("parameter")
    if not (part and parameter):
        raise ValueError(f"unbind takes part and parameter, got {entry!r}")
    bound = [(var, b) for var in table.values() for b in var["bindings"] if b["parameter"] == parameter]
    # by its file first: the part may be gone from the assembly
    hits = [(v, b) for v, b in bound if str(part) in (b["file"], Path(b["file"]).name)]
    if not hits:
        file = Path(resolve_occurrence(doc, part)["file"]).resolve()
        hits = [(v, b) for v, b in bound if Path(b["file"]).resolve() == file]
    if len(hits) != 1:
        raise ValueError(f"{parameter!r} of {part!r} " + ("follows no variable" if not hits else "fits several files: give the full path"))
    hits[0][0]["bindings"].remove(hits[0][1])


def _plan(ws, doc, table: dict, names, linked: dict, units: dict, overwrite: bool) -> dict:
    """{part file: [(binding, expression, parameter as it is)]}, or one error that names everything in the way. Writes nothing."""
    by_file, plan, wrong, by_hand = {}, {}, [], []
    for name in names:
        for b in table[name]["bindings"]:
            by_file.setdefault(Path(b["file"]).resolve(), []).append((name, b))
    own = _own_values(ws, doc) if by_file else {}
    for file, bound in by_file.items():
        if file not in linked or not file.is_file():
            why = "is not in the assembly any more" if file not in linked else "is missing"
            wrong += [f"{file.name} {why}: unbind {b['parameter']!r}, or put the part back" for _, b in bound]
            continue
        try:
            live = bolted._open_part_doc(ws, file)
            if live is not None and live.dirty():
                raise ValueError(f"{live.name!r} is open with unsaved changes: save_document it (or close_document with discard=True) first")
            check_windows_writable(file)
            if live is not None and live.kind != PART:
                raise ValueError(f"{file.name} is an assembly: bind the parts in it")
            state = _read(ws, file, live.session if live is not None else None)
        except (ValueError, SolidCraftError) as e:  # also a lost session, a file that cannot be read
            wrong.append(f"{file.name}: {e}")
            continue
        if state["rolled_back"]:
            wrong.append(f"{file.name} was left rolled back before a feature: open_document it, part_end to the end and save_document first")
            continue
        for name, b in bound:
            p, what = state["parameters"].get(b["parameter"]), f"{b['parameter']!r} of {file.name}"
            if p is None or p.get("source") != "user":
                own = [n for n, q in state["parameters"].items() if q.get("source") == "user"]
                wrong.append(f"{what} is not a user parameter (it has: {', '.join(own) or 'none'})")
            elif p.get("unit") == "text":
                wrong.append(f"{what} is a text: a variable drives numbers")
            elif units[name] and p.get("unit"):
                wrong.append(f"{what} is in {p['unit']}: give the variable {name!r} a unit (\"{table[name]['expression']} {p['unit']}\")")
            elif why := _overridden(b["parameter"], linked[file], own, state["columns"]):
                wrong.append(f"{what} {why}")
            else:
                changed = _by_hand(b, p)
                if changed and p["expression"].strip() != table[name]["expression"]:
                    by_hand.append(f"{what} {changed} (variable {name!r}: {table[name]['expression']!r})")
                plan.setdefault(file, []).append((b, table[name]["expression"], p))
    if by_hand and not overwrite:
        wrong += by_hand + ["overwrite=True replaces what was changed in the parts; to keep it, set the variable to that value or unbind"]
    if wrong:
        raise ValueError("nothing was changed: " + "; ".join(wrong))
    return plan


def _write(ws, file: Path, bound: list) -> dict | None:
    """Set the parameters of one part file and save it; None when it has them already."""
    todo = {b["parameter"]: text for b, text, p in bound if p["expression"].strip() != text}
    if not todo:
        for b, _, p in bound:
            b["value"] = p["value"]
        return None
    was_open = bolted._open_part_doc(ws, file) is not None
    part = bolted._part_doc(ws, file)
    try:
        s = part.session
        before = s.cmd("document.inspect", {"measure": False})
        reply = s.cmd("parameters.change", {"changes": todo})
        after = s.cmd("document.inspect", {"measure": False})
        old = modeling._failing(before)
        broken = {n: e for n, e in modeling._failing(after).items() if n not in old}
        if broken:
            raise ValueError(f"nothing was changed: {file.name} does not build with {todo}: " + "; ".join(f"{n}: {e}" for n, e in broken.items()))
        n0, n1 = len(before.get("bodies", [])), len(after.get("bodies", []))
        if n0 and not n1:
            raise ValueError(f"nothing was changed: {file.name} has no body left with {todo}")
        now = {p["name"]: p for p in s.cmd("parameters.list")["parameters"]}
        out = {"part": part.name, "file": str(file), "changed": {}}
        for b, _, p in bound:
            b["value"] = now[b["parameter"]]["value"]
            if b["parameter"] in todo:
                out["changed"][b["parameter"]] = {"before": p["expression"], "after": now[b["parameter"]]["expression"]}
        notes = [f"{w.get('feature')}: {w['warning']}" for w in reply.get("warnings") or [] if w.get("warning")]
        if n0 != n1:
            notes.append(f"the part has {n1} bodies now, before {n0}")
        rows = s.cmd("config.table")
        for name in todo:
            if ROW + name in (rows.get("columns") or []):
                held = ", ".join(f"{q['name']!r}: {q['values'].get(ROW + name)!r}" for q in rows["rows"])
                notes.append(f"{name!r} is also a column of the part's configuration table, whose rows keep their values ({held}): activating a row "
                             f"sets the parameter back to them. The active row is {rows.get('active')!r}; config.update_from_design in the part "
                             "writes the new value into it")
        if notes:
            out["warnings"] = notes
        part.save()
        return out
    finally:
        if not was_open:
            ws.close(part.name)


def _check_links(linked: dict, plan: dict, blocked: list) -> None:
    """The assembly has read the parts again, or an error."""
    stale = {w["component"]: w["error"] for w in blocked}
    for file in plan:
        for link in linked[file]:
            if link["name"] in stale:
                raise ValueError(f"nothing was changed: the assembly could not read {file.name} again: {stale[link['name']]}")


def _elsewhere(ws, doc, files) -> list[str]:
    """Other assemblies that still show the old parts, the inner ones first (update them in this order): open ones by name, and the
    files of subassemblies at any depth."""
    open_docs = {d.path.resolve(): d for d in ws.file_docs() if d.kind == ASSEMBLY and not d.dead()}
    seen, out = {doc.path.resolve()}, []

    def inner(meta):
        for sub in (meta.get("subassemblies") or {}).values():
            path = Path(sub["file"]).resolve() if sub.get("file") else None
            if path in seen or path is None or not {Path(p["file"]).resolve() for p in sub.get("parts", {}).values() if p.get("file")} & files:
                continue
            seen.add(path)
            if path in open_docs:
                inner(open_docs[path].metadata())
                out.append(open_docs[path].name)
                continue
            try:
                inner(interference._file_metadata(ws, path))
            except Exception:  # noqa: BLE001 - a missing or damaged file: update_links names it, here it is listed as it is
                pass
            out.append(str(path))

    inner(doc.metadata())
    for path, d in open_docs.items():
        if path not in seen and set(_linked(d)) & files:
            seen.add(path)
            inner(d.metadata())
            out.append(d.name)
    return out


def set_variables(ws, doc, values: dict | None = None, bind: list | None = None, unbind: list | None = None, overwrite: bool = False) -> dict:
    """Change the table and bring the parts and the assembly in line with it, all or nothing. Without `values`, `bind` and `unbind`
    every variable is applied again."""
    table = copy.deepcopy(doc.metadata().get("variables") or {})
    linked = _linked(doc)
    for entry in unbind or []:
        _unbind(doc, table, entry)
    names = []
    for name, value in (values or {}).items():
        if not name.strip() or name != name.strip():
            raise ValueError(f"{name!r} is not a variable name")
        if value is None:
            if name not in table:
                raise ValueError(f"no variable {name!r} (there are: {', '.join(table) or 'none'})")
            del table[name]
            continue
        table.setdefault(name, {"bindings": []})["expression"] = _expression(doc.session, name, value)[0]
        names.append(name)
    names += [_bind(doc, table, linked, entry) for entry in bind or []]
    if not (values or bind or unbind):
        names = list(table)
    names = list(dict.fromkeys(names))
    units = {n: _expression(doc.session, n, table[n]["expression"])[1] for n in names}
    plan = _plan(ws, doc, table, names, linked, units, overwrite)

    clean = not doc.dirty()
    out = {"variables": {n: v["expression"] for n, v in table.items()}, "parts": []}
    with bolted._rollback_guard(ws, doc, [doc.path, *plan]):
        for file, bound in plan.items():
            done = _write(ws, file, bound)
            if done:
                out["parts"].append(done)
        meta = doc.metadata()
        meta["variables"] = table
        doc.set_metadata(meta)
        if plan:
            report = links.update_links(ws, doc)
            _check_links(linked, plan, [w for w in report["warnings"] if w.get("status") == "link_blocked"])
            out["warnings"] = report["warnings"]
        if clean:
            doc.save()
    out["saved"] = clean
    if not clean:
        out["note"] = f"{doc.name!r} had unsaved changes before, so it was not saved: save_document it, the parts are saved"
    others = _elsewhere(ws, doc, {Path(p["file"]) for p in out["parts"]})
    if others:
        out["also_update"] = others
    return out


def list_variables(ws, doc) -> dict:
    """The table with the state of every bound parameter. Changes nothing."""
    table = doc.metadata().get("variables") or {}
    linked, occs, own = _linked(doc), {}, _own_values(ws, doc) if table else {}
    comps = doc.session.cmd("component.list")["components"]
    places = _placements(comps)
    for c in comps:
        occs[c["id"]] = sorted({path for o in c.get("occurrences", []) for path, _ in places.get(o["id"], [])})
    states, out = {}, []
    for name, var in table.items():
        rows = []
        for b in var["bindings"]:
            file = Path(b["file"]).resolve()
            row = {"file": str(file), "parameter": b["parameter"], "occurrences": [n for ln in linked.get(file, []) for n in occs.get(ln["component"], [])]}
            rows.append(row)
            if not file.is_file():
                row["status"] = "file_missing"
                continue
            if file not in states:
                live = doc_of([d for d in ws.file_docs() if not d.dead()], file)
                live = live if live is not None and live.dirty() else None
                try:
                    states[file] = {**_read(ws, file, live.session if live else None), "unsaved_in": live.name if live else None}
                except Exception as e:  # noqa: BLE001 - one damaged file must not hide the rest of the table
                    states[file] = {"error": str(e)}
            state = states[file]
            if "error" in state:
                row.update(status="unreadable", error=state["error"])
                continue
            if state["unsaved_in"]:
                row["unsaved_in"] = state["unsaved_in"]
            p = state["parameters"].get(b["parameter"])
            if p is None:
                row["status"] = "parameter_missing"
                continue
            row["value"] = p["expression"]
            changed = _by_hand(b, p)
            other = _overridden(b["parameter"], linked.get(file, []), own, state["columns"])
            old = any(ln.get("changed") for ln in linked.get(file, []))
            row["status"] = ("not_in_assembly" if file not in linked else "changed" if changed else "overridden" if other
                             else "outdated" if old else "ok")
            if changed or other:
                row["note"] = "; ".join(filter(None, (changed, other)))
            if old:
                row["outdated"] = "the assembly shows an older state of this file: update_links"
        out.append({"name": name, "value": var["expression"], "bindings": rows})
    return {"variables": out, "status": "ok" if all(r["status"] == "ok" for v in out for r in v["bindings"]) else "attention"}

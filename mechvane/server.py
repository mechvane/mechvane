"""Mechvane MCP server: parts and assemblies as separate files, Inventor-style browser,
sketch ownership and joint checks across file boundaries. Run: python3 -m mechvane"""

import base64
import functools
import io
import os
from pathlib import Path
import re
import struct

from mcp.server.fastmcp import FastMCP, Image

from . import bom, bolted, buch, design_rules, drawing_check, step_import, modeling, geometry as g, interference, iso286, joint_fit, katalog, katalog_lookup, katalog_suche, links, motion, query, sc_errors, script_scope, sketch_rule, sources, standard_parts, state_delta, themen, tolerance_stack as tol_stack, tree, variables, tolerance_chain as tol_chain, multiply, shaft_calc
from .documents import ASSEMBLY, PART, Document, Workspace, check_windows_writable, doc_of, reload_windows, same_file
from .solidcraft import SolidCraftError

mcp = FastMCP(
    "mechvane",
    instructions=(
        "Inventor-style CAD on SolidCraft. Parts and assemblies are separate .solidcraft files, each open "
        "document has its own SolidCraft session. Build parts with run(document, commands) using SolidCraft "
        "command ids (as the solidcraft MCP batch tool takes them), which in parts also returns a state "
        "delta and warnings after each step (run_script runs a whole build as one TypeScript with checks and dry_run); or generate parametric standard parts "
        "with standard_part (see list_standard_parts); a sketch used by one feature is kept directly before "
        "it. Keep the design intent: when a request names a relation (in the middle of a face, 10 mm from an "
        "edge, flush, concentric, equal, symmetric), build it as sketch constraints on projected edges "
        "(sketch.project, sketch.constraint.midpoint, dimensions to the projected line), never as computed "
        "coordinates, so it still holds when the part changes. Put parts into an assembly with insert_part, join them with add_joint "
        "(pass as_built=True when parts are already positioned so they stay where they are) and change them with "
        "edit_joint or delete_joint (not raw joint.create, joint.as_built or joint.edit, so Mechvane can check the joint "
        "later); for a rule between faces (mate, flush, concentric, angle ...) use add_constraint and edit_constraint, and after changing a part file call update_links: it reports joints that moved to another "
        "face. Save with save_document. To inspect or repair a part before a feature, roll there with "
        "part_end(document, before=feature) and back with part_end(document). For holes and screws use bolted_connection; "
        "check a part with check_design (pass material, or assign one in SolidCraft; values carry their sources); "
        "export with export_gltf for Blender or the web; visually inspect with verify_view (when adding a feature in a "
        "new place, after errors, or before finishing; not after every step). Lengths in mm."
    ),
)


def _autosave_tool(*args, **kwargs):
    """mcp.tool that, with MECHVANE_AUTOSAVE=1, saves every changed open document after each call,
    so an agent's turn ends with everything on disk."""
    register = _mcp_tool(*args, **kwargs)

    def deco(fn):
        @functools.wraps(fn)
        def wrapped(*a, **k):
            try:
                return fn(*a, **k)
            finally:
                if os.environ.get("MECHVANE_AUTOSAVE") == "1":
                    for doc in list(ws.docs.values()):
                        # the user saves the window's design; a dead session has nothing left to save (list_documents shows it)
                        if not getattr(doc, "window", False) and not doc.dead() and doc.dirty():
                            doc.save()
        return register(wrapped)
    return deco


_mcp_tool, mcp.tool = mcp.tool, _autosave_tool
ws = Workspace(os.environ.get("MECHVANE_WORKSPACE") or os.environ.get("INVENTA_WORKSPACE")
               or os.path.join(os.getcwd(), "workspace"))


@mcp.tool()
def new_part(name: str, path: str | None = None, overwrite: bool = False) -> dict:
    """Create and save an empty part file (default <workspace>/<name>.solidcraft).
    Pass overwrite=True to overwrite an existing file on disk (never the file of an open document)."""
    return ws.new(PART, name, path, overwrite=overwrite).info()


@mcp.tool()
@sc_errors.explained
def import_step(source: str, name: str | None = None, path: str | None = None, overwrite: bool = False,
                up: str = "z", split: bool = False) -> dict:
    """Make a part or assembly file from a STEP (or IGES, FreeCAD, Rhino) file and keep it open: a fixed body without
    history, e.g. a bought-in part to insert into an assembly with insert_part, or a part to measure and
    check. source is absolute or relative to the project folder; up="y" turns a file with Y up so that Y
    becomes Z. When split=True, a file with multiple bodies is imported as an assembly with individual part files
    for each body. Returns the document info and bodies/parts with volume and bounding box."""
    return step_import.import_step(ws, source, name=name, path=path, overwrite=overwrite, up=up, split=split)


@mcp.tool()
@sc_errors.explained
def standard_part(norm: str, size: str, length: float | None = None,
                  name: str | None = None, path: str | None = None,
                  overwrite: bool = False) -> dict:
    """Create, save and keep open a parametric standard part file (norms: ISO 4762, ISO 10642, ISO 4017,
    ISO 4032, ISO 7089, Ruthex, DIN 625 bearings 623 to 627, 608, 609, 6000 to 6005; length in mm is required for
    ISO 4762, ISO 10642 and ISO 4017). Coarse threads only. A DIN name (DIN 912, 933, 934, 7991, 125) gives the ISO part;
    where the DIN dimensions differ, the answer says so in `warnings`.
    Pass overwrite=True to replace an existing file on disk."""
    return _compact(standard_parts.create(ws, norm, size, length=length, name=name, path=path,
                                          overwrite=overwrite))


@mcp.tool()
def list_standard_parts(norm: str | None = None) -> dict:
    """List supported standard part norms and sizes, or the full dimension table for one norm."""
    return standard_parts.catalog(norm)


@mcp.tool()
def iso_fit(nominal: float, fit: str) -> dict:
    """ISO 286 limits for one tolerance class ('H7', 'k6') or a fit ('H7/k6') at a nominal size in mm.
    A fit reports min/max clearance in µm (negative = interference) and its kind; `katalog` lists
    catalog entries (usage notes, e.g. bearing seats) that mention the classes."""
    out = iso286.fit(nominal, fit) if "/" in fit else iso286.limits(nominal, fit)
    terms = [t.strip() for t in fit.split("/")]
    try:
        entries = katalog.load(include_private=False)
    except FileNotFoundError:  # the limits do not need the catalog
        entries = []
    # entries naming the whole fit first, and few of them: H7 alone stands in dozens (#423)
    found = [(-sum(bool(re.search(rf"\b{re.escape(t)}\b", e["aussage"])) for t in terms), e) for e in entries]
    found = sorted((x for x in found if x[0]), key=lambda x: x[0])
    out["katalog"] = [{"id": e["id"], "aussage": katalog_suche._short(e["aussage"], 200)} for _, e in found[:6]]
    if len(found) > 6:
        out["katalog_weitere"] = f"{len(found) - 6} more entries mention it: knowledge_search"
    return out


@mcp.tool()
def tolerance_stack(links: list[dict], spec: dict | None = None, samples: int = 100000, seed: int = 1) -> dict:
    """1-D linear tolerance stack-up (worst-case, RSS and Monte-Carlo) for a closing dimension (gap, protrusion).
    Each link in `links` takes `name`, `nominal` (mm, > 0), `direction` (1 or -1, default 1) and exactly one
    tolerance: `tol` (±mm), `upper` and `lower` (signed deviations in mm), or `fit` (one ISO 286 class such as
    'H7' or 'g6'). Optional per link: `distribution` ('normal', 'uniform', 'triangular'; default 'normal') and
    `cp` (default 1.0, normal only). Optional `spec` (`{"min": ..., "max": ...}` in mm, one side may be omitted)
    checks worst-case compliance and estimates scrap rates (normal distribution and Monte-Carlo)."""
    return tol_stack.analyze(links, spec=spec, samples=samples, seed=seed)


@mcp.tool()
def shaft_calculation(segments: list[dict], bearings: list[dict], loads: list[dict], e_modulus: float | None = None,
                      material: str | None = None, yield_strength: float | None = None, speed_rpm: float | None = None,
                      notches: list[dict] | None = None, keys: list[dict] | None = None) -> dict:
    """Stepped shaft on two bearings, from a table (no CAD access): reactions, bending and torsion in two planes, equivalent
    stress per cross-section, deflection, slope at the bearings, key pressure and basic bearing life (ISO 281).
    x runs along the shaft from its left end in mm, y and z across it; forces in N and moments in N·m act on the shaft.
    `segments` from left to right: `length`, `d`, optional `bore`. `bearings`, exactly two: `x`, `locating` (true for the one that
    takes axial force), for the life also `type` ('ball'/'roller') and `c` (dynamic load rating, N), with axial force also `e`,
    `x_factor`, `y_factor` from the maker's tables, and `y1_factor` (Y up to Fa/Fr = e) for double-row or spherical roller bearings. `loads`: `name`, `x` and any of `fx`, `fy`, `fz`, `torque`, `my`, `mz`; the torques
    must add up to 0, and an axial force beside the axis needs its moment as my/mz. Give `e_modulus` (MPa) or `material` (catalog
    name such as 'C45'); `yield_strength` (MPa) adds a safety against yield, `speed_rpm` the life in hours. `notches`: `x` and your factors
    `k_bending`, `k_torsion`, `k_axial`. `keys`: `load` (whose torque it carries), `b`, `h`, `t1` in mm, `length` and/or
    `p_allow_shaft` with `p_allow_hub` (MPa, give the length it needs), `form` (A, B, AB), `count` (1 or 2), `x` (its middle).
    `not_checked` lists what this leaves open, above all fatigue: pass it on with the result."""
    return shaft_calc.analyze(segments, bearings, loads, e_modulus=e_modulus, material=material, yield_strength=yield_strength,
                              speed_rpm=speed_rpm, notches=notches, keys=keys)


def _entries() -> tuple[list, dict]:
    """The catalog with the user's private entries, and what to tell the agent when their own sources (#594) could not be used."""
    problems: list[str] = []
    entries = katalog.load(include_private=True, validate_entries=False, problems=problems)
    return entries, {"own_sources": p for p in problems if p.startswith(sources.NOT_USED)}


@mcp.tool()
def knowledge_search(question: str, area: str | None = None, material: str | None = None, process: str | None = None,
                     limit: int = 5) -> dict:
    """Search the engineering knowledge catalog (rules and values with sources: screws, threads, fits, bearings, shafts,
    springs, seals, bonding, sheet metal, CNC, 3D printing, injection moulding, materials). Read-only. Ask in German or
    English, with the technical terms and sizes you know ("M8 8.8 tightening torque", "Einschraubtiefe Aluminium").
    `area`: one folder of the catalog (e.g. "schrauben", "passungen"); `material`/`process` drop entries scoped to other
    materials or processes. For exact rows from standard tables (norm + size/key, e.g. DIN 471, DIN 6885-1, VDI 2230-1)
    or material properties of a specific alloy (e.g. 6082, 1.4301), use knowledge_lookup instead. A number in mm also
    finds tables whose size range holds it; read the row itself with knowledge_lookup or knowledge_entry. Each hit gives
    the statement, values with units, scope, check status and one source; `nur_regel`
    marks a rule without values. Hits are candidates: `missing` lists the words of your question a hit does not contain, `weak`
    marks a probable gap; if what you ask about is missing, call knowledge_gap instead of using a neighbouring value. knowledge_entry gives the whole entry and
    its neighbours. No hits: call knowledge_gap."""
    entries, note = _entries()
    return {**katalog_suche.search_tool(question, entries, themen.load(strict=False), area, material, process, limit), **note}


@mcp.tool()
def knowledge_lookup(table: str | None = None, keys: dict | None = None, columns: list[str] | None = None,
                     material: str | None = None, property: str | None = None) -> dict:
    """Exact read-only lookup in structured catalog tables (`table` + `keys`, optional `columns`) or material datasheets
    (`material` + optional `property`).
    - Tables (e.g. DIN 471, DIN 472, DIN 6885-1, ISO 8735, DIN 6799, ISO 2341, DIN ISO 14, ISO 8752, VDI 2230-1 for
      friction 0.14 only):
      returns values with units, matched row, scope, exceptions/row notes and one source. Key names are case-sensitive
      (e.g. `d` != `D`). Missing or conflicting keys prompt instead of guessing. Size not in table -> returns no value
      and marks nearest neighbours (never interpolates or rounds). Ambiguous or unknown norm -> lists matching tables.
      `no_value`: the row exists, the requested column is empty in it.
    - Materials (e.g. `material="6082"`, `property="yield strength"`, or `material="1.4301"`, `property="Zugfestigkeit"`):
      matches strictly by alloy designation or material number (never generic words like Aluminium/Edelstahl/Stahl/AISI,
      never returns a related alloy's value). Always includes condition (`zustand`) and size limits (`massgrenzen`)."""
    entries, note = _entries()
    return {**katalog_lookup.lookup(table=table, keys=keys, columns=columns, material=material, property=property, entries=entries), **note}


@mcp.tool()
def knowledge_entry(id: str) -> dict:
    """One entry of the knowledge catalog in full (statement, reasoning, exceptions, all values, scope, sources with short
    quotes) and its direct neighbours in both directions: `gilt_fuer`, `leitet_ab`, `widerspricht` (compare before use),
    `ersetzt` (use the replacing entry). Cite the source, not the catalog."""
    entries, note = _entries()
    out = katalog_suche.full_entry(id, entries, katalog_suche.areas().get(id))
    if out is None:
        hits = katalog_suche.suche(id.replace("_", " "), entries, 5, min_coverage=0, min_score=0)
        return {"error": f"no entry {id!r}", "similar": [h["id"] for h in hits], **note}
    return {**out, **note}


@mcp.tool()
def knowledge_gap(question: str, wanted_values: list[str] | None = None, material: str | None = None,
                  process: str | None = None, context: str = "", topic: str | None = None) -> dict:
    """Report that the knowledge catalog has no answer to an engineering question (ADR 0005). Search with
    knowledge_search first; call this when it found nothing that settles the question, before answering from general
    knowledge.
    `wanted_values`: quantities you need, e.g. ["zulässige Dehnung %", "Federrate N/mm"]. `context`: what you were doing;
    it stays in the private local gap file and is never published. `topic`: id of an existing dossier this belongs to,
    or a new snake_case id you propose. Returns matching catalog entries and dossiers (check them first: reuse a dossier
    id instead of inventing a new one) and whether this week's cap still allows a new dossier."""
    dossiers = themen.load(strict=False)  # a broken dossier file must not stop the report
    known = {d["id"] for d in dossiers}
    cap = themen.deckel()
    status = None
    if topic and topic not in known and cap["frei"] == 0:
        status = "wartet"
    gb = {k: [v] for k, v in (("werkstoff", material), ("verfahren", process)) if v}
    rec = themen.melden(question, [{"name": w} for w in (wanted_values or [])], gb, context, topic, status)
    out = {"gap": rec["id"], "status": rec["status"],
           "catalog": [{"id": h["id"], "aussage": katalog_suche._short(h["aussage"], 200), "treffer": h["score"],
                        **({"privat": True} if h["privat"] else {})} for h in _gap_hits(question)],
           "dossiers": themen.kandidaten(question, dossiers), "cap": cap}
    if status == "wartet":
        out["note"] = f"weekly cap of {cap['deckel']} new dossiers reached: the gap waits; work on an existing dossier or tell the user"
    elif topic and topic in known:
        out["note"] = f"linked to dossier {topic}; see knowledge_topic for its open questions"
    return out


def _gap_hits(question: str) -> list:
    entries = katalog.load(include_private=True, validate_entries=False)
    by_id = {e["id"]: e for e in entries}
    return [{"id": r["id"], "aussage": by_id[r["id"]]["aussage"], "score": r["score"], "privat": bool(by_id[r["id"]].get("_privat"))}
            for r in katalog_suche.suche(question, entries, 5, min_score=0)]


@mcp.tool()
def knowledge_topic(topic: str | None = None) -> dict:
    """Read a topic dossier of the knowledge catalog with its derived maturity (angelegt, ueberblick, kennwerte,
    zweitquelle, verdrahtet) and its open guiding questions; without `topic`, list all dossiers with their maturity."""
    dossiers = themen.load(strict=False)
    eintraege = katalog.load(validate_entries=False)
    if topic is None:
        return {"dossiers": [{"id": d["id"], "titel": d["titel"], "reifegrad": themen.reifegrad(d, eintraege)["name"],
                              "offen": sum(q["status"] == "offen" for q in d["leitfragen"])} for d in dossiers]}
    d = next((x for x in dossiers if x["id"] == topic), None)
    if d is None:
        return {"error": f"no dossier {topic!r}", "dossiers": [x["id"] for x in dossiers]}
    by_id = {e["id"]: e for e in eintraege}
    return {"id": d["id"], "titel": d["titel"], "bereich": d["bereich"], "reifegrad": themen.reifegrad(d, eintraege),
            "leitfragen": [{**{k: q[k] for k in ("id", "frage", "art", "status", "notiz") if q.get(k)},
                            "eintraege": [{"id": x, "aussage": katalog_suche._short(by_id[x]["aussage"], 200)} for x in q["eintraege"] if x in by_id]}
                           for q in d["leitfragen"]],
            "verdrahtet_in": d["verdrahtet_in"], "siehe_auch": d["siehe_auch"]}


@mcp.tool()
def book_search(query: str, limit: int = 5) -> dict:
    """Search the user's own engineering books (private, only when MECHVANE_BOOK_DIR is set up with a cleared work).
    Returns pages best first with printed page number, running head (chapter) and a short passage.
    The books are German: search with German technical terms, short and specific (e.g. "Kehlnaht Mindestdicke",
    "Passfeder Nut Toleranz", "Spannmoment M8 8.8"). The book has its own words: when the hits miss, try its synonym
    (Einschraublänge for Einschraubtiefe, Spannmoment for Anziehdrehmoment, Knicksicherheit for Knickung); tables are
    named "TB <chapter>-<n>". Read a whole page with book_page.
    Cite as work, edition and page. A value from a book may guide a design; for the public catalog it needs a free source."""
    return buch.search(query, limit)


@mcp.tool()
def book_page(page: int | None = None, pdf_page: int | None = None, book: str | None = None) -> dict:
    """Text of one page of the user's private book (see book_search), by printed page number or by PDF page. `book`: the
    `buch` id of a search hit when more than one book is set up (default the first)."""
    return buch.page(seite=page, pdf=pdf_page, book=book)


@mcp.tool()
def new_assembly(name: str, path: str | None = None, overwrite: bool = False) -> dict:
    """Create and save an empty assembly file.
    Pass overwrite=True to overwrite an existing file on disk (never the file of an open document)."""
    return ws.new(ASSEMBLY, name, path, overwrite=overwrite).info()


@mcp.tool()
def open_document(path: str, name: str | None = None) -> dict:
    """Open a part or assembly file (paths relative to the workspace). Is the file open here already, you get that
    document; if its SolidCraft session was lost (crash, timeout), the saved file is loaded again and `warning` says so."""
    doc = ws.open(path, name, replace_dead=True)
    out = doc.info()
    if getattr(doc, "replaced", None):  # said once
        out["warning"] = (f"the SolidCraft session of {doc.replaced!r} was lost: this is the file as last saved, changes made "
                          "after that are gone")
        doc.replaced = None
    return out


@mcp.tool()
def connect_window(name: str = "window", address: str = "auto") -> dict:
    """Work on the design open in the running SolidCraft window, as document `name` (the other tools take it as
    `document`). address "auto" finds the window (several windows: give "127.0.0.1:PORT"). The design is the
    user's: new_part, open_document and save_document never replace or save it, the user saves in the app.
    Mechvane's changes show in the window; close_document only disconnects."""
    return ws.connect_window(name, address).info()


@mcp.tool()
def list_documents() -> dict:
    """The open documents and the workspace folder. `session_lost`: that document's SolidCraft process is gone."""
    return {"workspace": str(ws.root), "documents": [d.info() for d in ws.docs.values()]}


@mcp.tool()
def save_document(document: str, path: str | None = None) -> dict:
    """Save a document to its file. A part rolled back with part_end is saved as it is, marker included
    (as in Inventor). With `path` (a new file in the workspace) the document is saved there and goes on in that
    file; the old file stays as it is. That also keeps changes when the old file was changed by someone else."""
    if path is not None:
        return ws.save_as(document, path).info()
    doc = ws.get(document)
    doc.save()
    return doc.info()


@mcp.tool()
def part_end(document: str, before: str | None = None) -> dict:
    """Move the end-of-part marker before a feature, or to the end of the history (before=None).
    Returns position, features behind (suppressed), current volume and bounding box."""
    doc = ws.get(document, PART)
    insp = doc.session.cmd("document.inspect")
    tl = insp.get("timeline", [])
    if before is None:
        doc.session.cmd("timeline.roll_to", {})
        pos = len(tl)
        behind = []
    else:
        idx = None
        for i, f in enumerate(tl):
            if f.get("name") == before or str(f.get("id")) == str(before):
                idx = i
                break
        if idx is None:
            raise ValueError(f"feature {before!r} not found in {document!r}")
        doc.session.cmd("timeline.roll_to", {"position": idx})
        pos = idx
        behind = [f["name"] for f in tl[idx:]]

    snap = state_delta.snapshot(doc.session)
    return {
        "document": document,
        "position": pos,
        "total_features": len(tl),
        "before": before,
        "rolled_back": behind,
        "volume_mm3": snap.get("volume_mm3", 0.0),
        "bbox": snap.get("bbox"),
        "bodies": snap.get("bodies", 0),
    }


@mcp.tool()
def close_document(document: str, discard: bool = False) -> dict:
    """Close an open document without saving. If the document has unsaved changes,
    raises an error unless discard=True. Also drops a document whose SolidCraft session was lost (discard=True)."""
    doc = ws.docs.get(document) or ws.get(document)  # no reload check: closing is how to drop a stale copy
    if getattr(doc, "window", False):
        ws.close(document)  # the user's design stays open in the app
        return {"closed": document, "note": "disconnected; the design stays open in the window"}
    gone = doc.dead()
    if discard:  # nothing to ask, the session may be dead or hang
        ws.close(document)
        return {"closed": document, **({"note": f"its SolidCraft session was lost: {doc.path.name} is as last saved"} if gone else {})}
    if gone:
        raise ValueError(gone)
    if doc.dirty():
        raise ValueError(
            f"document {document!r} has unsaved changes; call save_document({document!r}) first or pass discard=True"
        )
    ws.close(document)
    return {"closed": document}


_compact = modeling.compact


# The design in the window is the user's: only commands that model, query or check it pass (a positive list, so a
# command added in a later SolidCraft release stays refused until it is looked at). Batch steps that name a tool
# (save, open, new_design, export, undo ...) and anything that reads or writes files are refused (#181 review).
WINDOW_ALLOWED = ("solid.", "sketch.", "construct.", "surface.", "timeline.", "inspect.", "appearance.", "material.",
                  "sheet.", "plastic.", "model.", "body.", "face.", "mesh.", "expr.", "parameters.", "joint.", "contact.",
                  "occurrence.", "assembly.", "explode.", "note.", "motion.", "component.")
WINDOW_REFUSED = ("sketch.insert_dxf", "sketch.insert_svg", "sketch.export_dxf", "sketch.export_svg", "sheet.export_dxf",
                  "sheet.export_bend_table", "parameters.export", "parameters.import", "motion.export",
                  "component.insert_design", "component.replace_with_link", "component.extract", "component.relink",
                  "component.paste_from_design", "component.edit_in_place", "component.finish_edit",
                  "component.update_links", "component.break_link", "timeline.export_script", "assembly.bom",
                  "component.save_part", "component.split_all", "component.link_mode", "component.set_link_parameters",
                  "assembly.propagate", "inspect.where_used", "inspect.compare_picture")
WINDOW_DOCUMENT_READS = ("document.inspect", "document.metadata", "document.list", "document.revision")
WINDOW_TOOL_STEPS = ("set_parameter", "measure", "inspect_design", "list_commands", "describe_command")
WINDOW_PATH_IS_FILE = ("inspect.compare", "sketch.drawing_bounds", "sketch.insert_airfoil")  # else `path` may be geometry
_FILE_KEYS = ("file", "files", "dir", "folder", "directory", "filename", "output_path")
_FILE_VALUE = re.compile(r"[/\\]|^~|\.(sc|solidcraft|step|stp|stl|3mf|obj|dxf|svg|json|png|jpe?g|gif|csv|txt|pdf|urdf|glb|gltf|wasm|zip|ttf|otf|ttc)$",
                         re.IGNORECASE)  # a feature name such as "Profil.v2" is not a file (#190)


def _has_string(value):
    """True if value is a non-empty string or a list/tuple/dict containing one (e.g. `files: ["/tmp/a.sc"]`,
    `file: {"name": "a.sc"}`); numbers and number vectors (`[0, 0, 1]`, `{"x": 0, "y": 0, "z": 1}`) are not."""
    if isinstance(value, str):
        return bool(value)
    if isinstance(value, (list, tuple)):
        return any(_has_string(item) for item in value)
    if isinstance(value, dict):
        return any(_has_string(item) for item in value.values())
    return False


def _file_param(params):
    """A parameter that names a file or folder: a key such as `file`/`dir` holding a non-empty string or a
    list/tuple/object containing one, or a `path`/`out`/`font` string that looks like one (`solid.sweep` and the
    like take a geometric `path`, which is not a file, and a font has a name). Number vectors such as `axis: {"dir": [0, 0, 1]}`
    are not file paths (#252)."""
    if isinstance(params, dict):
        for k, v in params.items():
            if k.lower() in _FILE_KEYS and (v is True or _has_string(v)):  # `files: true` makes sketch.update_references read linked files
                return k
            if k.lower() in ("path", "paths", "out", "output", "font") and isinstance(v, str) and _FILE_VALUE.search(v):
                return k
            hit = _file_param(v)
            if hit:
                return hit
    elif isinstance(params, list):
        for v in params:
            hit = _file_param(v)
            if hit:
                return hit
    return None


def _window_refusal(name, params):
    if not isinstance(name, str) or not name:
        return f"{name!r} is not a command name"
    name = _command_name(name)
    if name == "execute":  # a batch step that wraps one command
        inner = params if isinstance(params, dict) else {}
        return _window_refusal(inner.get("command"), inner.get("params"))
    if "." not in name:
        if name not in WINDOW_TOOL_STEPS:
            return f"the batch step {name!r} could replace, save or export the user's design"
    elif name in WINDOW_DOCUMENT_READS:
        pass
    elif not name.startswith(WINDOW_ALLOWED) or name.startswith(WINDOW_REFUSED):
        return f"{name!r} could replace, save or close the user's design, or reach files"
    key = "path" if name in WINDOW_PATH_IS_FILE and isinstance(params, dict) and _has_string(params.get("path")) else _file_param(params)
    if key:
        return f"{name!r} names a file or folder ({key!r})"
    return None


def _window_guard(doc, commands):
    if not getattr(doc, "window", False):
        return
    for c in commands:
        if isinstance(c, str):
            name, params = c, None
        elif isinstance(c, dict):
            name, params = c.get("command"), c.get("params")
        else:
            name, params = c, None
        why = _window_refusal(name, params)
        if why:
            raise ValueError(f"refused on {doc.name!r}, the design in the open SolidCraft window: {why} "
                             "(the user saves, opens and exports in the app)")


# Steps that put another design into the session: `document` would then name a design that is not its file, and the next
# save_document would write that design over the file (#395).
_SWAPS_DESIGN = ("open", "new_design", "doc.open", "doc.recover", "document.open", "document.activate", "document.close",
                 "file.new", "file.open", "file.import", "file.revert_saved")


def _command_name(name):
    """A command name as SolidCraft reads it: "File.New " runs as file.new (#431)."""
    return name.strip().lower() if isinstance(name, str) else name


def _swap_guard(doc, commands):
    for c in commands:
        name = _command_name(c.get("command") if isinstance(c, dict) else c)
        params = c.get("params") if isinstance(c, dict) else None
        while name == "execute" and isinstance(params, dict):
            name, params = _command_name(params.get("command")), params.get("params")
        if name in _SWAPS_DESIGN:
            raise ValueError(f"{name!r} would replace the design of {doc.name!r}, and the next save would overwrite its file: use "
                             "open_document, new_part, new_assembly or import_step for another design; "
                             "close_document(discard=True) and open_document go back to the saved file")


def _save_steps_guard(doc, commands):
    """A batch step that saves to a file a connected SolidCraft window shows goes through the same check as
    save_document: never over unsaved work in the window (#190)."""
    targets = []
    for c in commands:
        if not isinstance(c, dict):
            continue
        step, name, params = c, _command_name(c.get("command")), c.get("params") or {}
        while name == "execute" and isinstance(params, dict):
            step, name, params = params, _command_name(params.get("command")), params.get("params") or {}
        if name in ("save", "file.save", "file.save_as", "component.extract"):
            path = params.get("path") if isinstance(params, dict) else None
            target = Path(path) if path else (getattr(doc, "path", None) if name != "component.extract" else None)
            if target is not None and not getattr(doc, "window", False):
                if name == "component.extract":  # SolidCraft would replace the file under the document that has it open (#430)
                    ws.check_target(target, overwrite=True)
                own = getattr(doc, "path", None)
                if name in ("save", "file.save", "file.save_as") and isinstance(doc, Document) and own is not None and Path(target).resolve() != Path(own).resolve():
                    # SolidCraft goes on in the new file: the document's own file would stay old without a word (#395)
                    raise ValueError(f"{name!r} to another file would leave {doc.name!r} pointing at that file: use "
                                     "save_document(document, path=...) to go on in a new file")
                if own is not None and Path(target).resolve() == Path(own).resolve():
                    cur = doc.disk_mtime()
                    if doc.mtime is not None and cur is not None and cur != doc.mtime:
                        raise ValueError(f"{Path(own).name} changed on disk since {doc.name!r} was loaded here "
                                         "(saved in the SolidCraft app?): close_document it and open it again")
                    if getattr(doc, "file_put_back", False):
                        params["overwrite"] = True  # as Document.save: a rollback wrote the file, no other program (#399)
                        step["params"] = params
                check_windows_writable(target)
                targets.append(target)
    return targets


@mcp.tool()
def run(document: str, commands: list[dict], verbose: bool = False) -> dict:
    """Run SolidCraft commands ([{command, params}]) in a document, all or nothing. In a part, owned
    sketches are then moved directly before their feature, and a delta report (volume, bounding box,
    body count and warnings) is returned. The reply leaves out empty fields and timings unless verbose.
    A failed step leaves the document as it was, also its file when a save step came before; its error has a
    line "Where: …" naming the edge or face it was aimed at, the feature in the way with distance and point, and the largest size that fits. A
    change that makes a later feature fail succeeds and lists that feature in feature_errors (with
    where): fix it or take the change back before going on. A query reply too long for an agent is cut with a note."""
    doc = ws.get(document)
    _window_guard(doc, commands)
    _swap_guard(doc, commands)
    written = _save_steps_guard(doc, commands)
    held = {p: p.read_bytes() if p.is_file() else None for p in map(Path, written)}
    try:
        out = modeling.run_commands(doc, commands, verbose)
    except Exception as e:
        # a save step before the failing one has written its file, and the rollback only resets the session (#426)
        back, left = _undo_save_steps(held) if modeling.took_back(e) else ([], [])
        _after_save_steps(doc, written)
        if any(p.resolve() == Path(doc.path).resolve() for p in back):
            doc.file_put_back = True
        if left:
            raise sc_errors.ExplainedError(
                f"{e}\nNot taken back: {', '.join(map(str, left))} was written by a step before the failed one and holds that "
                "state in between.", getattr(e, "explanation", None), getattr(e, "location", None)) from e
        raise
    _after_save_steps(doc, written)
    if isinstance(out.get("results"), list):
        out["results"] = modeling.short_queries(out["results"], [c.get("command") for c in commands])
    return out


def _undo_save_steps(held: dict) -> tuple[list, list]:
    """Give files a rolled-back batch wrote their content from before ({path: bytes, None for a new file}).
    Returns (put back, still holding the state in between): a new file is named, not deleted."""
    back, left = [], []
    for p, content in held.items():
        try:
            if not p.is_file() or p.read_bytes() == content:
                continue
            if content is not None:
                tmp = p.with_name(f".{p.name}.restore")
                try:  # a full disk must not leave half a file
                    tmp.write_bytes(content)
                    os.replace(tmp, p)
                finally:
                    tmp.unlink(missing_ok=True)
                back.append(p)
                continue
        except OSError:
            pass
        left.append(p)
    return back, left


def _after_save_steps(doc, written) -> None:
    """As save_document does: a window showing the file follows it, and the document knows its own save (#190, review #193)."""
    for target in written:
        if Path(target).exists():
            reload_windows(target)
            if Path(target).resolve() == Path(doc.path).resolve():
                cur = doc.disk_mtime()
                if cur != doc.mtime:
                    doc.file_put_back = False
                doc.mtime = cur


@mcp.tool()
def run_script(document: str, source: str, dry_run: bool = False, verbose: bool = False) -> dict:
    """Run a TypeScript script in SolidCraft's code mode (0.67+) on a document: every command is a typed
    function (`solid.box({...})`), `expect({bodies, volume_mm3, tol})`, `check(ok, "what")` and a step's
    second argument `{expect: {...}}` verify the model as it goes, and the run stops at the first wrong
    step and takes everything back (a step that breaks a feature stops the script, so no feature_errors). Same
    reply as `run` otherwise (delta, warnings); every run starts with a dry run, so commands that reach files,
    documents or settings (file.*, doc.*, library.*, parts.insert …) are refused; an error names the
    line, the failing step and what was expected (no "Where: …" place). Raw joint commands (joint.create …) are as
    little checked as in `run`: use add_joint and edit_joint.
    dry_run=true runs and measures, returns each step's delta and restores the document: nothing changes.
    No files or windows in a script (use save_document, export_gltf); not on a design in an open window.
    For types ask command `engine.script_types` with {commands: ["solid"]} through run. Keep the design
    intent: relations as sketch constraints and parameters, not computed numbers: a loop's numbers stay fixed
    after the run. Not available on 32-bit Windows and FreeBSD."""
    doc = ws.get(document)
    if getattr(doc, "window", False):
        raise ValueError(f"refused on {doc.name!r}, the design in the open SolidCraft window: scripts could change "
                         "the user's design; use run with single commands")
    if script_scope.reaches_files(source):
        raise ValueError("a script may not use file.*, window.* or app.* commands (save_document and the export "
                         "tools write files)")
    # a dry run first: SolidCraft refuses file commands there however the script reaches them (what the text
    # check above misses), and a script that fails does so before it changes anything
    dry = modeling.dry_run_script(doc, source, verbose)
    if dry_run:
        return dry
    return modeling.run_commands(doc, [], verbose, script=source)


@mcp.tool()
def browser(document: str, groups: bool = False) -> dict:
    """The model browser, Inventor style: a part's features with their sketches and the end-of-part
    marker, or an assembly's parts with their joints under each part. groups=true adds the same
    items as folders (sketches, work features, relations), each with what it belongs to."""
    doc = ws.get(document)
    t = tree.part_tree(doc.session, groups) if doc.kind == PART else tree.assembly_tree(doc.session, groups, base=doc.base_dir)
    return {"text": tree.render(t), "tree": t}


@mcp.tool()
def delete_feature(document: str, feature: str, keep_sketch: bool = False) -> dict:
    """Delete a part feature. Its own sketch (and that sketch's own work plane) goes with it unless
    keep_sketch; whatever something else still needs is kept and listed under `kept`. `deleted` names everything that
    went, also features built on a deleted sketch; `feature_errors` lists later features that fail now; both are in
    `warnings`."""
    doc = ws.get(document, PART)
    out = sketch_rule.delete_with_owned(doc.session, feature, keep_owned=keep_sketch)
    back = modeling.rolled_back(doc)
    if back:  # what stands behind the marker is not evaluated, so it cannot show up as failing
        out.setdefault("warnings", []).append(back["message"])
    return out


@mcp.tool()
@sc_errors.explained
def rename_feature(document: str, feature: str, name: str) -> dict:
    """Rename a part feature or sketch in the timeline. The new name must be 1…128 characters
    and unique among features. Saves nothing: open assemblies whose bolted connections name this hole get the new
    name too and are listed under `save_too`; save them together with the part."""
    name = (name or "").strip()
    if not name or len(name) > 128:
        raise ValueError("name must be 1…128 characters")
    doc = ws.get(document, PART)
    tl = sketch_rule.timeline(doc.session)["timeline"]
    existing = {f["name"] for f in tl}
    if feature not in existing:
        raise KeyError(f"feature {feature!r} not found in {document}")
    if name in existing and name != feature:
        raise ValueError(f"another feature is called {name!r}")
    # before the renaming: a plate can have been exchanged for this part, whose hole of that name need not be the connection's (#499)
    named = [(d, holes) for d in ws.file_docs() if d.kind == ASSEMBLY and (holes := bolted.holes_named(ws, d, doc, feature))]
    r = doc.session.cmd("timeline.rename", {"feature": feature, "name": name})
    follow = []
    for other, holes in named:
        meta = other.metadata()
        for cid, i in holes:
            p = meta["bolted_connections"][cid]["parts"][i]
            if p.get("hole_feature") == feature:
                p["hole_feature"] = name
            if "hole_features" in p:
                p["hole_features"] = [name if f == feature else f for f in p["hole_features"]]
        # not saved: that would write the user's unsaved work in the assembly, and a part closed without
        # saving would leave the file naming a hole that does not exist (#426)
        other.set_metadata(meta)
        follow.append(other.name)
    out = {"feature": feature, "name": name, "result": r}
    if follow:
        out["save_too"] = follow
        out["warnings"] = [f"{', '.join(follow)}: bolted connections now name {name!r}, not saved yet; save with {document}."]
    return out


@mcp.tool()
@sc_errors.explained
def insert_part(assembly: str, part_path: str, name: str | None = None, translate: list[float] | None = None,
                rotate: dict | list | None = None, grounded: bool | None = None) -> dict:
    """Place a part or subassembly file in an assembly. A part is linked directly; a subassembly
    is expanded into a parent component with its linked parts and joints underneath.
    rotate can be {axis: [x,y,z], angle: deg, origin?: [x,y,z]}, [axis, angle], or a 4x4 matrix with the
    translation in the last row. Unknown fields are refused, and a failed insertion leaves nothing behind.
    If grounded is None, the part or subassembly parent is grounded if the assembly has no components yet,
    otherwise not."""
    doc = ws.get(assembly, ASSEMBLY)
    linked = lambda: {ln["component"]: ln.get("file") for ln in doc.session.cmd("component.links").get("links", [])}  # noqa: E731
    before = linked()
    out = links.insert_all_or_nothing(ws, doc, part_path, name=name, translate=translate, rotate=rotate, grounded=grounded)
    back = [b["message"] for b in _rolled_back_parts(f for c, f in linked().items() if c not in before)]
    return {**out, "warnings": [*(out.get("warnings") or []), *back]} if back else out


def _rolled_back_parts(files) -> list[dict]:
    """The parts among `files`, open here or not, that stand before a feature: an assembly takes their file without the
    features behind the marker (#430)."""
    parts = [d for d in ws.file_docs() if d.kind == PART and not d.dead()]
    out, seen = [], []
    for f in sorted({Path(f).resolve() for f in files if f}):
        if any(same_file(f, s) for s in seen):
            continue  # two links can give one file two names: one warning is enough
        seen.append(f)
        d = doc_of(parts, f)
        back = modeling.rolled_back(d) if d else None
        if back:
            name, text = d.name, (f"{back['message']} If it was saved like this, the assembly shows it without them: "
                                  "save it again afterwards and call update_links.")
        else:
            name, text = d.name if d else f.stem, modeling.rolled_back_file(ws, f)
            if text:
                text += (f" save_document({name!r})" if d else f" open_document({str(f)!r}), then part_end and save_document") + " and call update_links."
        if text:
            out.append({"joint": None, "connection": None, "status": "part_rolled_back", "part": name, "message": f"{name}: {text}"})
    return out


@mcp.tool()
@sc_errors.explained
def add_joint(assembly: str, params: dict, as_built: bool = False) -> dict:
    """Create a joint (params as SolidCraft joint.create takes them, `name` required) and record which
    part face each side sits on, so update_links can check it later.
    With as_built=True (joint.as_built: type, a, b as occurrence names, optional at, name required), joins
    parts where they already sit without moving or rotating them."""
    doc = ws.get(assembly, ASSEMBLY)
    return modeling.add_joint(ws, doc, params, as_built=as_built)


@mcp.tool()
@sc_errors.explained
def edit_joint(assembly: str, joint: str, params: dict) -> dict:
    """Change a joint (params as SolidCraft joint.edit takes them, e.g. flip, offset, a, b) and record
    its part faces again."""
    doc = ws.get(assembly, ASSEMBLY)
    return modeling.edit_joint(ws, doc, joint, params)


@mcp.tool()
@sc_errors.explained
def multiply_part(assembly: str, occurrence: str, at: list[list[float]] | None = None, preview: bool = False) -> dict:
    """Put a placed part (pin, bush, foot ...), with its joint, on every equal place of the part it is joined to. The template
    `occurrence` has exactly one joint, on a round hole or a round stud. Equal means the same diameters, depth, steps, thread and direction;
    each copy is the template moved, not turned, and its joint keeps type, offset, angle, values and limits and is followed by update_links and
    check_joints. Returns `placed` (occurrence, joint, `at`), `occupied` (`by` which parts) and `different` (places of the same diameter
    that do not match, and `why`). `at` [[x, y, z], ...] takes only the places at these points; preview=True changes nothing and
    lists the `free` ones. All or nothing. `collisions`: what the placed copies run into and the template does not (not known in a
    preview); they stay placed, delete or move them. Screws belong in bolted_connection."""
    return multiply.multiply(ws, ws.get(assembly, ASSEMBLY), occurrence, at, preview)


@mcp.tool()
@sc_errors.explained
def add_constraint(assembly: str, params: dict) -> dict:
    """Constrain two parts by a rule between a reference on each (params as SolidCraft
    assembly.constraint.create takes them: type mate, flush, distance, concentric, insert, parallel,
    perpendicular, angle, tangent or point_on_axis; a and b as joint origins, e.g. {occurrence, face: [x,y,z]}
    for a plane or {occurrence, circle: [x,y,z]} for a round face; offset, angle, flip, name). b moves.
    Mechvane records the part faces like a joint's, so update_links checks and repairs it; delete it with
    delete_joint."""
    doc = ws.get(assembly, ASSEMBLY)
    return modeling.add_constraint(ws, doc, params)


@mcp.tool()
@sc_errors.explained
def edit_constraint(assembly: str, constraint: str, params: dict) -> dict:
    """Change a constraint's rule, gap (offset), angle, flip, name or suppression (as SolidCraft
    assembly.constraint.edit takes them) and record its part faces again. For other references delete it
    and add a new one."""
    doc = ws.get(assembly, ASSEMBLY)
    return modeling.edit_constraint(ws, doc, constraint, params)


@mcp.tool()
def delete_joint(assembly: str, joint: str) -> dict:
    """Delete a joint and what Mechvane recorded about it."""
    doc = ws.get(assembly, ASSEMBLY)
    doc.session.cmd("joint.delete", {"joint": joint})
    links.forget(doc, joint)
    return {"deleted": joint}


@mcp.tool()
def adopt_joint(assembly: str, joint: str) -> dict:
    """Start checking a joint that was not made with add_joint (made in the app or with raw
    joint.create). update_links reports it when it moves; repair needs add_joint's parameters."""
    doc = ws.get(assembly, ASSEMBLY)
    return modeling.adopt_joint(ws, doc, joint)


@mcp.tool()
@sc_errors.explained
def update_links(assembly: str, repair: bool = False) -> dict:
    """Read the linked part files again, check every joint made with add_joint against its part face,
    and check every bolted connection against its geometric anchor. `warnings` lists joints and bolted
    connections that moved or whose anchor is lost, and parts saved or open while rolled back with part_end; repair=true repairs moved joints and rebuilds moved
    bolted connections at their new anchor position, and those whose plates became thicker or thinner (`stack_changed`) with a
    screw that fits. `hole_missing`: a plate was exchanged for a part without the connection's hole; its `error` says what to do."""
    doc = ws.get(assembly, ASSEMBLY)
    out = links.update_links(ws, doc, repair_moved=repair)
    out["warnings"] += _rolled_back_parts(ln.get("file") for ln in doc.session.cmd("component.links").get("links", []))
    return out


@mcp.tool()
def repair_joint(assembly: str, joint: str) -> dict:
    """Put a moved or broken joint back on its recorded part face."""
    doc = ws.get(assembly, ASSEMBLY)
    after = links.repair(ws, doc, joint)
    st = after[0]["status"] if after else "ok"
    return {"joint": joint, "status": st, "report": after}


@mcp.tool()
def check_joints(assembly: str, fits: dict[str, str] | None = None) -> dict:
    """Check every recorded joint against its part face without updating links, and whether hole and shaft fit on every
    revolute or cylindrical joint (`fits`: tightest pair on the axis, diameters, clearance; `fail` when the shaft is too large).
    Diameters are nominal. Name the ISO 286 fit per joint to judge the tolerances too, also for rigid joints:
    fits={"Shaft in bearing": "H7/g6"}. `not_checked` says why a joint could not be judged."""
    doc = ws.get(assembly, ASSEMBLY)
    return {"joints": links.check(ws, doc), "fits": joint_fit.check(ws, doc, fits)}


@mcp.tool()
@sc_errors.explained
def set_variables(assembly: str, values: dict[str, str | float | int | None] | None = None, bind: list[dict] | None = None,
                  unbind: list[dict] | None = None, overwrite: bool = False) -> dict:
    """Shared variables: one value in the assembly drives user parameters in several part files. `values`: {"wall": "3 mm", "holes": 4}
    (lengths and angles with unit; null removes a variable, the parts keep their value). `bind`: [{"variable": "wall", "part": "Plate:1",
    "parameter": "t"}] (part as an occurrence, in a subassembly "Sub:1/Plate:1"; the parameter takes the variable's value at once);
    `unbind`: [{"part", "parameter"}]. Writes and saves the part files, then update_links: all or nothing, a part that does not build
    leaves everything as it was. Refused while a part is open with unsaved changes, and when a bound parameter was changed in the part
    since (overwrite=True replaces it). With only `assembly` every variable is applied again. `warnings` as in update_links
    (a joint on a face that moved: update_links with repair=true puts it back); `also_update`: other assemblies that still show the old parts. The assembly is saved unless it had unsaved changes before."""
    return variables.set_variables(ws, ws.get(assembly, ASSEMBLY), values, bind, unbind, overwrite)


@mcp.tool()
def list_variables(assembly: str) -> dict:
    """The assembly's shared variables and the part parameters they drive, each with its value in the part and a status: ok, changed
    (somebody changed it in the part), overridden (the assembly's link sets another value), outdated (the part file is newer than what
    the assembly shows: update_links), parameter_missing, file_missing, not_in_assembly or unreadable. Changes nothing."""
    return variables.list_variables(ws, ws.get(assembly, ASSEMBLY))


@mcp.tool()
@sc_errors.explained
def check_interference(assembly: str, clearance: float = 0.0, tolerance: float = interference.MIN_VOLUME) -> dict:
    """Do the parts of an assembly run into each other where they stand? `collisions`: pairs that share volume (volume, centre, bbox),
    screws that stand on the bottom of their hole or, in a bolted_connection, run past its thread. Threads in their tapped hole and the
    pressed-in inserts of a bolted_connection are `intended`; parts that only touch (up to `tolerance` mm³ in common) are not listed. With `clearance` (mm) also `too_close`: pairs with a smaller gap; parts that touch and the
    fasteners of a bolted_connection are left out. Bolted connections of subassemblies count too. `status`: ok, fail or incomplete (`not_checked` says which pairs could not be measured). Only the current pose is
    checked; check_motion does the same along the way a joint moves."""
    return interference.check(ws, ws.get(assembly, ASSEMBLY), clearance, tolerance)


@mcp.tool()
@sc_errors.explained
def check_motion(assembly: str, joint: str | None = None, range: list[float] | None = None, value: str | None = None,
                 travel: float = motion.TRAVEL, tolerance: float = interference.MIN_VOLUME, seconds: float = motion.SECONDS) -> dict:
    """Do parts run into each other while a joint moves? Drives `joint` (default: every joint that can move, one at a time, the others
    where they stand) through its limits, a full turn for an angle without limits, or `range` [from, to] in degrees or mm (needed for a
    travel without limits; `value` names which one when a joint has several). Each motion has `free` (the range around the start in which
    nothing new collides) and `collisions`: pairs with first_contact, the ranges `between` which they collide and the `worst` pose;
    `at_start` true means they collide before anything moves (a tight fit), `deeper_from` where such a pair then runs into each other further. `stopped`: a limit or closed loop ends the motion earlier. Threads, inserts
    and declared contacts count as in check_interference. Between two poses no part travels more than `travel` mm: something thinner can
    be missed. Works on a copy, the open design does not move. `status`: fail with any collision, else incomplete with anything in `not_checked` (also when `seconds` ran out), else ok."""
    return motion.check(ws, ws.get(assembly, ASSEMBLY), joint, range, value, travel, tolerance, seconds)


@mcp.tool()
@sc_errors.explained
def tolerance_chain(assembly: str, start: dict, end: dict, tolerances: dict | None = None, general: str | None = None,
                    spec: dict | None = None, samples: int = 100000, seed: int = 1) -> dict:
    """Tolerance chain between two parallel flat faces of an assembly, found over the joints: one dimension per part, nominal sizes from
    the model. `start` and `end`: {"occurrence": "Plate:1", "face": name from find}. Call it without `tolerances` first: `chain` lists the
    links and `missing` the tolerances to give, nothing is assumed. `tolerances` per part or joint: ±mm, an ISO 286 class ("h9") or a
    dict as in tolerance_stack; for a joint on a hole and shaft across the direction the fit ("H7/g6") or its play as ±mm; for a joint on
    touching faces optionally the gap, {"lower": 0, "upper": 0.1}. `general`: "ISO 2768-m" or "ISO 2768-f" for parts without their own, only
    when the drawings say so; standard parts always need their own. With everything given `stack` has the result of tolerance_stack, checked against
    `spec`. `distance_is`: gap (the faces look at each other), outside (they look away: an outer size, or parts that overlap) or step.
    Refused with a reason: more than one way over the joints, joints that slide or turn in the direction, faces that are not parallel."""
    return tol_chain.analyze(ws, ws.get(assembly, ASSEMBLY), start, end, tolerances, general, spec, samples, seed)


@mcp.tool()
@sc_errors.explained
def check_parameters(document: str, set: dict) -> dict:
    """Try parameter values on an open document and put the design back (SolidCraft's check_parameters, #108).
    `set` maps parameter names to values ("A": 70, "dh": "8 mm"); at least one. Nothing is kept: the document is
    unchanged afterwards (`restored`: true). Returns `measure` (bodies with volume, bbox, mass; `total`, `body_count`),
    `cylinders` (axis, origin, radius of every cylindrical face: where the holes are), `errors`, `parameter_errors`
    and `warnings`. A variant that cannot be built comes back with `body_count` 0 or fewer/more bodies than the
    base, not always with an error: compare against a run that sets one parameter to its current value.
    Warns when part_end stands before a feature: the features behind it are missing in every value."""
    doc = ws.get(document)
    out = doc.session.tool("check_parameters", {"set": set})
    back = modeling.rolled_back(doc) if doc.kind == PART else None
    if back and isinstance(out, dict):
        out["warnings"] = list(out.get("warnings") or []) + [back["message"]]
    return out


@mcp.tool()
def measure(document: str) -> dict:
    """Volume (mm³), area (mm²), centre of mass and bounding box of every body. Warns when part_end stands before a feature."""
    keep = ("name", "volume_mm3", "area_mm2", "center_of_mass", "bbox", "faces", "edges", "visible")
    doc = ws.get(document)
    bodies = doc.session.cmd("document.inspect", {"measure": True}).get("bodies", [])
    out = [{k: b[k] for k in keep if k in b} for b in bodies]
    if doc.kind == ASSEMBLY:
        # SolidCraft up to 0.49.1 reports assembly bodies in part coordinates: move them into world coordinates. From 0.50.0 they
        # come in world coordinates already (#231). Detect from geometry at runtime so connect mode works when CLI and app differ (#246).
        placed = {t["world_name"]: t for t in query._collect_bodies(doc, None)}
        probe = [
            (b["name"], b["bbox"], placed[b["name"]]["transform"])
            for b in out
            if b.get("bbox") and b["name"] in placed and placed[b["name"]].get("transform")
        ]
        already_world = modeling.bodies_measured_in_world(doc.session, probe)
        for b in out:
            t = placed.get(b["name"])
            if not t or not t["transform"]:
                continue
            b["occurrence"] = t["occurrence"]
            if already_world:
                continue
            m = t["transform"]
            if b.get("center_of_mass"):
                b["center_of_mass"] = g.apply_point(m, b["center_of_mass"])
            if b.get("bbox"):
                lo, hi = b["bbox"]["min"], b["bbox"]["max"]
                corners = [g.apply_point(m, [x, y, z]) for x in (lo[0], hi[0])
                           for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
                b["bbox"] = {"min": [min(c[i] for c in corners) for i in range(3)],
                             "max": [max(c[i] for c in corners) for i in range(3)]}
    back = modeling.rolled_back(doc) if doc.kind == PART else None
    return {"bodies": out, **({"warnings": [back["message"]]} if back else {})}


@mcp.tool()
@sc_errors.explained
def bill_of_materials(assembly: str, path: str | None = None, flat: bool = False) -> dict:
    """Bill of materials (BOM) for an assembly: position, designation, count, file, material (if assigned),
    mass, standard and size for standard parts. With flat=True dissolves subassemblies into their parts;
    with flat=False (default) lists subassemblies as their own rows with nested children.
    If path is given, exports the BOM as a semicolon-separated UTF-8 CSV file."""
    return bom.bill_of_materials(ws, assembly, path=path, flat=flat)


@mcp.tool()
def list_commands(document: str, filter: str | None = None) -> dict:
    """SolidCraft's command catalog; filter matches id, label, tab and panel and gives the parameter docs too
    (without a filter only the ids, since SolidCraft 0.68; a filter with many matches gives ids and labels, narrow it to one
    command id for its parameters)."""
    r = ws.get(document).session.tool("list_commands", {"filter": filter} if filter else {})
    return modeling.short_command_list(r if isinstance(r, dict) else {"commands": r})


@mcp.tool()
def command(document: str, command: str, params: dict | None = None) -> dict:
    """Run one SolidCraft command in a document (queries such as joint.list or document.inspect)."""
    doc = ws.get(document)
    _window_guard(doc, [{"command": command, "params": params}])
    _swap_guard(doc, [{"command": command, "params": params}])
    step = {"command": command, "params": params}
    written = _save_steps_guard(doc, [step])
    try:
        raw = doc.session.cmd(command, step["params"] or {})
    finally:
        _after_save_steps(doc, written)
    r = modeling.short_queries([raw], [command])[0]
    return r if isinstance(r, dict) else {"result": r}


def _save_or_return_png(raw: bytes, path: str | None, ws: Workspace = ws):
    if path is None:
        return Image(data=raw, format="png")
    if not path or not path.strip():
        raise ValueError("give a non-empty file path")
    p = Path(path)
    target = (ws.root / p).resolve() if not p.is_absolute() else p.resolve()
    try:
        rel = target.relative_to(ws.root)
    except ValueError:
        raise ValueError(f"path {path!r} is outside workspace {ws.root}")
    if target.suffix.lower() != ".png":
        raise ValueError(f"screenshot path must end with .png, got {path!r}")
    if target.is_dir():
        raise ValueError(f"path {path!r} is a directory")
    if target.exists():
        with open(target, "rb") as f:
            header = f.read(8)
        if not header.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError(f"cannot overwrite non-PNG file {path!r} with screenshot")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    width, height = 0, 0
    if raw.startswith(b"\x89PNG\r\n\x1a\n") and len(raw) >= 24:
        width, height = struct.unpack(">II", raw[16:24])
    return {
        "path": str(target),
        "rel_path": str(rel),
        "size": len(raw),
        "bytes": len(raw),
        "width": width,
        "height": height,
        "dimensions": [width, height],
    }


def _bounding_box_info(doc) -> tuple[str | None, list[float], list[float]]:
    """Size text, min and max of all bodies; the text is None when the box is not known (no wrong "0 × 0 × 0 mm")."""
    try:
        meas = measure(doc.name)
        bodies = meas.get("bodies", []) if isinstance(meas, dict) else []
        valid_bboxes = [b["bbox"] for b in bodies if b.get("bbox") and "min" in b["bbox"] and "max" in b["bbox"]]
        if valid_bboxes:
            min_pt = [min(b["min"][i] for b in valid_bboxes) for i in range(3)]
            max_pt = [max(b["max"][i] for b in valid_bboxes) for i in range(3)]
            dx = round(max_pt[0] - min_pt[0], 2)
            dy = round(max_pt[1] - min_pt[1], 2)
            dz = round(max_pt[2] - min_pt[2], 2)
            return f"{dx:g} × {dy:g} × {dz:g} mm", min_pt, max_pt
    except Exception:
        pass
    return None, [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]


def _bounding_box_str(doc) -> str | None:
    return _bounding_box_info(doc)[0]


def _view_font(size: int = 14, bold: bool = False):
    from PIL import ImageFont
    paths = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
            "DejaVuSans-Bold.ttf",
            "arialbd.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/TTF/DejaVuSans.ttf",
            "DejaVuSans.ttf",
            "arial.ttf",
        ]
    )
    for p in paths:
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


@mcp.tool()
def screenshot(document: str, view: str = "iso", path: str | None = None):
    """Render a document headless (views: iso, front, top, right, …).
    If path is given, saves the PNG file under this path (relative to the workspace,
    not outside) and returns path, size in bytes and image dimensions instead of the image."""
    doc = ws.get(document)
    r = doc.session.tool("screenshot", _shot_args(doc, view))
    raw = base64.b64decode(r["images"][0]["image"])
    return _save_or_return_png(raw, path, ws)


_WINDOW_VIEWS = {"iso": "view.isometric", "front": "view.front", "top": "view.top", "right": "view.right",
                 "left": "view.left", "back": "view.back", "bottom": "view.bottom", "home": "view.home"}


def _shot_args(doc, view):
    """Screenshot arguments. In the window: a render of the model, not the app's chrome, after turning the app's
    camera to `view` and fitting it (a named view alone keeps the app's zoom; SolidCraft 0.43 cannot read the
    camera back to restore it, and neither leaves an undo entry, checked live 2026-11-24)."""
    if not getattr(doc, "window", False):
        return {"view": view}
    cmd = _WINDOW_VIEWS.get(view)
    if cmd is None:
        return {"view": view, "source": "model"}  # a named view saved with view.save
    doc.session.cmd(cmd)
    doc.session.cmd("view.fit")
    return {"source": "model"}


# Where each view looks from
_VIEW_FROM = {"front": (0, -1, 0), "back": (0, 1, 0), "right": (1, 0, 0), "left": (-1, 0, 0), "top": (0, 0, 1), "bottom": (0, 0, -1),
              "iso": (1, -1, 1), "home": (1, -1, 1)}


def _design_state(doc):
    """What tells whether somebody else worked on the design: its revision, which a section does not move, with the form being
    edited, which is not in the revision but in a checkpoint; and the planes on show."""
    try:
        form = doc.session.cmd("form.prototype.inspect")
    except SolidCraftError:  # a version without forms
        form = None
    return (doc.session.cmd("document.revision").get("revision"), form), doc.session.cmd("inspect.section", {"show": []}).get("planes", [])


def _section_png(doc, section: dict, bbox) -> tuple[bytes, list[str]]:
    """The model cut by `section`, seen from the side the cut face looks to: SolidCraft hides what lies on the plane's positive
    side, so XZ as it stands would show the uncut outside in the front view (#431). A `view` or `flip` given stays as it is.
    The section that was on show before is back afterwards; the texts say what is not."""
    g.known_fields(section, ("plane", "at", "offset", "flip", "view", "slice", "hatch"), "section")
    params = {k: v for k, v in section.items() if v is not None}
    if not params.get("plane"):
        raise ValueError('a section needs a plane: "XY", "XZ", "YZ" or a plane\'s name')
    view = params.pop("view", None)
    axis = {"YZ": 0, "XZ": 1, "XY": 2}.get(str(params.get("plane", "")).upper())
    if axis is not None and bbox and "at" not in params and "offset" not in params:
        params["at"] = round((bbox[0][axis] + bbox[1][axis]) / 2.0, 4)
    before = _design_state(doc)
    redo = doc.session.cmd("document.inspect", {"measure": False}).get("redo")
    try:
        cp = doc.session.cmd("edit.checkpoint").get("checkpoint")
    except SolidCraftError:  # a window that does not give one: the planes are cut again afterwards
        cp = None
    planes, warnings = None, []  # planes: those on show after our last cut
    try:
        r = doc.session.checked("inspect.section", params)
        cut, planes = r["section"], r["planes"]
        facing = {v: g.dot(d, cut["normal"]) for v, d in _VIEW_FROM.items()}
        if bbox:
            reach = [g.dot(cut["normal"], g.sub([bbox[i >> k & 1][k] for k in range(3)], cut["origin"])) for i in range(8)]
            if min(reach) > -1e-6 or max(reach) < 1e-6:
                where = f"{cut['axis']} = {cut['at']:g} mm" if "axis" in cut else f"through {[round(x, 3) for x in cut['origin']]}"
                raise ValueError(f"the section plane {where} does not cut the part, which goes from {[round(x, 3) for x in bbox[0]]} "
                                 f"to {[round(x, 3) for x in bbox[1]]}")
        if view is None:
            view = max(("right", "front", "top"), key=lambda v: abs(facing[v])) if "flip" not in params else \
                max(("right", "front", "top", "left", "back", "bottom"), key=facing.get)
        if "flip" not in params and facing.get(view, 0) < -1e-6:
            planes = doc.session.checked("inspect.section", {**params, "flip": True})["planes"]
        png = base64.b64decode(doc.session.tool("screenshot", _shot_args(doc, view))["images"][0]["image"])
    finally:
        warnings += _section_back(doc, cp, before, planes, redo)
    return png, warnings


def _section_back(doc, cp, before, planes, redo) -> list[str]:
    """Take our section back: to the checkpoint `cp`, which also brings hatching, the undo history and an open redo back (#430).
    If something else was done meanwhile (the user in the window), that stays, and the planes there were before are cut again;
    then the texts returned say what is lost. `planes`: those our section left on show, None when nothing was cut."""
    now = _design_state(doc) if planes is not None else None
    ours = now is not None and now[0] == before[0] and now[1] in (planes, before[1])  # or the user took our section back, no more
    if cp is not None:
        try:
            doc.session.cmd("edit.restore_checkpoint", {"checkpoint": cp} if ours else {"checkpoint": cp, "forget": True})
            if ours:
                return []
        except SolidCraftError:  # dropped, as only the last 16 are kept
            pass
    if now is None:  # nothing cut
        return []
    if now[1] != before[1]:
        doc.session.cmd("inspect.section", {"clear": True})
        for p in before[1]:
            own = {"slice": p["slice"]} if "slice" in p else {}
            new = doc.session.cmd("inspect.section", {"plane": {"origin": p["origin"], "normal": p["normal"]}, "add": True, **own})
            if p.get("hidden"):
                doc.session.cmd("inspect.section", {"hide": new["section"]["id"]})
    return ([f"The section on show in {doc.name!r} may have hatching again that was off before: SolidCraft does not say whether it was."] if before[1] else []) \
        + ([f"The {redo} step(s) that could be redone in {doc.name!r} are gone."] if redo else [])


@mcp.tool()
def verify_view(document: str, section: dict | None = None, path: str | None = None):
    """Render a 2x2 visual verification image (Iso, Front, Top, Section) of the document.
    Each quadrant shows its view label and bounding box dimensions in mm.
    section: {plane: "XY" | "XZ" | "YZ" | a plane's name, at?: mm on the plane's axis, offset?: mm, flip?: bool, view?: "front" ...}
    (default YZ through the middle), seen from the side of the cut face unless `view` and `flip` say otherwise; a section that fails
    or misses the part is an error. A section already on show is kept, and so are undo and redo; where that fails (somebody worked in
    the window meanwhile) a warning says what is lost.
    If path is given, saves the PNG file under this path (relative to the workspace,
    not outside) and returns path, size in bytes and image dimensions instead of the image."""
    from PIL import Image as PILImage, ImageDraw

    doc = ws.get(document)
    bbox_str, min_pt, max_pt = _bounding_box_info(doc)

    views = [
        ("iso", "Iso"),
        ("front", "Front"),
        ("top", "Top"),
    ]
    raw_images, warnings = [], []
    for v, lbl in views:
        r = doc.session.tool("screenshot", _shot_args(doc, v))
        raw_images.append((base64.b64decode(r["images"][0]["image"]), lbl))

    try:
        if getattr(doc, "window", False) and section is None:
            raise ValueError("no unasked section in the window")  # it would come up in the user's view (#181)
        png, warnings = _section_png(doc, {"plane": "YZ"} if section is None else section, (min_pt, max_pt) if bbox_str else None)
        raw_images.append((png, "Section"))
    except Exception:
        if section is not None:
            raise  # the section asked for: another view in its place would look like the answer (#396)
        r = doc.session.tool("screenshot", _shot_args(doc, "right"))
        raw_images.append((base64.b64decode(r["images"][0]["image"]), "Right"))

    pil_images = [PILImage.open(io.BytesIO(raw)).convert("RGB") for raw, _ in raw_images]
    w, h = pil_images[0].size
    combined = PILImage.new("RGB", (2 * w, 2 * h), "white")
    combined.paste(pil_images[0], (0, 0))
    combined.paste(pil_images[1], (w, 0))
    combined.paste(pil_images[2], (0, h))
    combined.paste(pil_images[3], (w, h))

    draw = ImageDraw.Draw(combined)
    f_bold = _view_font(18, bold=True)
    f_reg = _view_font(15, bold=False)

    coords = [(0, 0), (1, 0), (0, 1), (1, 1)]
    for (col, row), (_, lbl) in zip(coords, raw_images):
        x0, y0 = col * w, row * h
        # Label badge at top-left
        tb = draw.textbbox((0, 0), lbl, font=f_bold)
        lw, lh = tb[2] - tb[0], tb[3] - tb[1]
        draw.rectangle([x0 + 16, y0 + 16, x0 + 16 + lw + 16, y0 + 16 + lh + 12], fill=(30, 30, 30))
        draw.text((x0 + 24, y0 + 20), lbl, fill=(255, 255, 255), font=f_bold)

        # Bounding box badge at bottom (left out when the size is not known)
        if bbox_str:
            dim_text = f"Size: {bbox_str}"
            tb2 = draw.textbbox((0, 0), dim_text, font=f_reg)
            dw, dh = tb2[2] - tb2[0], tb2[3] - tb2[1]
            draw.rectangle([x0 + 16, y0 + h - dh - 24, x0 + 16 + dw + 16, y0 + h - 14], fill=(30, 30, 30))
            draw.text((x0 + 24, y0 + h - dh - 20), dim_text, fill=(255, 255, 255), font=f_reg)

    # Dividers between panels
    draw.line([(w, 0), (w, 2 * h)], fill=(180, 180, 180), width=2)
    draw.line([(0, h), (2 * w, h)], fill=(180, 180, 180), width=2)

    buf = io.BytesIO()
    combined.save(buf, format="PNG")
    out = _save_or_return_png(buf.getvalue(), path, ws)
    if not warnings:
        return out
    return {**out, "warnings": warnings} if isinstance(out, dict) else [out, *warnings]


@mcp.tool()
def export_gltf(document: str, path: str) -> dict:
    """Write a part or assembly as glTF 2.0 with its appearance (colour, metallic, roughness, IOR per body),
    for Blender, three.js and other viewers (ADR 0004). `path` ends with .gltf and lies in the workspace."""
    from .gltf_export import export_gltf as _export
    doc = ws.get(document)
    target = (ws.root / path).resolve()
    if not target.is_relative_to(ws.root):
        raise ValueError(f"path {path!r} is outside workspace {ws.root}")
    if target.suffix.lower() != ".gltf":  # a part file named here would be replaced by the export (#395)
        raise ValueError(f"glTF path must end with .gltf, got {path!r}")
    target.parent.mkdir(parents=True, exist_ok=True)
    return _export(doc, target)


@mcp.tool()
@sc_errors.explained
def shaft_groove(document: str, kind: str, at: list[float], distance: float | None = None, length: float | None = None,
                 end: list[float] | None = None, torque: float | None = None, hub_material: str | None = None) -> dict:
    """Cut a keyway or a retaining ring groove to the standard into a shaft or bore that is there. The dimensions follow from the
    diameter and come from the knowledge catalog, named with source and check status; a size it does not have is refused.
    `kind` 'keyway' (DIN 6885-1): in a shaft a form A slot of the key's `length`, in a bore a keyway right through the hub (no distance, no
    length). 'retaining_ring': DIN 471 on a shaft, DIN 472 in a bore, normal series.
    `at` is a point on the round face; a keyway lies on that side. `distance` runs from the end of that round (where a chamfer starts) to
    the near side of the groove; from the nearer end, or the one at the point `end` (a ring groove that is there is no end). A ring too close to a free end is refused.
    `torque` (Nm) with `hub_material` (steel, cast_iron, malleable_iron, bronze, brass, alu_alcumg, alu_almg, alu_alsi) adds the simplified pressure
    on the key with its assumptions (shaft keyway only, diameters over 22 mm).
    The groove is a parametric feature that follows the part; when the diameter leaves the table row it was made for or the round gets too short, run and check_design say so."""
    from . import shaft_groove as grooves
    return grooves.cut(ws.get(document, PART), kind, at, distance=distance, length=length, end=end, torque=torque, hub_material=hub_material)


@mcp.tool()
def check_design(document: str, profile: str | None = None, build_direction: str = "+Z",
                 material: str | None = None, remember: bool = False, verbose: bool = False) -> dict:
    """Check a part against design rules (wall thickness, hole edge distance, thread depth, printability).
    `profile` defaults to the one saved in the part file, else fdm_0.4.
    `build_direction` selects the print direction ('+Z', '-Z', '+X', '-X', '+Y', '-Y'; default '+Z').
    `material` (steel, cast_iron, alu, alu_wrought, alu_cast, brass, ...) sets the thread engagement depth
    from the same table as bolted_connection; without it the material saved in the part file applies,
    then the material assigned to the bodies (SolidCraft material.assign), else the profile's 1.5 × d.
    With profile cnc_alu it also sets the edge distance of smooth through holes in steel (1.2 × d) and the wall in plastic (1.5 mm); such findings
    name the material, and `material_limits` says where less is asked for than by the profile.
    `remember=True` saves the given profile and material in the part file (the review page shows and
    uses them too).
    `verbose=True` includes full findings and rule sources for passing ('ok') checks as well; by default
    passing checks are counted per rule (`ok_count`) and only warnings/failures include findings and sources.
    `not_checked`, if present, names what could not be measured and why; the verdict does not cover it: tell the user."""
    vec = design_rules.parse_build_direction(build_direction, allow_vector=False)
    doc = ws.get(document, PART)
    if remember:
        design_rules.save_rules(doc, profile=profile, material=material)
    out = design_rules.check(doc, profile=profile, build_direction=vec, material=material, verbose=verbose)
    back = modeling.rolled_back(doc)
    if back:  # the verdict holds for the unfinished part only (#396)
        out["warnings"] = [*out.get("warnings", []), back["message"]]
    return out


@mcp.tool()
@sc_errors.explained
def check_drawing(document: str, sheet: str | None = None) -> dict:
    """Which sizes and positions does the open drawing of a part lack, which does it give twice, and what cannot be read? For every bore, thread, countersink, slot, step, chamfer and round:
    its size (with depth and count) and, direction by direction, its position; also the overall sizes. SolidCraft's own drawing.check is
    content with any one dimension on a feature, this is not. Also found: the same size twice, closed chains of dimensions, texts and dimension
    lines on each other. `sheet` limits it to one sheet (name or id), default: all sheets together.
    `findings`: `feature`, `kind` (size, count, position, overall: missing; double, chain, overlap), `direction` and a `message` with the places in model coordinates.
    Two warnings: `general_tolerance` (sizes without a tolerance and none for all in the title block or a note) and `surface` (a fit without Ra or Rz for its
    surface, read from texts), each with its `source`. `datum`: a tolerance frame or datum SolidCraft's drawing.check objects to.
    `status`: fail with any other finding, warn with only these two, else not_checked with anything in `not_checked` (sloped and curved faces, drawings of several bodies,
    dimensions not understood: tell the user), else ok. Open or create the drawing first (drawing.open, drawing.create through `run`).
    It does not judge whether a tolerance or roughness fits its purpose, nor symbols and pictures, texts on the edges of the part, or a thread, chamfer or hole depth that is given both in a note and again."""
    doc = ws.get(document)
    out = drawing_check.check(doc.session, sheet)
    back = modeling.rolled_back(doc) if doc.kind == PART else None
    if back:
        out["warnings"] = [back["message"]]
    return out


@mcp.tool()
@sc_errors.explained
def bolted_connection(
    assembly: str,
    placement: dict,
    size: str,
    fasteners: dict | None = None,
    fit: str = "normal",
    counterbore: bool = True,
    connection_type: str = "through",
    blind_material: str | None = None,
    use_insert: bool = False,
    name: str | None = None,
    pattern: dict | None = None,
    parts: list[str] | None = None,
    head: str = "cap",
) -> dict:
    """Create a complete bolted connection across files: drills holes in each pierced component,
    generates standard parts (ISO 4762 cap screw or ISO 10642 countersunk screw, ISO 7089 washers, ISO 4032 nut),
    inserts them into the assembly and constrains them with rigid coaxial joints.
    `placement`: a point in assembly coordinates {"position": [x, y, z], "direction": [0, 0, -1]}, no hole needed there, or an
    existing hole {"occurrence": "Lid:1", "face"?: "F2:side", "direction"?: [...]}.
    `pattern`: {"type": "rectangular", "count": [2, 2], "spacing": [44, 24], "directions"?: [[1, 0, 0], [0, 1, 0]]} starting at the
    placement, or {"type": "circular", "count": 4, "axis_point": [0, 0, 0], "axis": [0, 0, 1], "angle"?: 360}.
    `fasteners`: {"washer_head"?: bool, "washer_nut"?: bool, "length_override"?: mm}. Unknown fields are refused.
    Optionally restrict connected parts to `parts` (occurrence names in ray order).
    `head` selects screw head geometry: 'cap' (standard DIN 974-1 counterbore, default) or 'countersunk' (ISO 10642 flush 90° countersink)."""
    return bolted.bolted_connection(
        ws,
        assembly=assembly,
        placement=placement,
        size=size,
        fasteners=fasteners,
        fit=fit,
        counterbore=counterbore,
        connection_type=connection_type,
        blind_material=blind_material,
        use_insert=use_insert,
        name=name,
        pattern=pattern,
        parts=parts,
        head=head,
    )


@mcp.tool()
@sc_errors.explained
def preview_bolted_connection(
    assembly: str,
    placement: dict,
    size: str,
    fasteners: dict | None = None,
    fit: str = "normal",
    counterbore: bool = True,
    connection_type: str = "through",
    blind_material: str | None = None,
    use_insert: bool = False,
    pattern: dict | None = None,
    parts: list[str] | None = None,
    head: str = "cap",
) -> dict:
    """Preview a bolted connection: calculate grip length, hole parameters and required screw length
    without modifying any files. `placement`, `pattern` and `fasteners` as in bolted_connection.
    Optionally restrict connected parts to `parts` (occurrence names in ray order).
    `head` selects screw head geometry: 'cap' (default) or 'countersunk'."""
    return bolted.preview_bolted_connection(
        ws,
        assembly=assembly,
        placement=placement,
        size=size,
        fasteners=fasteners,
        fit=fit,
        counterbore=counterbore,
        connection_type=connection_type,
        blind_material=blind_material,
        use_insert=use_insert,
        pattern=pattern,
        parts=parts,
        head=head,
    )


@mcp.tool()
def list_bolted_connections(assembly: str) -> dict:
    """List all bolted connections recorded in an assembly."""
    return bolted.list_bolted_connections(ws, assembly=assembly)


@mcp.tool()
def delete_bolted_connection(assembly: str, id: str) -> dict:
    """Delete a bolted connection from an assembly: removes fastener parts, joints and hole features
    from penetrated components, then saves the assembly and components."""
    return bolted.delete_bolted_connection(ws, assembly=assembly, id=id)


@mcp.tool()
def edit_bolted_connection(
    assembly: str,
    id: str,
    size: str | None = None,
    fasteners: dict | None = None,
    fit: str | None = None,
    counterbore: bool | None = None,
    connection_type: str | None = None,
    blind_material: str | None = None,
    use_insert: bool | None = None,
    pattern: dict | None = None,
    placement: dict | None = None,
    parts: list[str] | None = None,
    head: str | None = None,
    changes: dict | None = None,
) -> dict:
    """Edit an existing bolted connection in an assembly by applying changes (e.g. size, length,
    counterbore, fit, parts, head: 'cap' | 'countersunk'). Implemented as delete and recreate with the same positions;
    restores old state on error."""
    all_changes = {}
    if changes:
        all_changes.update(changes)
    for k, v in [
        ("size", size), ("fasteners", fasteners), ("fit", fit),
        ("counterbore", counterbore), ("connection_type", connection_type),
        ("blind_material", blind_material), ("use_insert", use_insert),
        ("pattern", pattern), ("placement", placement), ("parts", parts),
        ("head", head),
    ]:
        if v is not None:
            all_changes[k] = v
    return bolted.edit_bolted_connection(ws, assembly, id, **all_changes)


@mcp.tool()
def find(document: str, what: str, where: dict | None = None, limit: int = 50) -> dict:
    """Find `what` = faces, edges or holes in a part or assembly. Filters in `where`: for all `body`, `occurrence` (assemblies),
    `feature` (name or id; other text is looked for in the face names), `near` [x, y, z] with `within` mm (default 1);
    faces: `type` (plane, cylinder, other), `normal` ("+Z" or a vector), `diameter`, `area`; edges: `type` (line, circle, other),
    `length`, `diameter`; holes: `diameter`, `depth`, `through`.
    Numbers take a value, a range [min, max] or [">", 5]. Unknown filters are refused; `note` says when no such body, occurrence
    or feature is there. `count` items are returned, `total` match."""
    doc = ws.get(document)
    items = query.find(doc, what, where=where, limit=limit, ws=ws)
    notes = list(items.hints)
    if items.total > len(items):
        notes.append(f"only the first {len(items)} of {items.total}: narrow the filter or raise `limit`")
    return {"items": list(items), what: list(items), "count": len(items), "total": items.total, **({"note": "; ".join(notes)} if notes else {})}


def main():
    try:
        mcp.run()
    finally:
        ws.close_all()


from . import inplace


@mcp.tool()
@sc_errors.explained
def edit_in_place(assembly: str, occurrence: str, point: list[float] | None = None) -> dict:
    """Open the part file behind an occurrence (including subassemblies like 'Sub:1/Plate:1') for
    in-place editing. If already open, returns the existing document. Returns document name and the
    occurrence transformation for converting coordinates. If point is given, converts it to part coordinates.
    A part in a subassembly placed several times needs its full path ('Sub:2/Plate:1')."""
    return inplace.edit_in_place(ws, assembly, occurrence, point=point)


@mcp.tool()
@sc_errors.explained
def finish_edit(part: str, update: bool = True) -> dict:
    """Save an edited part document and run update_links (repair=false) in all open assemblies that link it,
    returning their reports with any joint warnings visible. Refused while part_end stands before a feature: the
    assemblies would take the part without the features behind it."""
    return inplace.finish_edit(ws, part, update=update)


@mcp.tool()
def to_part_coords(assembly: str, occurrence: str, point: list[float]) -> dict:
    """Convert a 3D point [x, y, z] from assembly coordinates into the local coordinates of an occurrence.
    A part in a subassembly placed several times needs its full path ('Sub:2/Plate:1')."""
    if not isinstance(point, (list, tuple)) or len(point) != 3 or not all(isinstance(x, (int, float)) for x in point):
        raise ValueError(f"point must be a 3D coordinate [x, y, z], got {point!r}")
    doc = ws.get(assembly, ASSEMBLY)
    target = inplace.resolve_occurrence(doc, occurrence)
    return {
        "point": inplace.to_part_coords(point, target["transform"]),
        "occurrence": target["name"],
        "assembly": doc.name,
    }


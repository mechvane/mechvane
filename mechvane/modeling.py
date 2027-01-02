"""One way to run modelling commands in a document, for the agent (MCP `run`) and for
plugins and tools: all or nothing, sketch rule, state delta, explained errors."""

import json
import math
import re
import zipfile

from . import geometry as g, links, sc_errors, sc_locate, shaft_groove, sketch_rule, state_delta
from .documents import PART
from .solidcraft import MEASURE_WORLD_FROM, SessionDead


def compact(v):
    """Leave out what a reply repeats without telling anything: nulls, empty lists, timings."""
    if isinstance(v, dict):
        return {k: compact(x) for k, x in v.items() if k != "ms" and x is not None and x != [] and x != {}}
    if isinstance(v, list):
        return [compact(x) for x in v]
    return v


# An agent cannot read a longer reply: its client keeps the text out of the conversation (#392).
REPLY_LIMIT = 40_000
_QUERY = re.compile(r"^(engine|inspect|model)\.(?!section\.(save|show|rename|delete)$)|\.(list|inspect|rule_library|library)$")


def short_command_list(reply: dict) -> dict:
    """SolidCraft's command list, only ids and labels when the full entries are too long for an agent."""
    if len(json.dumps(reply)) <= REPLY_LIMIT:
        return reply
    entries = [{k: e[k] for k in ("id", "label") if k in e} if isinstance(e, dict) else {"id": e} for e in reply["commands"]]
    if len(json.dumps(entries)) > REPLY_LIMIT - 500:
        entries = [e["id"] for e in entries]
    return {"commands": entries, "note": f"{len(entries)} matches, too many for the parameter docs: filter by one command id "
                                         "(such as sketch.line) to get them"}


def short_queries(results: list, commands: list) -> list:
    """Cut the longest query replies until all fit REPLY_LIMIT together. Only read-only commands: what a change returned stays."""
    size = [len(json.dumps(r, default=str)) for r in results]
    out = list(results)
    for i in sorted(range(min(len(results), len(commands))), key=lambda i: -size[i]):
        if sum(size) <= REPLY_LIMIT:
            break
        if not _QUERY.search(commands[i] or "") or size[i] < 4000:
            continue
        text = json.dumps(results[i], ensure_ascii=False, default=str)
        hint = ("name single commands, such as {\"commands\": [\"solid.hole\"]}, not a whole group"
                if commands[i] == "engine.script_types" else "ask for less (a filter, one body or one feature)")
        out[i] = {"truncated": True, "chars": len(text), "start": text[:2000],
                  "note": f"{commands[i]} returned {len(text)} characters, too long for a reply; {hint}"}
        size[i] = len(json.dumps(out[i], default=str))
    return out


def _restore(session, cp, forget=True):
    try:
        session.cmd("edit.restore_checkpoint", {"checkpoint": cp, "forget": forget} if forget else {"checkpoint": cp})
    except Exception:
        pass


def run_commands(doc, commands: list[dict], verbose: bool = False, script: str | None = None) -> dict:
    """Run SolidCraft commands ([{command, params}]) in a document, all or nothing. In a part, owned
    sketches are then moved directly before their feature and a state delta is returned. A failed
    command leaves the document as it was and raises RuntimeError with an explanation when known.
    With `script` (TypeScript for SolidCraft's code mode, `commands` ignored) the script runs instead of the
    batch, in the same wrapper: a failed script rolls back by itself."""
    cp = None
    snap_before = None
    failing_before = set()
    before = {}
    if doc.kind == PART:
        try:
            cp = doc.session.cmd("edit.checkpoint").get("checkpoint")
        except Exception:
            cp = None
        try:
            before = doc.session.cmd("document.inspect", {"measure": False})
            failing_before = set(_failing(before))
        except Exception:
            pass
        try:
            snap_before = state_delta.snapshot(doc.session)
        except Exception:
            snap_before = None
    try:
        result = _run_script(doc.session, script) if script is not None else doc.session.batch(commands)
    except Exception as e:
        if script is not None:
            if cp is not None:
                _restore(doc.session, cp)
            raise _script_error(e) from e
        kept = _kept_feature_error_reply(e) if doc.kind == PART and not getattr(doc, "window", False) else None
        if kept is not None:
            result = kept
        else:
            location = _locate_failure(doc, commands, e, cp) if doc.kind == PART else None
            if cp is not None:
                _restore(doc.session, cp)
            sc_errors.reraise(e, location)

    if script is not None:
        out = {"results": result}
        if not verbose:
            out["results"] = compact(result)
    else:
        out = {"results": result.get("results", result) if isinstance(result, dict) else result}
    if script is None and not verbose:
        out["results"] = compact(out["results"])
    if doc.kind == PART and not getattr(doc, "window", False):
        # not in the user's window: enforce moves every sketch of the design, also the ones the user placed (#181)
        try:
            out["sketch_rule"] = sketch_rule.enforce(doc.session)
        except SessionDead:
            raise
        except Exception as e:
            if cp is not None:
                _restore(doc.session, cp, forget=False)
            raise RuntimeError(f"sketch rule failed, rolled back batch: {e}") from e
        try:
            insp = doc.session.cmd("document.inspect")
        except Exception:
            insp = None
        if snap_before is not None:
            try:
                out["delta"] = state_delta.diff(snap_before, state_delta.snapshot(doc.session), *_effects(before, insp))
            except Exception:
                pass
        try:
            broken = _feature_errors(doc.session, insp, failing_before)
            if broken:
                out["feature_errors"] = broken
                out.setdefault("warnings", []).append(
                    f"{', '.join(b['feature'] for b in broken)} fail(s) after this change and is left out of the "
                    "model (see feature_errors): fix it, or take the change back.")
            still = sorted(failing_before & set(_failing(insp)))
            if still:
                out.setdefault("warnings", []).append(f"Still failing from before: {', '.join(still)}.")
            grooves = shaft_groove.stale(doc)
            if grooves:
                out.setdefault("warnings", []).extend(x["message"] for x in grooves)
            back = rolled_back(doc, insp)
            if back:
                msg = back.pop("message")
                out.setdefault("warnings", []).append(msg)
                if "delta" in out and isinstance(out["delta"], dict):
                    out["delta"].setdefault("warnings", []).append(msg)
                out["part_end"] = back
        except Exception:
            pass
    lost = doc.session.dead()
    if lost:  # it ended after the batch, while the report was read: what the batch made is gone with it
        raise SessionDead(lost)
    if cp is not None:
        _restore(doc.session, cp)
    return out


def _run_script(session, source: str, dry_run: bool = False):
    args = {"source": source}
    if dry_run:
        args["dry_run"] = True
    r = session.tool("run_script", args)
    if isinstance(r, dict) and r.get("ok") is False:
        raise RuntimeError(json.dumps(dict(r, steps=[])))
    return r


def _script_error(e) -> Exception:
    """A failed script as one readable error: message, line, the failing step and what was expected."""
    if isinstance(e, SessionDead):
        return SessionDead(str(e))  # nothing was rolled back: the design is gone up to its last save
    text = str(e)
    start = text.find("{")
    try:
        reply = json.JSONDecoder().raw_decode(text[start:])[0] if start != -1 else None
    except ValueError:
        reply = None
    if not isinstance(reply, dict):
        return RuntimeError(f"{text}\nThe design is as before the script (rolled back).")
    err = reply.get("error") or {}
    lines = [err.get("message") or "script failed"]
    if err.get("source_line"):
        lines.append(f"  {err['source_line'].strip()}")
    step = reply.get("failed_step") or {}
    if step.get("expectation"):
        lines.append(f"Expected {json.dumps(step['expectation'].get('expected'))}, measured "
                     f"{json.dumps(step['expectation'].get('measured'))}")
    if step.get("problems"):
        lines.append(f"Problems: {json.dumps(step['problems'])[:600]}")
    lines.append("The design is as before the script (rolled back).")
    return RuntimeError("\n".join(lines))


def dry_run_script(doc, source: str, verbose: bool = False) -> dict:
    """Run a script, measure, and take everything back: nothing in the document or in Mechvane changes.
    SolidCraft's dry run refuses every command with side effects on disk (file.*), however the script reaches it."""
    try:
        r = _run_script(doc.session, source, dry_run=True)
    except Exception as e:
        raise _script_error(e) from e
    return {"results": r if verbose else compact(r)}


_REPLAYABLE = ("solid.", "sketch.", "parameters.", "construct.", "timeline.")
_KEPT_FEATURE_ERROR_RE = re.compile(r"features?\s+fails?\s+after this batch\b", re.IGNORECASE)


def _kept_feature_error_reply(e) -> dict | None:
    """SolidCraft 0.53+ refuses `batch` with an error when an edit breaks a later feature while
    keeping the design as built ("features fail after this batch … The design is kept as built …").
    Return the embedded batch reply (or empty results when only the text is given) so `run_commands`
    reports `feature_errors` as 0.52 did; return None for any rolled-back or other batch error."""
    text = str(e).lstrip()
    nl_brace = text.find("\n{")
    head = text if nl_brace == -1 else text[:nl_brace]
    if not (_KEPT_FEATURE_ERROR_RE.match(head) and "the design is kept as built" in head.lower()):
        return None
    if nl_brace != -1:
        try:
            reply = json.JSONDecoder().raw_decode(text[nl_brace + 1:])[0]
        except ValueError:
            reply = None
        if isinstance(reply, dict):
            if reply.get("rolled_back") or reply.get("failed"):
                return None
            return reply if "results" in reply else {"results": []}
    return {"results": []}


# features that are there to add or remove material; SolidCraft's own warning covers the others
_MATERIAL_FEATURES = {f"{t}Feature" for t in (
    "Box", "Cylinder", "Cone", "Sphere", "Torus", "Wedge", "Coil", "Pipe", "Extrude", "Revolve", "Sweep", "Loft", "Rib", "Web",
    "Hole", "Fillet", "Chamfer", "Shell", "Combine", "Mirror", "Emboss", "Thicken", "OffsetFaces", "Scale", "Draft")}
_NO_MATERIAL = re.compile(r"\b(removes|adds) no material\b")


def _effects(before: dict, after: dict | None) -> tuple[list | None, dict | None]:
    """What a step did to the history, for the "no effect" warning: the names of new features that should change the
    material, and {feature: SolidCraft's warning} where one now says it does not. A rename, a parameter, a colour, an
    edit that moves a hole or a query is neither (#426). (None, None) when the history could not be read."""
    if not before or after is None:
        return None, None
    old = {f["id"]: f for f in before.get("timeline", [])}
    live = [f for f in after.get("timeline", []) if not (f.get("suppressed") or f.get("rolled_back") or f.get("error"))]
    added = [f["name"] for f in live if f["id"] not in old
             and (f["type"] in _MATERIAL_FEATURES or f["type"].endswith("PatternFeature"))]
    idle = {f["name"]: f["warning"] for f in live if _NO_MATERIAL.search(f.get("warning") or "")
            and not _NO_MATERIAL.search(old.get(f["id"], {}).get("warning") or "")}
    return added, idle


def _failing(insp: dict) -> dict:
    return {f["name"]: f["error"] for f in insp.get("timeline", []) if isinstance(f, dict) and f.get("error")}


def took_back(e) -> bool:
    """Whether an error raised by run_commands left the document as it was before the batch."""
    if isinstance(e, SessionDead) or isinstance(e.__cause__, SessionDead):
        return False  # nothing was: the session is gone, and a file a save step wrote is the newest state there is
    return _kept_feature_error_reply(e.__cause__ or e) is None


def _failed_step(e) -> dict | None:
    """The `failed` entry ({command, error, index}) of a batch reply inside an error text."""
    text = str(e)
    # the reply starts a line; an explanation before it may hold braces of its own
    start = 0 if text.lstrip().startswith("{") else text.find("\n{") + 1
    if start == 0 and not text.lstrip().startswith("{"):
        return None
    try:
        reply = json.JSONDecoder().raw_decode(text[start:])[0]
        failed = reply.get("failed")
    except (ValueError, AttributeError):
        return None
    if not (isinstance(failed, dict) and isinstance(failed.get("error"), str)):
        return None
    return dict(failed, completed=reply.get("completed"))


def _locate_failure(doc, commands: list[dict], e, cp) -> dict | None:
    """Where the failed step of a batch went wrong. The batch is rolled back, so the steps before the
    failed one are run again to look at the model it saw, then taken back."""
    failed = _failed_step(e)
    try:
        index = int(failed.get("index", 0))
        step = commands[index]
        command = step.get("command") or ""
    except (AttributeError, IndexError, TypeError, ValueError):
        return None
    if command.startswith("sketch.") or (index > 0 and cp is None):
        return None
    if index > 0 and failed.get("completed") == 0:
        return None  # refused when the batch was checked, before any step ran: nothing to look at
    # only modelling steps are run a second time: never a save, an import or an export
    if any(not str(c.get("command", "")).startswith(_REPLAYABLE) for c in commands[:index]):
        return None
    try:
        if index > 0:
            doc.session.batch(commands[:index])
        return sc_locate.locate(doc.session, command, step.get("params") or {}, failed["error"])
    except Exception:
        return None
    finally:
        if index > 0:
            _restore(doc.session, cp, forget=False)


def _feature_errors(session, insp: dict, failing_before: set) -> list[dict]:
    """Features that fail now and did not before the batch (an edit before them took away what they
    need), each with explanation and place."""
    new = {name: err for name, err in _failing(insp).items() if name not in failing_before}
    if not new:
        return []
    try:
        model = sc_locate.Model(session)
    except Exception:
        model = None
    out = []
    for name, err in new.items():
        entry = {"feature": name, "error": err}
        exp = sc_errors.explain(err)
        if exp is not None:
            entry.update(message=exp["message"], hint=exp["hint"])
        location = sc_locate.locate_feature(session, name, err, model=model) if model is not None else None
        if location:
            entry.update(where=location["text"], location=sc_locate.brief(location))
        out.append(entry)
    return out


def error_place(e) -> dict | None:
    """The place found for an error raised by run_commands ({text, at, features, kind, …}), or None."""
    return getattr(e, "location", None)


def short_error(e) -> str:
    """One readable line for a dialog: Mechvane's explanation (when known) and SolidCraft's own words,
    which often name the size that would fit, without the raw batch reply."""
    text = str(e)
    head = text.partition("\n")[0]
    inner = (_failed_step(e) or {}).get("error")
    if inner:
        inner = inner.split(": ", 1)[1] if inner.startswith("not supported yet: ") else inner
        inner = inner[:1].upper() + inner[1:]
    if head.lstrip().startswith("{") or head.startswith("Where: "):  # no explanation: SolidCraft's words lead
        return inner or head
    if not inner:
        return head
    # SolidCraft's words are concrete (sizes that fit); the general hint in brackets can go
    message = head[:head.rfind(" (")] if head.endswith(")") and " (" in head else head
    return f"{message} SolidCraft: {inner}"


def _transform_delta(m_before, m_after, ref_point=None) -> tuple[float, float]:
    """Translation distance (mm) of `ref_point` (default: origin) and rotation angle (degrees)
    between two 4x4 row-vector transforms."""
    if ref_point is None:
        dist = g.norm(g.sub(m_after[3][:3], m_before[3][:3]))
    else:
        dist = g.norm(g.sub(g.apply_point(m_after, ref_point), g.apply_point(m_before, ref_point)))
    trace = sum(m_before[i][j] * m_after[i][j] for i in range(3) for j in range(3))
    cos_a = max(-1.0, min(1.0, (trace - 1.0) / 2.0))
    return dist, math.degrees(math.acos(cos_a))


def _circle_normal(edge: dict, center: list[float], radius: float, faces: list[dict]) -> list[float] | None:
    """Plane normal/axis of a full circular edge from its adjacent cylindrical or planar face."""
    va = g.sub(edge["start"], center)
    tol = max(1e-2, 1e-3 * radius)
    for f in faces:
        cyl = f.get("cylinder")
        if not isinstance(cyl, dict):
            continue
        origin, axis, cr = cyl.get("origin"), cyl.get("axis"), cyl.get("radius")
        if origin and axis and cr is not None and g.norm(axis) > 1e-9:
            ax = g.unit(axis)
            if (abs(cr - radius) <= tol
                    and g.dist_to_line(center, origin, ax) <= tol
                    and abs(g.dot(va, ax)) <= tol):
                return ax
    parts = set((edge.get("name") or "").split("|"))
    fallback = None
    for f in faces:
        n = f.get("plane_normal")
        p = f.get("point") or f.get("centroid")
        if not (n and p and g.norm(n) > 1e-9):
            continue
        un = g.unit(n)
        if (abs(g.dot(g.sub(edge["start"], p), un)) <= tol
                and abs(g.dot(g.sub(edge["mid"], p), un)) <= tol
                and abs(g.dot(g.sub(center, p), un)) <= tol):
            if f.get("name") in parts:
                return un
            if fallback is None:
                fallback = un
    return fallback


def _circle_extrema(center: list[float], normal: list[float], radius: float, axes) -> list[list[float]]:
    """Extreme points of a full 3D circle along each direction in `axes`."""
    nn = g.norm(normal)
    if nn < 1e-9 or radius <= 1e-6:
        return []
    n = g.scale(normal, 1.0 / nn)
    pts = []
    for axis in axes:
        v = g.sub(axis, g.scale(n, g.dot(axis, n)))
        vn = g.norm(v)
        if vn > 1e-6:
            d = g.scale(v, radius / vn)
            pts.append(g.add(center, d))
            pts.append(g.sub(center, d))
    return pts


def bodies_measured_in_world(session, items) -> bool:
    """Whether `document.inspect {"measure": true}` reports assembly bodies already in world coordinates
    (SolidCraft 0.50+, #231) rather than part coordinates (up to 0.49.1).

    In connect mode `session.engine_version` is the CLI's version, not the app's (#246), so compare each
    transformed body's reported bbox against its world edge/face points (`model.edges` / `model.faces`
    always report world coordinates), including full-circle extrema when edges alone do not distinguish
    (e.g. a cylinder shifted perpendicularly by less than its radius). Falls back to
    `engine_version >= MEASURE_WORLD_FROM` only when no transformed body distinguishes the two frames."""
    def _outside(pts, lo, hi):
        return max(max(lo[i] - p[i], p[i] - hi[i], 0.0) for p in pts for i in range(3))

    def _aabb_diff(pts, lo, hi):
        plo = [min(p[i] for p in pts) for i in range(3)]
        phi = [max(p[i] for p in pts) for i in range(3)]
        return max(max(abs(lo[i] - plo[i]), abs(hi[i] - phi[i])) for i in range(3))

    def _decide(pts_world, inv_m, lo, hi) -> bool | None:
        if not pts_world:
            return None
        pts_local = [g.apply_point(inv_m, p) for p in pts_world]
        out_world = _outside(pts_world, lo, hi)
        out_local = _outside(pts_local, lo, hi)
        if out_world <= 1e-3 and out_local > 1e-2:
            return True
        if out_local <= 1e-3 and out_world > 1e-2:
            return False
        if out_world <= 1e-3 and out_local <= 1e-3:
            fit_world = _aabb_diff(pts_world, lo, hi)
            fit_local = _aabb_diff(pts_local, lo, hi)
            if fit_world <= 1e-2 and fit_local > 0.1:
                return True
            if fit_local <= 1e-2 and fit_world > 0.1:
                return False
        return None

    for name, bbox, m in items:
        if not bbox or "min" not in bbox or "max" not in bbox or not m:
            continue
        if g.same_mat(m, g.IDENTITY, tol=1e-6):
            continue
        inv_m = g.invert_rigid(m)
        lo, hi = bbox["min"], bbox["max"]
        edges = []
        try:
            edges = session.cmd("model.edges", {"body": name}).get("edges", [])
        except Exception:
            edges = []
        pts_world = [e[k] for e in edges for k in ("start", "end", "mid") if e.get(k)]
        verdict = _decide(pts_world, inv_m, lo, hi)
        if verdict is not None:
            return verdict

        # Edges alone did not distinguish (e.g. a cylinder whose closed circle seam points lie on one
        # line and sit inside both bboxes): add face points/centroids and full-circle extreme points.
        try:
            faces = session.cmd("model.faces", {"body": name}).get("faces", [])
        except Exception:
            faces = []
        for f in faces:
            for k in ("point", "centroid"):
                if f.get(k):
                    pts_world.append(f[k])
        if edges and faces:
            g.fill_plane_normals(session, name, faces, edges)
            axes = ([1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0],
                    m[0][:3], m[1][:3], m[2][:3])
            for e in edges:
                a, b = e.get("start"), e.get("end")
                if not (a and b and g.norm(g.sub(b, a)) < 1e-5):
                    continue
                circ = _circle_from_edge(e)
                if not circ:
                    continue
                radius, center, _ = circ
                normal = _circle_normal(e, center, radius, faces)
                if normal is not None:
                    pts_world.extend(_circle_extrema(center, normal, radius, axes))
        verdict = _decide(pts_world, inv_m, lo, hi)
        if verdict is not None:
            return verdict

    ev = getattr(session, "engine_version", None)
    return ev is not None and ev >= MEASURE_WORLD_FROM


def _occurrence_midpoints(session, occs: dict | list) -> dict[int, list[float]]:
    """Local bounding-box midpoint (in each occurrence's coordinate frame) for the given occurrences.
    Returns {occ_id: [x, y, z]} for occurrences that have measured body geometry."""
    if not occs:
        return {}
    try:
        comp_list = session.cmd("component.list").get("components", [])
        comps = {c["id"]: c for c in comp_list}
        bodies = {
            b["name"]: b["bbox"]
            for b in session.cmd("document.inspect", {"measure": True}).get("bodies", [])
            if b.get("bbox") and "min" in b["bbox"] and "max" in b["bbox"]
        }
        if not comps or not bodies:
            return {}
        if any(c.get("occurrences") for c in comp_list):
            world = {oid: o["transform"] for oid, o in links._occurrences(session, comps=comp_list).items()}
            first_transforms = []
            for c in comps.values():
                first = (c.get("occurrences") or [None])[0]
                m = world.get(first["id"]) if first else None
                if m is None:
                    continue
                for b_name in c.get("bodies", []):
                    if b_name in bodies:
                        first_transforms.append((b_name, bodies[b_name], m))
            if first_transforms and bodies_measured_in_world(session, first_transforms):
                # from SolidCraft 0.50 on the measured bodies of an assembly come in world coordinates (#231): take each
                # back into its component's frame through the world transform of the component's first occurrence
                # (the one whose body carries the plain name; the bodies of further components get " (2)" and so on)
                for b_name, bb, m in first_transforms:
                    inv = g.invert_rigid(m)
                    lo, hi = bb["min"], bb["max"]
                    pts = [g.apply_point(inv, [x, y, z]) for x in (lo[0], hi[0])
                           for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
                    bodies[b_name] = {"min": [min(q[i] for q in pts) for i in range(3)],
                                      "max": [max(q[i] for q in pts) for i in range(3)]}
    except Exception:
        return {}

    cache: dict[int, dict | None] = {}

    def _local_bbox(comp_id: int, seen: set[int]) -> dict | None:
        if comp_id in cache:
            return cache[comp_id]
        if comp_id in seen:
            return None
        comp = comps.get(comp_id)
        if not comp:
            return None
        next_seen = seen | {comp_id}
        pts = []
        for b_name in comp.get("bodies", []):
            bb = bodies.get(b_name)
            if bb is not None:
                pts.extend((bb["min"], bb["max"]))
        for ch in comp.get("children", []):
            ch_bb = _local_bbox(ch["component"], next_seen)
            if ch_bb is not None:
                lo, hi = ch_bb["min"], ch_bb["max"]
                m_ch = ch["transform"]
                pts.extend(
                    g.apply_point(m_ch, [x, y, z])
                    for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])
                )
        res = {"min": [min(p[i] for p in pts) for i in range(3)],
               "max": [max(p[i] for p in pts) for i in range(3)]} if pts else None
        cache[comp_id] = res
        return res

    occ_list = occs.values() if isinstance(occs, dict) else occs
    out = {}
    for o in occ_list:
        bb = _local_bbox(o["component"], set())
        if bb is not None:
            out[o["id"]] = [(a + b) / 2.0 for a, b in zip(bb["min"], bb["max"])]
    return out


def adopt_joint(ws, doc, joint: str) -> dict:
    """Record both side anchors of an existing joint so update_links / check_joints can verify it."""
    return {"anchors": links.record(ws, doc, joint)["sides"]}


def rolled_back(doc, insp: dict | None = None) -> dict | None:
    """What lies behind the end-of-part marker, with a message; None when the part is complete."""
    insp = insp or doc.session.cmd("document.inspect", {"measure": False})
    marker, tl = insp.get("marker"), insp.get("timeline", [])
    if marker is None or marker >= len(tl):
        return None
    names = [f["name"] for f in tl[marker:]]
    return {"position": marker, "total_features": len(tl), "rolled_back": names,
            "message": (f"Part end is not at the end (position {marker} of {len(tl)}, before {names[0]!r}); {len(names)} feature(s) "
                        f"rolled back. Call part_end({doc.name!r}) to roll to the end.")}


def rolled_back_file(ws, path) -> str | None:
    """As `rolled_back`, the message for a part file as it stands on disk (#430); None too when it cannot be read."""
    try:
        with zipfile.ZipFile(path) as z:
            d = json.loads(z.read("document.json"))
        marker, names = d.get("marker"), [f["name"] for f in d["features"]]
    except Exception:  # noqa: BLE001 - another container format: SolidCraft reads it
        try:
            r = ws.reader(path)
        except Exception:  # noqa: BLE001 - missing or damaged: reported where the file is used
            return None
        try:
            d = r.cmd("document.inspect", {"measure": False})
            marker, names = d.get("marker"), [f["name"] for f in d.get("timeline", [])]
        finally:
            r.close()
    if marker is None or marker >= len(names):
        return None
    return (f"The file was saved with the part end at position {marker} of {len(names)}, before {names[marker]!r}: "
            f"{len(names) - marker} feature(s) are rolled back and missing in the assembly.")


# what SolidCraft reads in a joint side (JointOriginArg); it ignores other keys, so they are refused here (#396)
JOINT_SIDE_FIELDS = ("occurrence", "path", "body", "face", "faces", "circle", "edge", "end", "past_chamfer", "corner", "curve", "point", "on",
                     "sketch", "plane", "axis", "slot_faces", "snap", "frame", "x", "z")


def _checked_joint(doc, params: dict, rename_from: str | None = None) -> None:
    """Refuse a joint side with an unknown field and a name another joint or constraint has."""
    for side in ("a", "b", "at"):
        if isinstance(params.get(side), dict):
            g.known_fields(params[side], JOINT_SIDE_FIELDS, f"{side!r}")
    name = params.get("name")
    if name and name != rename_from and any(j.get("name") == name for j in doc.session.cmd("joint.list").get("joints", [])):
        raise ValueError(f"a joint or constraint named {name!r} already exists in {doc.name!r}: choose another name, or change it with "
                         "edit_joint or edit_constraint")


def add_joint(ws, doc, params: dict, as_built: bool = False) -> dict:
    """Create a joint via SolidCraft joint.create (or joint.as_built when as_built=True, `name` required)
    and record both side anchors with links.record so update_links / check_joints can verify it later."""
    if not params.get("name"):
        raise ValueError("give the joint a name")
    _checked_joint(doc, params)
    resolved = links.resolve_occurrences(doc.session, params)
    if as_built:
        ab_params = dict(resolved)
        # Allow joint.create-style {"occurrence": ..., "face": ...} dicts by unwrapping to OccurrenceKey.
        for side in ("b", "a"):
            if isinstance(ab_params.get(side), dict) and "occurrence" in ab_params[side]:
                if "at" not in ab_params and any(k != "occurrence" for k in ab_params[side]):
                    ab_params["at"] = ab_params[side]
                ab_params[side] = ab_params[side]["occurrence"]
        r = doc.session.checked("joint.as_built", ab_params)
        return {"joint": r, **adopt_joint(ws, doc, ab_params["name"])}

    occs_before = links._occurrences(doc.session)
    r = doc.session.checked("joint.create", resolved)
    anchors = links.record(ws, doc, resolved["name"], resolved)
    out = {"joint": r, "anchors": anchors["sides"]}

    joints = doc.session.cmd("joint.list").get("joints", [])
    jid = r.get("joint") if isinstance(r, dict) else None
    j = next((x for x in joints if (jid is not None and x.get("id") == jid) or x.get("name") == resolved["name"]), None)
    if j is not None and j.get("b") in occs_before:
        occs_after = links._occurrences(doc.session)
        occ_b = occs_after.get(j["b"])
        if occ_b is not None:
            m_before = occs_before[j["b"]]["transform"]
            m_after = occ_b["transform"]
            if not g.same_mat(m_before, m_after, tol=1e-9):
                mids = _occurrence_midpoints(doc.session, [occ_b])
                dist, angle_deg = _transform_delta(m_before, m_after, ref_point=mids.get(occ_b["id"]))
                if dist > 1e-3 or angle_deg > 1e-2:
                    out["warnings"] = [
                        f"{occ_b['name']} moved by {dist:.3f} mm and rotated by {angle_deg:.2f}°; "
                        f"pass as_built=True if parts are already positioned and should stay in place."
                    ]
    return out


def edit_joint(ws, doc, joint: str, params: dict) -> dict:
    """Change a joint via SolidCraft joint.edit and record its updated side anchors."""
    _checked_joint(doc, params, rename_from=joint)
    resolved = links.resolve_occurrences(doc.session, params)
    new_name = resolved.get("name", joint)
    meta = doc.metadata()
    joints_meta = meta.get("joints", {})
    old_data = joints_meta.get(joint) if isinstance(joints_meta.get(joint), dict) else {}
    old_create = dict(old_data["create"]) if isinstance(old_data.get("create"), dict) else None
    edit_cmd = dict(resolved, joint=joint)
    if ("a" in resolved or "b" in resolved) and "angle" not in resolved and old_create and "angle" in old_create:
        edit_cmd["angle"] = old_create["angle"]
    r = doc.session.checked("joint.edit", edit_cmd)
    if new_name != joint and joint in joints_meta:
        joints_meta.pop(joint)
        joints_meta[new_name] = old_data
        doc.set_metadata(meta)
    if old_create is not None:
        old_create["name"] = new_name
        for k in ("type", "a", "b", "flip", "offset", "angle", "limits", "values"):
            if k in edit_cmd:
                old_create[k] = edit_cmd[k]
    return {"joint": r, "anchors": links.record(ws, doc, new_name, old_create)["sides"]}


# Assembly constraints (SolidCraft assembly.constraint.create, #88): a rule between a reference on each part
# (mate, flush, distance, concentric, insert, parallel, perpendicular, angle, tangent, point_on_axis).
# SolidCraft keeps each one as a joint of the kind it needs, so links.record and check_joints follow it like
# a joint; links.repair recreates it through assembly.constraint.create.
CONSTRAINT_TYPES = ("mate", "flush", "distance", "concentric", "insert", "parallel", "perpendicular", "angle",
                    "tangent", "point_on_axis")


def add_constraint(ws, doc, params: dict) -> dict:
    """Create a constraint via SolidCraft assembly.constraint.create and record both side anchors."""
    _checked_joint(doc, params)
    resolved = links.resolve_occurrences(doc.session, params)
    r = doc.session.checked("assembly.constraint.create", resolved)
    name = r.get("name") or resolved.get("name")
    anchors = links.record(ws, doc, name, dict(resolved, name=name, constraint=True))
    return {"constraint": r, "name": name, "anchors": anchors["sides"]}


def edit_constraint(ws, doc, constraint: str, params: dict) -> dict:
    """Change a constraint's rule, gap, angle, facing, name or suppression (assembly.constraint.edit) and record
    its anchors again. Its references stay; to pick new ones, delete it and add a new one."""
    _checked_joint(doc, params, rename_from=constraint)
    meta = doc.metadata()
    joints_meta = meta.get("joints", {})
    old_data = joints_meta.get(constraint) if isinstance(joints_meta.get(constraint), dict) else {}
    old_create = dict(old_data["create"]) if isinstance(old_data.get("create"), dict) else None
    r = doc.session.checked("assembly.constraint.edit", dict(params, constraint=constraint))
    new_name = params.get("name", constraint)
    if new_name != constraint and constraint in joints_meta:
        joints_meta[new_name] = joints_meta.pop(constraint)
        doc.set_metadata(meta)
    if old_create is not None:
        old_create["name"] = new_name
        for k in ("type", "offset", "angle", "flip"):
            if k in params:
                old_create[k] = params[k]
    return {"constraint": r, "name": new_name, "anchors": links.record(ws, doc, new_name, old_create)["sides"]}


def _projected_circle_id(doc, plane: dict, sketch: str, body: str, edge: dict) -> str:
    """Id of the curve a projected circular edge gets in a new sketch, read from SolidCraft's own
    `sketch.project` reply (`created.curves`) inside a checkpoint that is restored afterwards.
    Works in connect mode too, where `session.engine_version` is the CLI's rather than the app's (#246)."""
    cp = None
    try:
        res_cp = doc.session.cmd("edit.checkpoint")
        cp = res_cp.get("checkpoint") if isinstance(res_cp, dict) else None
    except Exception:
        cp = None
    created_sketch = False
    probe_err = None
    try:
        doc.session.cmd("sketch.create", {"plane": plane, "name": sketch})
        created_sketch = True
        res = doc.session.cmd("sketch.project", {"refs": [{"edge": edge["mid"], "body": body}]})
    except Exception as e:
        probe_err = e
        raise
    finally:
        restored = False
        restore_err = None
        if cp is not None:
            try:
                doc.session.cmd("edit.restore_checkpoint", {"checkpoint": cp})
                restored = True
            except Exception as e:
                restore_err = e
        if not restored and created_sketch:
            try:
                doc.session.cmd("sketch.cancel")
            except Exception as cancel_err:
                detail = f"restore_checkpoint failed ({restore_err}); " if restore_err is not None else ""
                msg = (f"{detail}failed to cancel temporary sketch {sketch!r} after probing projected curve id "
                       f"(session may still have an open sketch): {cancel_err}")
                if probe_err is not None:
                    raise RuntimeError(f"{probe_err}; {msg}") from probe_err
                raise RuntimeError(msg) from cancel_err
    curves = (res.get("created") or {}).get("curves") if isinstance(res, dict) else None
    if not curves and isinstance(res, dict):
        link_list = res.get("links") or []
        if link_list and isinstance(link_list[0], dict):
            curves = link_list[0].get("curves")
    if curves:
        return curves[0]
    raise RuntimeError(f"sketch.project returned no curve id for projected circular edge: {res!r}")


def _circle_from_edge(e: dict):
    """If edge e is a circle or circular arc, return (radius, center, edge). Otherwise None."""
    a, m, b = e.get("start"), e.get("mid"), e.get("end")
    if not (a and m and b and "length" in e):
        return None
    length = e["length"]
    chord = g.norm(g.sub(b, a))
    if abs(chord - length) < 1e-6:
        return None  # straight line
    if chord < 1e-5:
        # Full closed circle where start and end coincide; mid is opposite to start
        center = g.scale(g.add(a, m), 0.5)
        radius = g.norm(g.sub(m, center))
        if radius > 1e-4 and abs(2.0 * math.pi * radius - length) / max(length, 1e-6) < 0.05:
            return (radius, center, e)
        return None
    v1 = g.sub(m, a)
    v2 = g.sub(b, a)
    w = g.cross(v1, v2)
    w2 = g.dot(w, w)
    if w2 < 1e-12:
        return None
    term1 = g.scale(g.cross(v2, w), g.dot(v1, v1))
    term2 = g.scale(g.cross(w, v1), g.dot(v2, v2))
    offset = g.scale(g.add(term1, term2), 1.0 / (2.0 * w2))
    center = g.add(a, offset)
    radius = g.norm(offset)
    if radius < 1e-4:
        return None
    ua = g.scale(g.sub(a, center), 1.0 / radius)
    um = g.scale(g.sub(m, center), 1.0 / radius)
    ub = g.scale(g.sub(b, center), 1.0 / radius)
    cos_am = max(-1.0, min(1.0, g.dot(ua, um)))
    cos_mb = max(-1.0, min(1.0, g.dot(um, ub)))
    angle = math.acos(cos_am) + math.acos(cos_mb)
    arc_len = radius * angle
    if abs(arc_len - length) / max(length, 1e-6) < 0.05:
        return (radius, center, e)
    return None


def centred_hole_commands(doc, params: dict) -> list[dict]:
    """A hole in the middle of the clicked planar face that stays there (design intent rule): on a face with
    two opposite straight edges, a sketch with a construction line between their midpoints; on a circular face
    (cylinder, flange, ring), a sketch with the largest circular edge projected and the hole centre concentric
    to it. params: the hole's (solid.hole), with position on the face and direction into it, plus centre: true."""
    from .documents import ASSEMBLY
    if getattr(doc, "kind", None) == ASSEMBLY:  # #281: it would edit the assembly's timeline, not the part
        raise ValueError("a centred hole edits a part: open the part (or connect to the part's window), not the "
                         "assembly, so the hole stays a feature of the part file")
    pos, direction = params.get("position"), params.get("direction")
    if not (isinstance(pos, list) and len(pos) == 3 and isinstance(direction, list) and len(direction) == 3):
        raise ValueError("a centred hole needs a clicked face (position and direction)")
    pos, n = [float(c) for c in pos], g.unit([-float(c) for c in direction])
    face, body, face_edges = None, None, []
    for b in doc.session.cmd("document.inspect").get("bodies", []):
        name = b.get("name") if isinstance(b, dict) else b
        body_faces = doc.session.cmd("model.faces", {"body": name}).get("faces", [])
        body_edges = None
        if any(f.get("surface_type") == "other" and not f.get("plane_normal") for f in body_faces):
            body_edges = doc.session.cmd("model.edges", {"body": name}).get("edges", [])
            g.fill_plane_normals(doc.session, name, body_faces, body_edges)
        for f in body_faces:
            pn = f.get("plane_normal")
            if pn and not f.get("cylinder") and not f.get("cone") and g.dot(g.unit(pn), n) > 0.999 and abs(g.dot(g.sub(pos, f["point"]), n)) < 1e-4:
                all_edges = body_edges if body_edges is not None else doc.session.cmd("model.edges", {"body": name}).get("edges", [])
                edges = [e for e in all_edges if g.edge_touches(e["name"], f["name"])]
                if edges:
                    pts = [e[k] for e in edges for k in ("start", "end")]
                    lo = [min(p[i] for p in pts) - 1e-4 for i in range(3)]
                    hi = [max(p[i] for p in pts) + 1e-4 for i in range(3)]
                    for e in edges:
                        circ = _circle_from_edge(e)
                        if circ:
                            r_c, c_c, _ = circ
                            for i in range(3):
                                span = r_c * math.sqrt(max(0.0, 1.0 - n[i] ** 2))
                                lo[i] = min(lo[i], c_c[i] - span - 1e-4)
                                hi[i] = max(hi[i], c_c[i] + span + 1e-4)
                    if all(lo[i] <= pos[i] <= hi[i] for i in range(3)):
                        face, body, face_edges = f, name, edges
                        break
        if face:
            break
    if face is None:
        raise ValueError("no planar face at the clicked point")

    names = {f.get("name") for f in doc.session.cmd("document.inspect").get("timeline", [])}
    k = 1
    while f"Hole centre {k}" in names:
        k += 1
    sketch = f"Hole centre {k}"
    hole = {key: v for key, v in params.items() if key not in ("centre", "position", "references")}
    hole.update({"sketch": sketch, "points": ["c"]})

    lines = [e for e in face_edges if abs(g.norm(g.sub(e["end"], e["start"])) - e["length"]) < 1e-6]
    # one of several pieces of a side (a notch lies between them) does not have the side's middle (#486)
    sides = len(lines)
    lines = [e for e in lines if not any(o is not e and all(g.dist_to_line(o[k], e["start"], g.unit(g.sub(e["end"], e["start"]))) < 1e-4
                                                            for k in ("start", "end")) for o in lines)]
    notched = len(lines) < sides
    rim = [e[k] for e in face_edges for k in ("start", "mid", "end") if e.get(k)]

    def outside(a: dict, b: dict, da: list[float]) -> bool:
        """Whether the whole face lies between the two lines: they are its sides, not those of a notch or a window."""
        across = g.sub(g.sub(b["mid"], a["mid"]), g.scale(da, g.dot(g.sub(b["mid"], a["mid"]), da)))
        gap, way = g.norm(across), g.unit(across)
        return all(-1e-4 <= g.dot(g.sub(p, a["mid"]), way) <= gap + 1e-4 for p in rim)
    # the largest circular edge, where it goes round the whole face: a notch, a bore or a rounded corner has its middle elsewhere (#501)
    circles = [c for c in map(_circle_from_edge, face_edges) if c is not None]
    largest = circle = max(circles, key=lambda c: (round(c[0], 6), round(c[2]["length"], 6), c[2]["name"]), default=None)
    if circle and any(g.norm(g.sub(p, circle[1])) > circle[0] + 1e-4 for p in rim):
        circle = None

    def material(points: list[list[float]]) -> list[bool] | None:
        """Whether the body is there just below these points of the face; None where SolidCraft cannot say (a mesh, an older version)."""
        try:
            return [x == "inside" for x in g._classes(doc.session, body, [g.sub(p, g.scale(n, 1e-2)) for p in points])]
        except Exception as e:
            if g._needs_probe_fallback(e):
                return None
            raise

    def clear(middle: list[float]) -> None:
        """Refuses a middle in a cutout, where the hole would remove nothing (a U-shaped plate, a window)."""
        r = max((g.eval_length(doc.session, params[k], default=0.0) or 0.0 for k in ("diameter", "cb_diameter", "cs_diameter") if params.get(k)), default=0.0) / 2
        if r <= 0:
            return
        u = g.unit(g.cross(n, [1, 0, 0] if abs(n[0]) < 0.7 else [0, 1, 0]))
        w = g.cross(n, u)
        ring = [g.add(middle, g.add(g.scale(u, 0.99 * r * math.cos(k * math.pi / 8)), g.scale(w, 0.99 * r * math.sin(k * math.pi / 8)))) for k in range(16)]
        there = material([middle, *ring])
        if there is not None and not any(there):
            raise ValueError("the middle of this face lies in a cutout, a hole there would remove nothing. Place the hole with solid.hole at a position")

    def disc(c: tuple) -> bool:
        """Whether more than half of this circle's edge is left and the material lies within it: a disc with ears or a tab (#501)."""
        r, mid = c[:2]
        left = sum(o[2]["length"] for o in circles if abs(o[0] - r) < 1e-4 and g.norm(g.sub(o[1], mid)) < 1e-4)
        if left <= 1.01 * math.pi * r:
            return False
        way = g.unit(g.sub(c[2]["mid"], mid))
        return material([g.add(mid, g.scale(way, r - 1e-2)), g.add(mid, g.scale(way, r + 1e-2))]) == [True, False]
    best = None
    for i, a in enumerate(lines):
        da = g.unit(g.sub(a["end"], a["start"]))
        for b in lines[i + 1:]:
            db = g.unit(g.sub(b["end"], b["start"]))
            if abs(abs(g.dot(da, db)) - 1) < 1e-6:
                gap = g.norm(g.sub(g.sub(b["mid"], a["mid"]), g.scale(da, g.dot(g.sub(b["mid"], a["mid"]), da))))
                if gap > 1e-6 and (not notched and not circle or outside(a, b, da)) and (best is None or a["length"] + b["length"] > best[0]):
                    best = (a["length"] + b["length"], a, b, da)
    if not circle and largest and (best is None or all(g.dist_to_line(largest[1], e["mid"], best[3]) < largest[0] - 1e-4 for e in best[1:3])) and disc(largest):
        # the two sides of a tab both run into the disc, they are not those of the face (#513); a round ear at a corner of a plate
        # reaches only one side, and a bar between two discs of similar size has its middle between them
        if best is None or not any(c[0] >= largest[0] / 2 and g.norm(g.sub(c[1], largest[1])) > 1e-4 and disc(c) for c in circles):
            best, circle = None, largest
    if best is not None:
        _, ea, eb, xd = best
        clear(g.scale(g.add(ea["mid"], eb["mid"]), 0.5))
        yd = g.cross(n, xd)
        origin = g.add(pos, g.scale(n, -g.dot(g.sub(pos, face["point"]), n)))
        uv = lambda q: [round(g.dot(g.sub(q, origin), xd), 6), round(g.dot(g.sub(q, origin), yd), 6)]
        ma, mb = uv(ea["mid"]), uv(eb["mid"])
        mid = [(ma[0] + mb[0]) / 2, (ma[1] + mb[1]) / 2]
        return [
            {"command": "sketch.create", "params": {"plane": {"origin": origin, "x_dir": xd, "y_dir": yd}, "name": sketch}},
            {"command": "sketch.project", "params": {"refs": [{"edge": ea["mid"], "body": body}, {"edge": eb["mid"], "body": body}]}},
            {"command": "sketch.line", "params": {"points": [ma, mb], "ids": ["axis"]}},
            {"command": "sketch.construction", "params": {"curves": ["axis"]}},
            {"command": "sketch.constraint.midpoint", "params": {"point": "axis.start", "line": "l1"}},
            {"command": "sketch.constraint.midpoint", "params": {"point": "axis.end", "line": "l2"}},
            {"command": "sketch.point", "params": {"point": mid, "id": "c", "connect": False}},
            {"command": "sketch.constraint.midpoint", "params": {"point": "c", "line": "axis"}},
            {"command": "sketch.finish", "params": {}},
            {"command": "solid.hole", "params": hole},
        ]

    if circle:
        clear(circle[1])
        circ_radius, circ_center, circ_edge = circle
        xd = g.unit(g.sub(circ_edge["mid"], circ_center))
        yd = g.cross(n, xd)
        origin = g.add(pos, g.scale(n, -g.dot(g.sub(pos, face["point"]), n)))
        uv = lambda q: [round(g.dot(g.sub(q, origin), xd), 6), round(g.dot(g.sub(q, origin), yd), 6)]
        mid = uv(circ_center)
        plane = {"origin": origin, "x_dir": xd, "y_dir": yd}
        curve_id = _projected_circle_id(doc, plane, sketch, body, circ_edge)
        return [
            {"command": "sketch.create", "params": {"plane": plane, "name": sketch}},
            {"command": "sketch.project", "params": {"refs": [{"edge": circ_edge["mid"], "body": body}]}},
            {"command": "sketch.point", "params": {"point": mid, "id": "c", "connect": False}},
            {"command": "sketch.constraint.concentric", "params": {"a": curve_id, "b": "c"}},
            {"command": "sketch.finish", "params": {}},
            {"command": "solid.hole", "params": hole},
        ]

    if notched:
        raise ValueError("the middle of this face is not clear: notches interrupt its sides, no two opposite straight edges are whole. "
                         "Place the hole with solid.hole at a position, or before the notches")
    if largest:
        raise ValueError("the middle of this face is not clear: no circular edge goes round it or most of it, and it has no two opposite straight edges. "
                         "Place the hole with solid.hole at a position")
    raise ValueError("the middle of this face needs two opposite straight edges or a circular edge")

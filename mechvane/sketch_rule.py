"""Sketch ownership, Inventor style: a sketch used by exactly one feature belongs to it and
sits directly before it in the history. Work features (construction planes, axes, points) used
by exactly one sketch or feature belong to it the same way. Shared ones stay rows of their own.
Uses are read from the feature definitions; deleting checks timeline.dependents as well, for uses
a definition does not show (projections inside a sketch)."""


from .solidcraft import SolidCraftError


def timeline(s):
    return s.tool("inspect_design", {"measure": False, "sketches": False})


def is_work_feature(f):
    return f["type"].startswith("Construction")


def references(definition, ids):
    """Names of the sketches and work features a feature definition (timeline.inspect, or a sketch's
    links from sketch.inspect) refers to: sketches by id ("sketch": 2), work features by name
    ({"type": "construction" or "plane", "name": "WP1"}; origin planes are filtered out later)."""
    out = set()

    def walk(v):
        if isinstance(v, dict):
            # A work feature by name (up to 0.21) or by feature id ("feature": 1, since 0.25)
            # (SolidCraft 0.60 types a projected work plane "construction_plane", earlier versions "plane")
            kind = v.get("type")
            if (kind in ("construction", "plane", "axis", "point") or str(kind).startswith("construction_")) \
                    and ("name" in v or "id" in v or "feature" in v):
                out.add(v["name"] if "name" in v else ids.get(v.get("id", v.get("feature"))))
            for k, x in v.items():
                if k in ("sketch", "path_sketch") and isinstance(x, int):
                    out.add(ids.get(x))
                elif k in ("sketch", "path_sketch") and isinstance(x, str) and x in ids.values():
                    out.add(x)
                elif k == "sketches" and isinstance(x, list):
                    for sk in x:
                        if isinstance(sk, int):
                            out.add(ids.get(sk))
                        elif isinstance(sk, str) and sk in ids.values():
                            out.add(sk)
                        else:
                            walk(sk)
                else:
                    walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(definition)
    out.discard(None)
    return out


def consumers(s, tl=None, defs=None):
    """{sketch or work feature: [names of what uses it directly]} for the whole history, read from
    the feature definitions, so suppressed and rolled-back users count too. With a dict `defs`, the
    definitions read on the way are kept there by feature name (the tree signs them, #121)."""
    tl = tl if tl is not None else timeline(s)["timeline"]
    ids = {f["id"]: f["name"] for f in tl}
    out = {f["name"]: [] for f in tl if f["type"] == "Sketch" or is_work_feature(f)}
    for f in tl:
        defn = s.cmd("timeline.inspect", {"feature": f["id"]}).get("definition", {})
        sk_state = None
        if f["type"] == "Sketch":  # projections live in the sketch itself
            try:
                insp = s.cmd("sketch.inspect", {"sketch": f["id"]})
                defn = [defn, insp.get("links", [])]
                # the geometry is not in the definition (SolidCraft lists it as omitted): a changed dimension shows here
                sk_state = {k: insp.get(k) for k in ("curves", "constraints", "points", "plane", "dof")}
            except SolidCraftError:  # not evaluated (rolled back, suppressed): its projections are unknown
                pass
        if defs is not None:
            defs[f["name"]] = [defn, sk_state] if sk_state is not None else defn
        for ref in sorted(references(defn, ids) - {f["name"]}):
            if ref in out:
                out[ref].append(f["name"])
    return out


def owners(cons):
    """{sketch or work feature: its owner} for those with exactly one direct user."""
    return {sk: users[0] for sk, users in cons.items() if len(users) == 1}


def owned_by(own, feature):
    """Everything `feature` owns, directly or through its sketch, nearest first."""
    out = [x for x, o in own.items() if o == feature]
    for x in list(out):
        out += owned_by(own, x)
    return out


def enforce(s):
    """Move everything owned directly before its owner: a feature's own sketches and work features
    stand as one block right before it, a sketch's own work plane right before the sketch.
    Returns what was moved and what SolidCraft refused to move."""
    moved, refused = [], []
    tl = timeline(s)["timeline"]
    own, checked = owners(consumers(s, tl)), 0
    # one move per owned item is the rule, a few more where a sketch takes its own work plane along (#426)
    for _ in range(200 + 4 * len(tl)):
        index = {f["name"]: i for i, f in enumerate(tl)}
        todo = None
        for item, owner in own.items():
            if item in refused:
                continue
            i, j = index[item], index[owner]
            block = set(owned_by(own, owner))
            if i < j and all(f["name"] in block for f in tl[i + 1:j]):
                continue
            todo = (item, owner, j - 1 if i < j else j)
            break
        if todo is None:
            if len(moved) == checked:
                return {"moved": moved, "refused": refused}
            # reading the uses costs two calls per feature, so not after every move, only once the order stands: a move
            # past the end-of-part marker can show or hide a projection
            own, checked = owners(consumers(s, tl)), len(moved)
            continue
        item, owner, position = todo
        try:
            s.cmd("timeline.reorder", {"feature": item, "position": position})
            moved.append({"sketch": item, "before": owner})
        except Exception:  # noqa: BLE001 - SolidCraft refuses moves that would break a feature
            refused.append(item)
            continue
        tl = timeline(s)["timeline"]
    raise RuntimeError("sketch rule did not settle")


def delete_with_owned(s, feature, keep_owned=False):
    """Delete `feature` and what it owns, nearest first (not with `keep_owned`). An owned item something else still
    needs (a use the ownership rule cannot see) is kept. What SolidCraft deletes along (a sketch takes the features
    built on it) and what fails from now on is in the reply and in `warnings` (#426)."""
    tl = timeline(s)["timeline"]
    names = {f["id"]: f["name"] for f in tl}
    owned = [] if keep_owned else owned_by(owners(consumers(s, tl)), feature)
    deleted, kept, failing = [], [], {}

    def delete(item):
        r = s.cmd("timeline.delete", {"features": [item]})
        gone = [names.get(i, str(i)) for i in r.get("deleted", [])]
        deleted.extend([item] + [n for n in gone if n != item])
        failing.update({f["feature"]: f["error"] for f in r.get("failing") or []})
        return [n for n in gone if n != item]

    along = delete(feature)
    for item in owned:
        if item in deleted:
            continue
        d = s.cmd("timeline.dependents", {"feature": item})
        if set(d.get("deleted_with_it", []) + d.get("would_fail", [])) - set(deleted):
            kept.append(item)
        else:
            along += delete(item)
    out = {"deleted": deleted, "kept": kept}
    warnings = []
    if along:
        warnings.append(f"{', '.join(along)} went with {feature}: built on it.")
    failing = [{"feature": n, "error": e} for n, e in failing.items() if n not in deleted]
    if failing:
        out["feature_errors"] = failing
        warnings.append(f"{', '.join(f['feature'] for f in failing)} fail(s) after this change and is left out of the model "
                        "(see feature_errors): fix it, or take the change back.")
    return {**out, "warnings": warnings} if warnings else out

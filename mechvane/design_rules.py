"""Design rule checks for parts: wall thickness, hole edge distances, thread engagement
depth, and FDM printability. Operates via the SolidCraft session."""

import json
import math
import os
import re
import warnings
from pathlib import Path

from . import geometry as g, hole_tables, private_rules
try:
    from . import katalog
except ImportError:
    katalog = None

# The profiles live in data/design_profiles.json, shared with the Rust plugin (plugins/checks), which embeds the
# same file: one source for the thresholds. Values: min_wall_thickness, min_hole_diameter and
# hole_edge_distance_factor in mm (factor x d), thread_depth_factor x d, max_overhang_angle in degrees from
# vertical (null: no constraint), build_direction a unit vector; the check_* switches load their threshold from
# the knowledge catalog (katalog/).
with open(Path(__file__).with_name("data") / "design_profiles.json", encoding="utf-8") as _f:
    PROFILES = json.load(_f)

BUILD_DIRECTIONS = {
    "+Z": [0, 0, 1],
    "-Z": [0, 0, -1],
    "+X": [1, 0, 0],
    "-X": [-1, 0, 0],
    "+Y": [0, 1, 0],
    "-Y": [0, -1, 0],
}


def parse_build_direction(val, allow_vector: bool = True) -> list[float]:
    """Parse build_direction from '+Z|-Z|+X|-X|+Y|-Y' or (if allow_vector) a 3D unit vector."""
    if isinstance(val, str):
        key = val.strip().upper()
        if key in BUILD_DIRECTIONS:
            return list(BUILD_DIRECTIONS[key])
        raise ValueError(
            f"invalid build_direction {val!r}, expected one of: {', '.join(BUILD_DIRECTIONS)}"
        )
    if allow_vector and isinstance(val, (list, tuple)) and len(val) == 3:
        if all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in val):
            n = g.norm(val)
            if n > 1e-9:
                u = [float(x) / n for x in val]
                for vec in BUILD_DIRECTIONS.values():
                    if g.dot(u, vec) > 1.0 - 1e-9:
                        return list(vec)
                return u
    raise ValueError(
        f"invalid build_direction {val!r}, expected one of: {', '.join(BUILD_DIRECTIONS)}"
    )


def _format_build_direction(d: list[float]) -> str:
    for name, vec in BUILD_DIRECTIONS.items():
        if g.dot(d, vec) > 1.0 - 1e-6:
            return f"{name} ({vec})"
    return str([round(x, 4) for x in d])

# ISO metric coarse threads: (nominal_diameter_mm, pitch_mm, tap_drill_diameter_mm), in data/thread_engagement.json
# (shared with the Rust plugin, #372)
ISO_METRIC_THREADS = hole_tables.ISO_METRIC_THREADS


def match_iso_tap_drill(diameter: float) -> tuple[float, float, float] | None:
    """Find ISO metric thread matching tap drill (Kernloch) diameter within +/-0.15 mm."""
    for nom_d, pitch, tap_drill in ISO_METRIC_THREADS:
        if abs(diameter - tap_drill) <= 0.15:
            return nom_d, pitch, tap_drill
    return None


_KATALOG_RULES_CACHE = None


def _load_katalog_verfahrensregeln() -> dict:
    """Load manufacturing rules and parameters from the knowledge catalog (katalog/)."""
    # Fallback defaults in case katalog module or catalog files are unavailable (e.g. Pyodide in browser)
    max_hh = 6.0
    src_hh = "https://www.hubs.com/knowledge-base/how-design-parts-fdm-3d-printing/"
    ruthex_specs = {
        "M2":   {"d_hole": 3.2, "min_depth": 5.0, "L": 4.0, "code": "RX-M2x4"},
        "M2.5": {"d_hole": 4.0, "min_depth": 6.7, "L": 5.7, "code": "RX-M2.5x5.7"},
        "M3":   {"d_hole": 4.0, "min_depth": 6.7, "L": 5.7, "code": "RX-M3x5.7"},
        "M4":   {"d_hole": 5.6, "min_depth": 9.1, "L": 8.1, "code": "RX-M4x8.1"},
        "M5":   {"d_hole": 6.4, "min_depth": 10.5, "L": 9.5, "code": "RX-M5x9.5"},
        "M6":   {"d_hole": 8.0, "min_depth": 13.7, "L": 12.7, "code": "RX-M6x12.7"},
        "M8":   {"d_hole": 9.6, "min_depth": 13.7, "L": 12.7, "code": "RX-M8x12.7"},
    }
    src_ruthex = "https://www.ruthex.de/products/ruthex-gewindeeinsatz-m3-100-stuck-rx-m3x5-7-messing-gewindebuchsen"
    min_corner_r = 1.5
    src_pcr = "https://www.hubs.com/knowledge-base/how-design-parts-cnc-machining/"
    max_hdr = 10.0
    src_hdr = "https://www.hubs.com/knowledge-base/how-design-parts-cnc-machining/"
    src_uc = "https://www.hubs.com/knowledge-base/how-design-parts-cnc-machining/"

    if katalog is not None:
        try:
            entries = katalog.load()
            # 1. Horizontal hole max diameter (FDM)
            e_hh = katalog.get_entry("fdm_liegende_bohrungen_tropfenform", eintraege=entries)
            if e_hh:
                for w in e_hh.get("werte", []):
                    if "grenzdurchmesser" in w.get("name", "").lower():
                        max_hh = float(w["wert"])
                        break
                if e_hh.get("quellen"):
                    src_hh = e_hh["quellen"][0].get("url", src_hh)

            # 2. Ruthex heat-set insert specs (FDM)
            e_ruthex = katalog.get_entry("gewindeeinsaetze_3ddruck_ruthex", eintraege=entries)
            if e_ruthex:
                if e_ruthex.get("quellen"):
                    src_ruthex = e_ruthex["quellen"][0].get("url", src_ruthex)
                werte_map = {w.get("name", ""): w.get("wert") for w in e_ruthex.get("werte", []) if isinstance(w, dict)}
                parsed_specs = {}
                for size in e_ruthex.get("geltungsbereich", {}).get("groesse", []):
                    d_hole = werte_map.get(f"{size} Vorlochbohrung")
                    min_depth = werte_map.get(f"{size} Mindestbohrungstiefe")
                    L = None
                    code = None
                    for k, v in werte_map.items():
                        if k.startswith(f"{size} Länge") and "short" not in k.lower():
                            L = v
                            parts = k.split()
                            if len(parts) >= 3 and parts[2].startswith("RX-"):
                                code = parts[2]
                            break
                    if d_hole is not None and min_depth is not None:
                        parsed_specs[size] = {
                            "d_hole": float(d_hole),
                            "min_depth": float(min_depth),
                            "L": float(L) if L is not None else float(min_depth - 1.0),
                            "code": code or f"RX-{size}",
                        }
                if parsed_specs:
                    ruthex_specs = parsed_specs

            # 3. Pocket corner radius (CNC)
            e_pcr = katalog.get_entry("innenradius_vertikale_kanten_hubs", eintraege=entries)
            if e_pcr:
                for w in e_pcr.get("werte", []):
                    if "mindest-eckenradius" in w.get("name", "").lower() or "mindest-innenradius standard" in w.get("name", "").lower():
                        min_corner_r = float(w["wert"])
                        break
                if e_pcr.get("quellen"):
                    src_pcr = e_pcr["quellen"][0].get("url", src_pcr)

            # 4. Hole depth ratio (CNC)
            e_hdr = katalog.get_entry("bohrungstiefe_fraesen_hubs", eintraege=entries)
            if e_hdr:
                for w in e_hdr.get("werte", []):
                    if "typisch machbare" in w.get("name", "").lower():
                        max_hdr = float(w["wert"])
                        break
                if e_hdr.get("quellen"):
                    src_hdr = e_hdr["quellen"][0].get("url", src_hdr)

            # 5. Undercuts (CNC)
            e_uc = katalog.get_entry("hinterschnitte_fraesen_hubs", eintraege=entries)
            if e_uc and e_uc.get("quellen"):
                src_uc = e_uc["quellen"][0].get("url", src_uc)
        except FileNotFoundError:
            pass
        except Exception as exc:
            warnings.warn(f"Failed to load design rules from katalog: {exc}", stacklevel=2)

    return {
        "max_horizontal_hole_diameter": max_hh,
        "src_horizontal_hole": src_hh,
        "ruthex_specs": ruthex_specs,
        "src_ruthex": src_ruthex,
        "min_pocket_corner_radius": min_corner_r,
        "src_pocket_corner_radius": src_pcr,
        "max_hole_depth_factor": max_hdr,
        "src_hole_depth_ratio": src_hdr,
        "src_undercut": src_uc,
    }


# Rule -> knowledge catalog entry that states the rule's threshold (katalog/eintraege). A rule without an
# entry here has no entry in the catalog that states its value yet: its findings carry no `source`.
RULE_SOURCES = {
    "min_wall_thickness": "mindestwandstaerke_fdm_cnc",
    "hole_edge_distance": "randabstand_bohrung_kante",
    "thread_depth": "einschraubtiefe_werkstoffgruppen",
    "printability": "druckbarkeit_ueberhang_lochdurchmesser",
    "countersink_clearance": "senkung_freiraum_nachbarwand",
    "horizontal_hole": "fdm_liegende_bohrungen_tropfenform",
    "heat_set_insert": "gewindeeinsaetze_3ddruck_ruthex",
    "pocket_corner_radius": "innenradius_vertikale_kanten_hubs",
    "hole_depth_ratio": "bohrungstiefe_fraesen_hubs",
    "undercut": "hinterschnitte_fraesen_hubs",
}

_RULE_SOURCES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rule_sources.json")
_RULE_SOURCE_CACHE = None


def _source_info(entry: dict, q: dict) -> dict:
    """What a finding says about its source `q` of a catalog entry: {entry, titel, url, stelle, zitat}. A book or works
    standard has `werk`, `auflage` and `stelle` instead of a URL. A source of a private entry
    (MECHVANE_KATALOG_EXTRA, #201) is marked `privat` and never carries its quote or file name."""
    out = {"entry": entry["id"], "titel": entry.get("aussage", entry["id"])}
    private = bool(entry.get("_privat"))
    if private:
        out["privat"] = True
    out.update({k: q[k] for k in ("url", "werk", "auflage", "stelle") if q.get(k)})
    if q.get("zitat") and not private:
        out["zitat"] = q["zitat"]
    return out


def rule_sources() -> dict:
    """Source of each mapped rule (see _source_info) from the first source of its
    catalog entry (quote verbatim). Without the catalog the bundled
    rule_sources.json, if present, stands in."""
    global _RULE_SOURCE_CACHE
    if _RULE_SOURCE_CACHE is not None:
        return _RULE_SOURCE_CACHE
    out = {}
    if katalog is not None:
        try:
            entries = katalog.load()
            for rule, entry_id in RULE_SOURCES.items():
                e = katalog.get_entry(entry_id, eintraege=entries)
                if e and e.get("quellen"):
                    out[rule] = _source_info(e, e["quellen"][0])
        except Exception as exc:
            warnings.warn(f"Failed to load rule sources from katalog: {exc}", stacklevel=2)
    if not out and os.path.exists(_RULE_SOURCES_FILE):
        try:
            with open(_RULE_SOURCES_FILE, encoding="utf-8") as fp:
                out = json.load(fp)
        except Exception:
            out = {}
    _RULE_SOURCE_CACHE = out
    return out


def _profile_source(rule: str, src: dict, cfg: dict) -> dict:
    """Swap a rule's source for the one the profile names in `source_select` (design_profiles.json).

    A catalog entry may serve several processes (min wall thickness: FDM and CNC); its first source is the FDM one.
    The profile picks another source of the same entry by URL, and `titel_contains` keeps only the sentences of the
    entry's statement (`aussage`) that contain the word. Without the catalog, or when the URL is not found, the
    source stays as it is. The Rust plugin (plugins/checks, `common::profile_source`) does the same."""
    sel = (cfg.get("source_select") or {}).get(rule)
    if not sel or katalog is None:
        return src
    try:
        e = katalog.get_entry(src.get("entry"), eintraege=katalog.load())
    except Exception:
        return src
    q = next((q for q in (e or {}).get("quellen", []) if q.get("url") == sel.get("url")), None)
    if q is None:
        return src
    out = _source_info(e, q)
    word = sel.get("titel_contains")
    if word:
        parts = [p for p in str(e.get("aussage", "")).split(". ") if word in p]
        if parts:
            titel = ". ".join(parts)
            out["titel"] = titel if titel.endswith(".") else titel + "."
    return out


def _apply_private_rules(cfg: dict, profile: str | dict, material: str | None, problems: list) -> dict:
    """Thresholds from private catalog entries (#236, see private_rules) into `cfg`; returns the decisions, {} without
    MECHVANE_KATALOG_EXTRA. What could not be read goes to `problems`: a rule of your own that silently does not count is
    worse than none."""
    if katalog is None or not os.environ.get(katalog.EXTRA_ENV, "").strip():
        return {}
    if katalog.extra_dir() is None:
        problems.append(f"{katalog.EXTRA_ENV} is set but names no folder: only public values were used")
        return {}
    try:
        entries = katalog.load(problems=problems)
    except FileNotFoundError:
        return {}
    keys = {rule: key for rule, (key, _) in private_rules.THRESHOLDS.items()}
    public = {rule: cfg[key] for rule, key in keys.items() if cfg.get(key) is not None}
    off = {}
    if cfg.get("thread_depth_unknown"):
        off["thread_depth"] = "threads in this material are not checked"
        public.pop("thread_depth", None)  # a material without a value stays unchecked
    fixed = [rule for rule, key in keys.items() if isinstance(profile, dict) and key in profile]
    if material and "thread_depth" in fixed:
        fixed.remove("thread_depth")  # the table replaced the caller's factor
    got = private_rules.resolve(entries, public, RULE_SOURCES, profile if isinstance(profile, str) else None, material, fixed,
                                tuple(hole_tables.MATERIAL_ENGAGEMENT_DEPTHS), tuple(PROFILES), off, problems)
    for rule, d in got.items():
        if d["privat"]:
            cfg[keys[rule]] = d["wert"]
            if rule == "thread_depth":
                cfg["thread_depth_basis"] = (f" in {material}" if material else "") + ", private value"
    return got


def _factor(x: float) -> str:
    """A factor in a message: one decimal, more only when the value has more (1.25 is not 1.2)."""
    return f"{x:.1f}" if abs(x - round(x, 1)) < 1e-9 else f"{x:g}"


def _private_message(rule: str, message: str, value: float) -> str:
    """A message about a private threshold: it must not credit the public guide with it."""
    message = message.replace("standard twist drill ratio 10 × d", f"{value:g} × d")
    message = re.sub(r"\s*\(Hubs \w+ guide\)|, Hubs \w+ guide", "", message)
    return message if "private value" in message else f"{message} [private value]"


def _private_source(rule: str, decision: dict) -> dict:
    """Source of a finding whose threshold comes from a private entry, with the public value it took the place of."""
    e = decision["privat"]
    out = _source_info(e, (e.get("quellen") or [{}])[0])
    out["oeffentlich"] = {"entry": RULE_SOURCES.get(rule), "wert": decision["oeffentlich"]}
    return out


def get_katalog_verfahrensregeln(reload: bool = False) -> dict:
    global _KATALOG_RULES_CACHE
    if _KATALOG_RULES_CACHE is None or reload:
        _KATALOG_RULES_CACHE = _load_katalog_verfahrensregeln()
    return _KATALOG_RULES_CACHE


def _get_cfg(profile: str | dict, build_direction: str | list[float] | None = None) -> dict:
    kt = get_katalog_verfahrensregeln()
    if isinstance(profile, str):
        if profile not in PROFILES:
            raise ValueError(f"unknown profile {profile!r}, available: {', '.join(PROFILES)}")
        base = dict(PROFILES[profile])
    elif isinstance(profile, dict):
        base = dict(PROFILES.get("fdm_0.4", {}))
        base.update(profile)
    else:
        raise TypeError(f"profile must be str or dict, got {type(profile).__name__}")
    if base.get("check_horizontal_holes") and "max_horizontal_hole_diameter" not in base:
        base["max_horizontal_hole_diameter"] = kt["max_horizontal_hole_diameter"]
    if base.get("check_pocket_corner_radius") and "min_pocket_corner_radius" not in base:
        base["min_pocket_corner_radius"] = kt["min_pocket_corner_radius"]
    if base.get("check_hole_depth_ratio") and "max_hole_depth_factor" not in base:
        base["max_hole_depth_factor"] = kt["max_hole_depth_factor"]
    if build_direction is not None:
        base["build_direction"] = parse_build_direction(build_direction)
    elif base.get("build_direction") is not None:
        base["build_direction"] = parse_build_direction(base["build_direction"])
    else:
        base["build_direction"] = [0, 0, 1]
    return base


_eval_length = g.eval_length


def _extract_holes(session, body_name: str, faces: list[dict], bbox: dict,
                   timeline_map: dict, threads: list[dict], problems: list[str] | None = None) -> tuple[list[dict], list[dict], list[dict]]:
    """Group cylindrical faces sharing an axis and radius into logical holes, external cylinders and open
    rounds: the concave half of a slot end or an edge notch. Open rounds are no holes (#130), but the wall
    behind them is measured like a hole's, towards their closed side only (`closed_side`)."""
    cyl_faces = [f for f in faces if f.get("cylinder")]
    feat_cyl_faces = {}
    for f in cyl_faces:
        parts = f["name"].split(":")
        fid = parts[0] if parts[0].startswith("F") and parts[0][1:].isdigit() else None
        feat_cyl_faces.setdefault(fid, []).append(f)

    groups = []
    for f_list in feat_cyl_faces.values():
        groups.extend(g.group_cylindrical_faces(f_list))

    is_hole_list = g.classify_hole_groups(session, body_name, groups, timeline_map, threads, bbox, keep_open=True,
                                          problems=problems)

    holes = []
    ext_cylinders = []
    open_rounds = []
    for grp, is_hole in zip(groups, is_hole_list):
        r = grp[0]["cylinder"]["radius"]
        d = 2.0 * r
        axis = g.unit(grp[0]["cylinder"]["axis"])
        p0 = grp[0]["cylinder"]["origin"]
        total_area = sum(f["area"] for f in grp)
        length = g.cylinder_group_length(grp)

        # Center along axis
        weighted_t = sum(f["area"] * g.dot(g.sub(f["centroid"], p0), axis) for f in grp) / total_area
        center = g.add(p0, g.scale(axis, weighted_t))
        rep_pt = grp[0].get("point") or grp[0].get("centroid") or center

        if not is_hole:
            ext_cylinders.append({
                "faces": [f["name"] for f in grp],
                "representative_point": rep_pt,
                "radius": r,
                "diameter": d,
                "axis": axis,
                "origin": p0,
                "center": center,
                "length": length,
                "arcs": g.cylinder_group_arcs(grp),
            })
            continue

        # Associated feature id from face name F{id}:...
        feat_id = None
        for f in grp:
            parts = f["name"].split(":")
            if parts[0].startswith("F") and parts[0][1:].isdigit():
                feat_id = int(parts[0][1:])
                break
        feat_info = timeline_map.get(feat_id, {})

        # Blind hole check
        is_blind = False
        if feat_info.get("type") == "HoleFeature":
            defn = feat_info.get("definition", {})
            if "depth" in defn and "to" not in defn:
                # the floor of a counterbore or countersink is no hole bottom
                end_caps = [f for f in faces if f["name"].startswith(f"F{feat_id}:") and not f.get("cylinder")
                            and ":cbore:" not in f["name"] and ":csink:" not in f["name"]] if feat_id is not None else []
                if end_caps:
                    is_blind = True
        else:
            is_blind = g.has_floor(faces, feat_id, center, axis, r, length)

        closed_side = g.cylinder_group_closed_side(grp)
        (open_rounds if closed_side else holes).append({
            "closed_side": closed_side,
            "faces": [f["name"] for f in grp],
            "representative_point": grp[0]["point"],
            "radius": r,
            "diameter": d,
            "axis": axis,
            "center": center,
            "length": length,
            "feature": feat_info,
            "is_blind": is_blind,
            "thread": None,
        })

    # Thread match: internal threads matched by collinearity and axial overlap.
    # Each thread is assigned to at most one hole, matching highest axial overlap first.
    candidates = []
    for h_idx, h in enumerate(holes):
        h_axis = h["axis"]
        h_center = h["center"]
        h_L = h.get("length", 0.0)
        c_proj = g.dot(h_center, h_axis)
        h_t_min = c_proj - h_L / 2.0
        h_t_max = c_proj + h_L / 2.0
        for th_idx, th in enumerate(threads):
            if not th.get("internal"):
                continue
            th_axis = th.get("axis")
            if th_axis and not g.parallel(th_axis, h_axis, tol=1e-3):
                continue
            if g.dist_to_line(th["axis_point"], h_center, h_axis) >= 0.05:
                continue
            t_axis = g.unit(th_axis) if th_axis else h_axis
            th_start_pt = g.add(th["axis_point"], g.scale(t_axis, th.get("start", 0.0)))
            th_end_pt = g.add(th["axis_point"], g.scale(t_axis, th.get("end", 0.0)))
            t_th_start = g.dot(th_start_pt, h_axis)
            t_th_end = g.dot(th_end_pt, h_axis)
            th_t_min = min(t_th_start, t_th_end)
            th_t_max = max(t_th_start, t_th_end)
            overlap = min(h_t_max, th_t_max) - max(h_t_min, th_t_min)
            axial_dist = abs((th_t_min + th_t_max) / 2.0 - c_proj)
            if overlap > -0.05:
                candidates.append((overlap, -axial_dist, h_idx, th_idx))

    used_holes = set()
    used_threads = set()
    for overlap, neg_dist, h_idx, th_idx in sorted(candidates, reverse=True):
        if h_idx not in used_holes and th_idx not in used_threads:
            holes[h_idx]["thread"] = threads[th_idx]
            used_holes.add(h_idx)
            used_threads.add(th_idx)

    return holes, ext_cylinders, open_rounds


OVERHANG_TOL = 0.5  # degrees: a 45 degree chamfer, the usual cure for an overhang, lies on the limit and not beyond it


def _longest_run(session, body: str, hole: dict, edges: list[dict], span: tuple[float, float] | None = None) -> float | None:
    """How much of a hole one lug holds, where it crosses separate lugs (a fork): its longest piece, within `span` along
    its axis if given. Pieces with material beside the gap on two opposite sides (a channel crossing the hole, not the web of
    a fork) belong together, without the gap.
    None if the hole is in one piece or a face has no edges to tell (#397). Raises when SolidCraft refuses to look into the gaps:
    the pieces alone would be too short (#422)."""
    axis, ranges = hole["axis"], []
    for name in hole["faces"]:
        ts = [g.dot(p, axis) for e in edges if g.edge_touches(e.get("name", ""), name) for p in (e["start"], e["end"])]
        if not ts:
            return None
        ranges.append([min(ts), max(ts)])
    runs = []
    for lo, hi in sorted(ranges):
        if runs and lo <= runs[-1][1] + 0.05:
            runs[-1][1] = max(runs[-1][1], hi)
        else:
            runs.append([lo, hi])
    if len(runs) < 2:
        return None
    u = g.unit(g.cross(axis, [1.0, 0.0, 0.0] if abs(axis[0]) < 0.9 else [0.0, 1.0, 0.0]))
    w = g.cross(axis, u)
    base = g.sub(hole["center"], g.scale(axis, g.dot(hole["center"], axis)))
    probes = []  # in the middle of each gap, eight points around the hole at one, two and three diameters off its axis
    for a, b in zip(runs, runs[1:]):
        mid = g.add(base, g.scale(axis, (a[1] + b[0]) / 2.0))
        probes += [g.add(mid, g.add(g.scale(u, m * hole["diameter"] * math.cos(k * math.pi / 4)),
                                    g.scale(w, m * hole["diameter"] * math.sin(k * math.pi / 4)))) for m in (1, 2, 3) for k in range(8)]
    inside = [r.get("class") == "inside" for r in session.cmd("inspect.classify_points", {"body": body, "points": probes})["results"]]
    if span:
        runs = [[max(lo, min(span)), min(hi, max(span))] for lo, hi in runs]
    held = [max(0.0, runs[0][1] - runs[0][0])]
    for i, (lo, hi) in enumerate(runs[1:]):
        length = max(0.0, hi - lo)
        at = inside[24 * i:24 * i + 24]
        if any(at[8 * m + k] and at[8 * m + k + 4] for m in range(3) for k in range(4) if at):
            held[-1] += length
        else:
            held.append(length)
    return max(held)


def _free_edges(session, body: str, c: list[float], axis: list[float], r: float, corners: list[tuple], own_rounds: list[tuple],
                span: tuple[float, float], nearer_than: float, unasked: list[str]) -> list[tuple]:
    """Of the edges beside a hole that has its own round (a boss, a lug, a plate's round corner) those the hole could break out to (#407):
    at the edge's height the material reaches from the hole to the edge and ends there, and that end is not the round itself.
    So a rib, a chamfer or a foot rounding on a boss is no edge. Only edges nearer than the nearest face matter.
    When SolidCraft refuses to look, all of them count and the reason goes to `unasked`."""
    asked, points = {}, []
    for p, name, (lo, hi) in corners:
        dist, lo, hi = g.norm(p), max(lo, span[0]), min(hi, span[1])
        key = tuple(round(x, 3) for x in (*p, lo, hi))
        if dist >= nearer_than or key in asked:
            continue
        asked[key] = (p, name, (lo, hi))
        for part in (0.25, 0.5, 0.75):
            at = g.add(c, g.scale(axis, lo + part * (hi - lo) - g.dot(c, axis)))
            points += [g.add(at, g.scale(g.unit(p), x)) for x in _along(r, dist)]
    try:
        classes = g._classes(session, body, points) if points else []
    except Exception as e:
        unasked.append(str(e).strip().split("\n")[0][:200])
        return list(asked.values())
    out = []
    for k, (p, name, (lo, hi)) in enumerate(asked.values()):
        for m, part in enumerate((0.25, 0.5, 0.75)):
            at, height = 5 * (3 * k + m), lo + part * (hi - lo)
            own = any(abs(g.norm(p) - ec["radius"]) < 1e-2 and t0 - 1e-3 <= height <= t1 + 1e-3 for ec, t0, t1 in own_rounds)
            if not own and classes[at:at + 4] == ["inside"] * 4 and classes[at + 4] == "outside":
                out.append((p, name, (lo, hi)))
                break
    return out


def _along(r: float, dist: float) -> list[float]:
    """Distances from the axis: four between the hole and an edge at `dist`, the last just before it, and one just behind it."""
    return [r + part * (dist - r) for part in (0.25, 0.5, 0.75)] + [dist - 1e-2, dist + 1e-2]


def _check_body(session, body: dict, timeline_map: dict, threads: list[dict], cfg: dict) -> dict:
    faces = session.cmd("model.faces", {"body": body["name"]}).get("faces", [])
    # no fallback: without edges the distances to an edge are missing and a rule would say "ok" on them (#417)
    edges = session.cmd("model.edges", {"body": body["name"]}).get("edges", [])
    bbox = body["bbox"]
    guessed: list[str] = []
    holes, ext_cyls, open_rounds = _extract_holes(session, body["name"], faces, bbox, timeline_map, threads, guessed)

    rules = {
        "min_wall_thickness": {"status": "ok", "findings": []},
        "hole_edge_distance": {"status": "ok", "findings": []},
        "thread_depth": {"status": "ok", "findings": []},
        "printability": {"status": "ok", "findings": []},
        "countersink_clearance": {"status": "ok", "findings": []},
        "horizontal_hole": {"status": "ok", "findings": []},
        "heat_set_insert": {"status": "ok", "findings": []},
        "pocket_corner_radius": {"status": "ok", "findings": []},
        "hole_depth_ratio": {"status": "ok", "findings": []},
        "undercut": {"status": "ok", "findings": []},
    }
    if guessed:  # a hole taken for a pin is not measured: the rules that read every hole must not pass on it (#417)
        for rule, runs in (("min_wall_thickness", True), ("hole_edge_distance", True), ("thread_depth", True),
                           ("printability", bool(cfg.get("min_hole_diameter"))), ("heat_set_insert", bool(cfg.get("check_heat_set_inserts"))),
                           ("horizontal_hole", cfg.get("max_horizontal_hole_diameter") is not None),
                           ("hole_depth_ratio", cfg.get("max_hole_depth_factor") is not None)):
            if not runs:
                continue
            rules[rule] = {"status": "warn", "findings": [{
                "status": "warn", "location": {"body": body["name"]},
                "message": f"Holes and pins could not be told apart for certain: {guessed[0]}", "value": None, "threshold": None}]}

    if body.get("closed") is False:  # surfaces enclose no material: nothing to measure is no pass (#419)
        rules["min_wall_thickness"]["status"] = "warn"
        rules["min_wall_thickness"]["findings"].append({
            "status": "warn", "location": {"body": body["name"]},
            "message": f"{body['name']} is a surface or an open mesh, not a solid: the rules cannot judge it, thicken it or stitch it closed",
            "value": None, "threshold": None})

    # A countersink tool only leaves its flat top face (`csink:base`) when it cut material above
    # the entry face, i.e. it notched a neighbouring wall (SolidCraft cuts the cone past the entry).
    for f in faces:
        if f.get("name", "").split("#")[0].endswith(":csink:base"):
            rules["countersink_clearance"]["status"] = "fail"
            rules["countersink_clearance"]["findings"].append({
                "status": "fail",
                "location": {"point": f.get("point") or f.get("centroid"), "face": f["name"]},
                "message": (f"Countersink cuts into material above its entry face (face {f['name']}): "
                            "a neighbouring wall is notched, move the hole away or use a counterbore"),
            })

    min_wall = cfg["min_wall_thickness"]
    edge_factor = cfg["hole_edge_distance_factor"]

    # 1. Hole edge distance and wall thickness to boundaries; an open round (slot end, notch) only towards the
    # side its wall is on: its open side faces the cut-out it belongs to, not material (#130)
    unasked: list[str] = []
    for h in holes + open_rounds:
        c, r, d, axis = h["center"], h["radius"], h["diameter"], h["axis"]
        closed = h.get("closed_side")

        def towards_wall(direction) -> bool:
            return closed is None or g.dot(direction, closed) > 0.1  # not across (perpendicular to) the opening

        # Axial range of the hole along its cylinder axis
        hole_edges = [e for e in edges if any(g.edge_touches(e.get("name", ""), fn) for fn in h["faces"])]
        if hole_edges:
            hole_pts = [e["start"] for e in hole_edges] + [e["end"] for e in hole_edges]
            t_h_min = min(g.dot(pt, axis) for pt in hole_pts)
            t_h_max = max(g.dot(pt, axis) for pt in hole_pts)
        else:
            c_proj = g.dot(c, axis)
            L = h.get("length", 0.0)
            t_h_min = c_proj - L / 2.0
            t_h_max = c_proj + L / 2.0
        h["t_range"] = (t_h_min, t_h_max)

        side_faces = [f for f in faces if f.get("plane_normal") and not f.get("cylinder") and abs(g.dot(f["plane_normal"], axis)) < 0.1]
        dist_faces, corners = [], []  # corners: edges beside the hole, (vector from the hole across its axis, face, stretch along it)
        for sf in side_faces:
            n = sf["plane_normal"]
            v_to_plane = g.sub(sf["point"], c)
            signed_dist = g.dot(v_to_plane, n)
            # Face normal must point outward from the hole, not inward as in interior steps/pockets
            if signed_dist < -1e-4 or not towards_wall(n):
                continue

            f_edges = [e for e in edges if g.edge_touches(e.get("name", ""), sf["name"])]
            if f_edges:
                sf_pts = [e["start"] for e in f_edges] + [e["end"] for e in f_edges]
                t_sf_min = min(g.dot(pt, axis) for pt in sf_pts)
                t_sf_max = max(g.dot(pt, axis) for pt in sf_pts)
                # Face must actually overlap the hole along the hole axis
                overlap = min(t_sf_max, t_h_max) - max(t_sf_min, t_h_min)
                if overlap < 1e-3:
                    continue

                # Beside the hole in the transverse direction (the corner of a notch): the face's nearest edge counts (#397)
                u_trans = g.unit(g.cross(axis, n))
                u_hole = g.dot(c, u_trans)
                u_sf_min = min(g.dot(pt, u_trans) for pt in sf_pts)
                u_sf_max = max(g.dot(pt, u_trans) for pt in sf_pts)
                if u_hole < u_sf_min - r - 1e-4 or u_hole > u_sf_max + r + 1e-4:
                    aside = u_sf_min - u_hole if u_hole < u_sf_min else u_sf_max - u_hole
                    corners.append((g.add(g.scale(n, signed_dist), g.scale(u_trans, aside)), sf["name"], (t_sf_min, t_sf_max)))
                    continue

            dist = abs(signed_dist)
            dist_faces.append((dist, sf["name"]))

        def _stretch(ec) -> tuple[float, float]:
            """The cylinder's range along the hole's axis."""
            ec_edges = [e for e in edges if any(g.edge_touches(e.get("name", ""), fn) for fn in ec["faces"])]
            if ec_edges:
                ts = [g.dot(pt, axis) for e in ec_edges for pt in (e["start"], e["end"])]
                return min(ts), max(ts)
            mid = g.dot(ec["center"], axis)
            return mid - ec.get("length", 0.0) / 2.0, mid + ec.get("length", 0.0) / 2.0

        around = 0.0  # radius of the widest outer cylinder on the same axis: a tube, a bush, a boss
        own_rounds = []  # such rounds, also where they do not go all the way round (a boss in a corner, a lug, a plate's corner)
        # Non-coaxial external cylindrical walls contribute to edge distance
        for ec in ext_cyls:
            if not g.parallel(axis, ec["axis"], tol=1e-3):
                continue
            d_axes = g.dist_to_line(c, ec["origin"], ec["axis"])
            if d_axes < 0.05:
                # Coaxial cylinder (Dom): handled in wall thickness check below
                t0, t1 = _stretch(ec)
                if ec["radius"] > r + 1e-4 and min(t1, t_h_max) - max(t0, t_h_min) >= 1e-3:  # not a pin standing in the hole
                    own_rounds.append((ec, t0, t1))
                    if ec["arcs"] is None:
                        around = max(around, ec["radius"])
                continue
            facing = g.arcs_face(ec["arcs"], c, ec["origin"], ec["axis"])
            if facing and not towards_wall(g.unit(g.sub(g.sub(ec["center"], c), g.scale(axis, g.dot(g.sub(ec["center"], c), axis))))):
                continue
            ec_edges = [e for e in edges if any(g.edge_touches(e.get("name", ""), fn) for fn in ec["faces"])]
            if ec_edges:
                ec_pts = [e["start"] for e in ec_edges] + [e["end"] for e in ec_edges]
                t_ec_min = min(g.dot(pt, axis) for pt in ec_pts)
                t_ec_max = max(g.dot(pt, axis) for pt in ec_pts)
            else:
                c_proj = g.dot(ec["center"], axis)
                L = ec.get("length", 0.0)
                t_ec_min = c_proj - L / 2.0
                t_ec_max = c_proj + L / 2.0
            overlap = min(t_ec_max, t_h_max) - max(t_ec_min, t_h_min)
            if overlap < 1e-3:
                continue

            if not facing:
                if ec_edges:  # the round looks away from the hole: its ends count
                    corners += [(g.sub(g.sub(p, c), g.scale(axis, g.dot(g.sub(p, c), axis))), ec["faces"][0],
                                 (t_ec_min, t_ec_max)) for p in ec_pts]
                continue
            if d_axes + r <= ec["radius"] + 1e-4:
                dist = ec["radius"] - d_axes
            else:
                dist = d_axes - ec["radius"]
            dist_faces.append((dist, ec["faces"][0]))

        corners = [x for x in corners if g.norm(x[0]) > r + 1e-3 and towards_wall(g.unit(x[0]))]
        if own_rounds:
            corners = _free_edges(session, body["name"], c, axis, r, corners, own_rounds, (t_h_min, t_h_max),
                                  min((d for d, _ in dist_faces), default=float("inf")), unasked)
        dist_faces += [(g.norm(p), name) for p, name, _ in corners]

        # Distance to bounding box only along lateral axes orthogonal to cylinder axis
        d_box = []
        for i in (0, 1, 2):
            if abs(axis[i]) < 0.5:
                e = [0.0, 0.0, 0.0]
                e[i] = 1.0
                sides = [abs(c[i] - bbox["min"][i])] if towards_wall(g.scale(e, -1.0)) else []
                sides += [abs(c[i] - bbox["max"][i])] if towards_wall(e) else []
                if sides:
                    d_box.append(min(sides))
        dist_bbox = min(d_box) if d_box else float("inf")

        # a tube, bush or boss: the bounding box touches the round itself or, across a tilted axis, means nothing. The round is no
        # edge a screw could break out to, only its wall counts (#397); flat faces count as ever
        tube = around > 0 and (dist_bbox <= around + 1e-3 or max(map(abs, axis)) < 0.9999)
        if tube:
            dist_bbox = around
        if dist_faces:
            face_dist, nearest_face = min(dist_faces, key=lambda x: x[0])
            min_dist = min(face_dist, dist_bbox)
        else:
            face_dist, min_dist, nearest_face = float("inf"), dist_bbox, "bbox"
        edge_dist = face_dist if tube else min_dist

        req_edge = edge_factor * d
        if min_dist == float("inf"):
            continue  # an open round with no wall in reach of the check (nothing on its closed side)
        if any(":cbore:" in fn for fn in h["faces"]):
            pass  # a counterbore is the head recess of its bore: the bore's own edge distance and the wall count
        elif edge_dist == float("inf"):
            pass  # a tube without a flat face beside the hole
        elif edge_dist < req_edge - 1e-4:
            rules["hole_edge_distance"]["status"] = "fail"
            rules["hole_edge_distance"]["findings"].append({
                "status": "fail",
                "location": {"point": h["representative_point"], "face": h["faces"][0]},
                "message": (f"{'Slot end' if closed else 'Hole'} edge distance {edge_dist:.2f} mm < {req_edge:.2f} mm "
                            f"({_factor(edge_factor)} × d for Ø {d:.1f} mm) to face {nearest_face}"),
                "value": round(edge_dist, 4),
                "threshold": round(req_edge, 4),
            })
        else:
            rules["hole_edge_distance"]["findings"].append({
                "status": "ok",
                "location": {"point": h["representative_point"], "face": h["faces"][0]},
                "message": (f"{'Slot end' if closed else 'Hole'} edge distance {edge_dist:.2f} mm >= {req_edge:.2f} mm "
                            f"({_factor(edge_factor)} × d for Ø {d:.1f} mm)"),
                "value": round(edge_dist, 4),
                "threshold": round(req_edge, 4),
            })

        w_edge = max(0.0, min_dist - r)
        w_face = nearest_face

        # Wall thickness check for hollow cylinders (Dom: R_outer - r_inner) and nearest external cylinder walls
        for ec in ext_cyls:
            if not g.parallel(axis, ec["axis"], tol=1e-3):
                continue
            d_axes = g.dist_to_line(c, ec["origin"], ec["axis"])
            ec_edges = [e for e in edges if any(g.edge_touches(e.get("name", ""), fn) for fn in ec["faces"])]
            if ec_edges:
                ec_pts = [e["start"] for e in ec_edges] + [e["end"] for e in ec_edges]
                t_ec_min = min(g.dot(pt, axis) for pt in ec_pts)
                t_ec_max = max(g.dot(pt, axis) for pt in ec_pts)
            else:
                c_proj = g.dot(ec["center"], axis)
                L = ec.get("length", 0.0)
                t_ec_min = c_proj - L / 2.0
                t_ec_max = c_proj + L / 2.0
            overlap = min(t_ec_max, t_h_max) - max(t_ec_min, t_h_min)
            if overlap < 1e-3:
                continue

            if d_axes >= 0.05 and not towards_wall(g.unit(g.sub(g.sub(ec["center"], c), g.scale(axis, g.dot(g.sub(ec["center"], c), axis))))):
                continue
            if d_axes >= 0.05 and not g.arcs_face(ec["arcs"], c, ec["origin"], ec["axis"]):
                continue
            if d_axes < 0.05 and ec["radius"] <= r + 1e-4:
                continue  # a pin standing in the hole
            if d_axes < 0.05:
                # Coaxial hollow cylinder / Dom: wall = R_outer - r_inner
                w_cyl = max(0.0, ec["radius"] - r)
            elif d_axes + r <= ec["radius"] + 1e-4:
                w_cyl = max(0.0, ec["radius"] - d_axes - r)
            else:
                w_cyl = max(0.0, d_axes - ec["radius"] - r)

            if w_cyl < w_edge:
                w_edge = w_cyl
                w_face = ec["faces"][0]

        if w_edge < min_wall - 1e-4:
            rules["min_wall_thickness"]["status"] = "fail"
            rules["min_wall_thickness"]["findings"].append({
                "status": "fail",
                "location": {"point": h["representative_point"], "face": h["faces"][0]},
                "message": (f"Wall thickness to edge is {w_edge:.2f} mm < {min_wall:.2f} mm "
                            f"for {'slot end' if closed else 'hole'} Ø {d:.1f} mm"),
                "value": round(w_edge, 4),
                "threshold": round(min_wall, 4),
            })
        else:
            rules["min_wall_thickness"]["findings"].append({
                "status": "ok",
                "location": {"point": h["representative_point"], "face": h["faces"][0]},
                "message": f"Wall thickness to edge is {w_edge:.2f} mm >= {min_wall:.2f} mm",
                "value": round(w_edge, 4),
                "threshold": round(min_wall, 4),
            })

    if unasked and not guessed:
        for rule in ("min_wall_thickness", "hole_edge_distance"):
            if rules[rule]["status"] == "ok":
                rules[rule]["status"] = "warn"
            rules[rule]["findings"].insert(0, {
                "status": "warn", "location": {"body": body["name"]},
                "message": f"Edges beside bosses and lugs were not checked for material, all of them count: {unasked[0]}",
                "value": None, "threshold": None})

    # Wall thickness between adjacent holes
    thin_holes = {f["location"].get("face"): f["value"] for f in rules["min_wall_thickness"]["findings"] if f["status"] == "fail"}
    for i in range(len(holes)):
        for j in range(i + 1, len(holes)):
            h1, h2 = holes[i], holes[j]
            if g.parallel(h1["axis"], h2["axis"], tol=1e-3):
                # Coaxial holes (e.g. counterbore and bore of the same stepped hole) are not adjacent holes
                if g.dist_to_line(h1["center"], h2["center"], h1["axis"]) < 0.05:
                    continue
                # Holes that do not overlap along their axis (e.g. blind holes from opposite sides)
                # are separated by material along the axis, not by a wall between them
                if "t_range" in h1 and "t_range" in h2:
                    sign = 1.0 if g.dot(h1["axis"], h2["axis"]) > 0 else -1.0
                    r2 = sorted(sign * t for t in h2["t_range"])
                    if min(h1["t_range"][1], r2[1]) - max(h1["t_range"][0], r2[0]) < 1e-3:
                        continue
                delta = g.sub(h1["center"], h2["center"])
                proj_dist = g.norm(g.sub(delta, g.scale(h1["axis"], g.dot(delta, h1["axis"]))))
                w_between = proj_dist - (h1["radius"] + h2["radius"])
                if w_between < min_wall - 1e-4:
                    for h in (h1, h2):
                        thin_holes[h["faces"][0]] = min(w_between, thin_holes.get(h["faces"][0], w_between))
                    rules["min_wall_thickness"]["status"] = "fail"
                    rules["min_wall_thickness"]["findings"].append({
                        "status": "fail",
                        "location": {"point": h1["representative_point"], "face": h1["faces"][0]},
                        "message": (f"Wall thickness between holes is {w_between:.2f} mm < {min_wall:.2f} mm "
                                    f"({h1['faces'][0]} to {h2['faces'][0]})"),
                        "value": round(w_between, 4),
                        "threshold": round(min_wall, 4),
                    })

    # Walls the distances above do not see: to slanted and curved faces, slot ends and crossing holes (#407). Where a wall is
    # reported already, only a thinner one counts.
    rounds = holes + open_rounds
    try:
        walls = g.thin_radial_walls(session, body["name"], rounds,
                                    [min(min_wall, thin_holes.get(h["faces"][0], min_wall + 0.02) - 0.02) for h in rounds])
    except Exception as e:
        walls = []
        if rules["min_wall_thickness"]["status"] == "ok":
            rules["min_wall_thickness"]["status"] = "warn"
        rules["min_wall_thickness"]["findings"].append({
            "status": "warn",
            "location": {"body": body["name"]},
            "message": f"Walls from holes to slanted or curved faces were not measured: {str(e).strip().split(chr(10))[0][:200]}",
            "value": None,
            "threshold": round(min_wall, 4),
        })
    for h, thin in zip(rounds, walls):
        if thin:
            rules["min_wall_thickness"]["status"] = "fail"
            rules["min_wall_thickness"]["findings"].append({
                "status": "fail",
                "location": {"point": thin[1], "face": h["faces"][0]},
                "message": (f"Wall beside {'slot end' if h.get('closed_side') else 'hole'} Ø {h['diameter']:.1f} mm is "
                            f"{thin[0]:.2f} mm < {min_wall:.2f} mm at this point"),
                "value": round(thin[0], 4),
                "threshold": round(min_wall, 4),
            })

    # Minimum body dimensions
    b_dims = [bbox["max"][k] - bbox["min"][k] for k in range(3)]
    min_dim = min(b_dims)
    if min_dim < min_wall - 1e-4:
        rules["min_wall_thickness"]["status"] = "fail"
        rules["min_wall_thickness"]["findings"].append({
            "status": "fail",
            "location": {"point": body.get("center_of_mass", bbox["min"]), "body": body["name"]},
            "message": f"Body minimum dimension {min_dim:.2f} mm < {min_wall:.2f} mm",
            "value": round(min_dim, 4),
            "threshold": round(min_wall, 4),
        })

    # Walls without a hole (shell, rib): SolidCraft measures between opposite planar faces and changes nothing (#397)
    try:
        report = session.cmd("inspect.machinability", {"body": body["name"], "min_wall_mm": min_wall})
        unmeasured = None if report.get("thin_walls_checked", True) else "the body has too many faces"
    except Exception as e:  # an older SolidCraft or a mesh body
        report, unmeasured = {}, str(e).strip().split("\n")[0][:200]
    if unmeasured:
        if rules["min_wall_thickness"]["status"] == "ok":
            rules["min_wall_thickness"]["status"] = "warn"
        rules["min_wall_thickness"]["findings"].append({
            "status": "warn",
            "location": {"body": body["name"]},
            "message": f"Walls without a hole were not measured: {unmeasured}",
            "value": None,
            "threshold": round(min_wall, 4),
        })
    for issue in report.get("issues", []):
        w = issue.get("measured_mm")
        if issue.get("kind") != "thin_wall" or w is None or w >= min_wall - 1e-4 or abs(w - min_dim) < 1e-3:
            continue  # the last one is the body's smallest dimension, reported above
        rules["min_wall_thickness"]["status"] = "fail"
        rules["min_wall_thickness"]["findings"].append({
            "status": "fail",
            "location": {"point": issue.get("location"), "body": body["name"]},
            "message": f"Wall between two flat faces is {w:.2f} mm < {min_wall:.2f} mm",
            "value": round(w, 4),
            "threshold": round(min_wall, 4),
        })

    # 2. Thread engagement depth
    thread_factor = cfg["thread_depth_factor"]
    for h in holes:
        # Counterbores are bolt head recesses, never threaded
        if any(":cbore:" in fn for fn in h["faces"]):
            continue
        th = h["thread"]
        feat_defn = h["feature"].get("definition", {})
        # Clearance holes (e.g. ISO 273 clearance) carry fasteners through, never internal threads
        if "clearance" in feat_defn:
            continue
        thread_spec = th.get("designation") if th else feat_defn.get("thread")

        nom_d = None
        by_size = not (th or feat_defn.get("thread"))  # smooth: only its diameter says that it may become a thread
        if thread_spec:
            if thread_spec.upper().startswith("M"):
                try:
                    nom_d = float(thread_spec[1:].split("X")[0].split("x")[0])
                except ValueError:
                    pass
        if not nom_d and (h["is_blind"] or h["thread"] or feat_defn.get("thread")):
            matched = match_iso_tap_drill(h["diameter"])
            if matched:
                nom_d, pitch, tap_drill = matched
                thread_spec = f"M{nom_d:.0f} tap drill (Kernloch Ø {tap_drill:.1f} mm)"

        if nom_d:
            req_depth = thread_factor * nom_d
            unsure, ts = None, []
            if th:
                act_depth = abs(th["end"] - th["start"])
                # SolidCraft lists a thread per piece of the hole: together they reach from the first to the last
                for x in threads:
                    if x.get("internal") and x.get("body") == th.get("body") and g.dist_to_line(x["axis_point"], h["center"], h["axis"]) < 0.05:
                        t0, ta = g.dot(x["axis_point"], h["axis"]), g.dot(g.unit(x.get("axis") or h["axis"]), h["axis"])
                        ts += [t0 + ta * x["start"], t0 + ta * x["end"]]
            else:
                depth_val = _eval_length(session, feat_defn.get("depth"), default=h["length"])
                act_depth = min(depth_val, h["length"]) if depth_val else h["length"]
            try:
                run = _longest_run(session, body["name"], h, edges, (min(ts), max(ts)) if ts else None)
            except Exception as e:  # noqa: BLE001
                run = None
                unsure = f"the hole is in several pieces and what lies between them could not be read: {e}"
            if run is not None:  # a screw holds in one lug at a time
                act_depth = run if th else min(act_depth, run)
            unknown = cfg.get("thread_depth_unknown") or unsure
            if unknown:
                # no number to compare with: say so, a pass or fail would come from another material
                if rules["thread_depth"]["status"] != "fail":
                    rules["thread_depth"]["status"] = "warn"
                rules["thread_depth"]["findings"].append({
                    "status": "warn",
                    "location": {"point": h["representative_point"], "face": h["faces"][0]},
                    "message": (f"Thread engagement depth {act_depth:.1f} mm for {thread_spec} not checked: "
                                f"{unknown}"),
                    "value": round(act_depth, 4),
                    "threshold": None,
                })
            elif act_depth < req_depth - 1e-4:
                # a smooth hole with the size of a tap drill can be a magnet or dowel pocket: a guess warns (#407)
                if not by_size or rules["thread_depth"]["status"] != "fail":
                    rules["thread_depth"]["status"] = "warn" if by_size else "fail"
                rules["thread_depth"]["findings"].append({
                    "status": "warn" if by_size else "fail",
                    "location": {"point": h["representative_point"], "face": h["faces"][0]},
                    "message": (f"Thread engagement depth {act_depth:.1f} mm < {req_depth:.1f} mm "
                                f"({_factor(thread_factor)} × d for {thread_spec}{cfg.get('thread_depth_basis', '')})"
                                f"{', if this smooth hole is to be tapped' if by_size else ''}"),
                    "value": round(act_depth, 4),
                    "threshold": round(req_depth, 4),
                })
            else:
                rules["thread_depth"]["findings"].append({
                    "status": "ok",
                    "location": {"point": h["representative_point"], "face": h["faces"][0]},
                    "message": (f"Thread engagement depth {act_depth:.1f} mm >= {req_depth:.1f} mm "
                                f"({_factor(thread_factor)} × d for {thread_spec}{cfg.get('thread_depth_basis', '')})"),
                    "value": round(act_depth, 4),
                    "threshold": round(req_depth, 4),
                })
        elif h["is_blind"] and not cfg.get("thread_depth_unknown"):
            req_depth = thread_factor * h["diameter"]
            depth_val = _eval_length(session, feat_defn.get("depth"), default=h["length"])
            act_depth = min(depth_val, h["length"]) if depth_val else h["length"]
            if act_depth < req_depth - 1e-4:
                if rules["thread_depth"]["status"] != "fail":
                    rules["thread_depth"]["status"] = "warn"
                rules["thread_depth"]["findings"].append({
                    "status": "warn",
                    "location": {"point": h["representative_point"], "face": h["faces"][0]},
                    "message": (f"Blind hole depth {act_depth:.1f} mm < {req_depth:.1f} mm "
                                f"({_factor(thread_factor)} × d if intended for threaded fasteners)"),
                    "value": round(act_depth, 4),
                    "threshold": round(req_depth, 4),
                })

    # 3. Printability (FDM overhangs and small holes)
    max_oh = cfg.get("max_overhang_angle")
    if max_oh is not None:
        d = g.unit(cfg.get("build_direction") or [0, 0, 1])
        dir_label = _format_build_direction(d)
        lo, hi = bbox["min"], bbox["max"]
        corners = [[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
        h_min = min(g.dot(c, d) for c in corners)
        sin_limit = math.sin(math.radians(min(90.0, max_oh + OVERHANG_TOL)))
        for f in faces:
            n = f.get("plane_normal")
            if not n:
                continue
            nd = g.dot(n, d)
            if nd >= -0.01:
                continue
            # Build plate check
            if nd <= -0.99 and abs(g.dot(f["centroid"], d) - h_min) < 0.05:
                continue

            # Downward face above print bed
            if nd < -sin_limit:
                rules["printability"]["status"] = "fail"
                rules["printability"]["findings"].append({
                    "status": "fail",
                    "location": {"point": f["centroid"], "face": f["name"]},
                    "message": (f"Unsupported overhang on face {f['name']} (normal {n}, centroid {f['centroid']}) "
                                f"exceeds {max_oh:.0f}° limit in build direction {dir_label}"),
                })

        # Curved faces (cone, lying cylinder, bottom rounding): measured by SolidCraft; holes have their own rules (#397)
        hole_faces = {n for h in holes for n in h["faces"]}

        def of_hole(name: str) -> bool:
            fid = name.split(":")[0][1:]
            return name in hole_faces or (fid.isdigit() and timeline_map.get(int(fid), {}).get("type") == "HoleFeature")

        curved = [f for f in faces if not f.get("plane_normal") and not of_hole(f["name"])]
        if curved:
            names = {f["name"] for f in curved}
            try:
                report = session.cmd("inspect.overhang.report", {"body": body["name"], "direction": d, "angle": max_oh,
                                                                    "angle_tolerance_deg": OVERHANG_TOL})
                left = [faces[u["face"]] for u in report.get("unchecked", []) if u.get("face") is not None and u["face"] < len(faces)]
                left = [f for f in left if f["name"] in names]
                if left:  # a corner that looks up at its sample point is no overhang
                    try:
                        look = session.cmd("inspect.classify_points", {"body": body["name"], "points": [f["point"] for f in left]})["results"]
                    except Exception:
                        look = [{}] * len(left)
                    left = [f for f, r in zip(left, look) if not r.get("normal") or g.dot(r["normal"], d) < 0.1]
                unmeasured = f"SolidCraft could not measure {', '.join(f['name'] for f in left)}" if left else None
            except Exception as e:  # an older SolidCraft or a mesh body
                report, unmeasured = {}, str(e).strip().split("\n")[0][:200]
            found = []
            for o in report.get("faces", []):
                name = faces[o["face"]]["name"] if o["face"] < len(faces) else None
                if name in names:
                    found.append({
                        "status": "warn",
                        "location": {"point": o["steepest_point_mm"], "face": name},
                        "message": (f"Curved face {name} overhangs up to {o['steepest_angle_deg']:.0f}° from the build direction "
                                    f"{dir_label} (limit {max_oh:.0f}°, {o['area_mm2']:.0f} mm² beyond it): support or another orientation"),
                        "value": round(o["steepest_angle_deg"], 4),
                        "threshold": round(max_oh, 4),
                    })
            if unmeasured:
                found.append({
                    "status": "warn",
                    "location": {"body": body["name"]},
                    "message": f"Curved faces were not all checked for overhang: {unmeasured}",
                    "value": None,
                    "threshold": round(max_oh, 4),
                })
            if found and rules["printability"]["status"] != "fail":
                rules["printability"]["status"] = "warn"
            rules["printability"]["findings"].extend(found)

    min_hole_d = cfg.get("min_hole_diameter", 0)
    for h in holes:
        if h["diameter"] < min_hole_d - 1e-4:
            if rules["printability"]["status"] != "fail":
                rules["printability"]["status"] = "warn"
            rules["printability"]["findings"].append({
                "status": "warn",
                "location": {"point": h["representative_point"], "face": h["faces"][0]},
                "message": (f"Hole diameter {h['diameter']:.1f} mm < {min_hole_d:.1f} mm "
                            f"(FDM minimum hole diameter for 0.4 mm nozzle)"),
                "value": round(h["diameter"], 4),
                "threshold": round(min_hole_d, 4),
            })

    kt_vals = get_katalog_verfahrensregeln()

    # 4. FDM horizontal holes: check for unsupported horizontal-axis holes > max_horizontal_hole_diameter
    max_horiz_d = cfg.get("max_horizontal_hole_diameter")
    src_hh = kt_vals["src_horizontal_hole"]
    if max_horiz_d is not None:
        d_build = g.unit(cfg.get("build_direction") or [0, 0, 1])
        for h in holes:
            if abs(g.dot(h["axis"], d_build)) < 0.1:
                if h["diameter"] > max_horiz_d + 1e-4:
                    if rules["horizontal_hole"]["status"] != "fail":
                        rules["horizontal_hole"]["status"] = "warn"
                    rules["horizontal_hole"]["findings"].append({
                        "status": "warn",
                        "location": {"point": h["representative_point"], "face": h["faces"][0]},
                        "message": (f"Horizontal hole Ø {h['diameter']:.1f} mm > {max_horiz_d:.1f} mm: "
                                    "needs support or a teardrop/diamond profile to avoid bridging sag (Hubs FDM guide)"),
                        "value": round(h["diameter"], 4),
                        "threshold": round(max_horiz_d, 4),
                        "source": src_hh,
                    })

    # 5. FDM heat-set inserts (Ruthex RX series / CNC Kitchen)
    if cfg.get("check_heat_set_inserts"):
        RUTHEX_SPECS = kt_vals["ruthex_specs"]
        src_ruthex = kt_vals["src_ruthex"]
        for h in holes:
            if any(":cbore:" in fn for fn in h["faces"]):
                continue
            feat = h.get("feature") or {}
            feat_defn = feat.get("definition", {})
            if "clearance" in feat_defn:
                continue

            feat_name = feat.get("name", "")

            # Only check if the hole is explicitly designated as an insert
            insert_marker = None
            if feat_defn.get("insert"):
                insert_marker = feat_defn.get("insert")
            elif feat_defn.get("hole_type") == "insert":
                insert_marker = True
            elif feat_defn.get("use_insert"):
                insert_marker = True
            elif feat_defn.get("insert_norm"):
                insert_marker = feat_defn.get("insert_norm")
            elif feat.get("insert"):
                insert_marker = feat.get("insert")
            elif feat.get("use_insert"):
                insert_marker = True
            elif h.get("insert") or h.get("use_insert"):
                insert_marker = h.get("insert") or True
            elif re.search(r"(?:^|[_ -])(insert|ruthex|gewindeeinsatz|einschmelz)(?:[_ -]|$)", feat_name, re.IGNORECASE):
                insert_marker = feat_name
            elif cfg.get("insert_holes") or cfg.get("inserts"):
                ins_cfg = cfg.get("insert_holes") or cfg.get("inserts")
                if isinstance(ins_cfg, (list, tuple, set)):
                    if feat_name in ins_cfg or any(fn in ins_cfg for fn in h["faces"]):
                        insert_marker = True
                elif ins_cfg is True:
                    insert_marker = True

            if not insert_marker:
                continue

            # Determine M-size for this insert
            m_size = None
            if isinstance(insert_marker, str):
                m_match = re.search(r"(?:^|[^a-zA-Z0-9])(M\d+(?:\.\d+)?)(?:[^a-zA-Z0-9]|$)", insert_marker, re.IGNORECASE)
                if m_match and m_match.group(1).upper() in RUTHEX_SPECS:
                    m_size = m_match.group(1).upper()

            if not m_size:
                th = h["thread"]
                thread_spec = th.get("designation") if th else feat_defn.get("thread")
                if thread_spec and thread_spec.upper().startswith("M"):
                    m_part = thread_spec.upper().split("X")[0].split("-")[0].strip()
                    if m_part in RUTHEX_SPECS:
                        m_size = m_part

            if not m_size:
                m_match = re.search(r"(?:^|[^a-zA-Z0-9])(M\d+(?:\.\d+)?)(?:[^a-zA-Z0-9]|$)", feat_name, re.IGNORECASE)
                if m_match and m_match.group(1).upper() in RUTHEX_SPECS:
                    m_size = m_match.group(1).upper()

            if not m_size:
                # Try matching by mounting hole diameter in RUTHEX_SPECS
                for sz, sp in RUTHEX_SPECS.items():
                    if abs(h["diameter"] - sp["d_hole"]) < 0.2:
                        m_size = sz
                        break

            if not m_size:
                continue

            depth_val = _eval_length(session, feat_defn.get("depth"), default=h["length"])
            act_depth = min(depth_val, h["length"]) if depth_val else h["length"]
            spec = RUTHEX_SPECS[m_size]

            if h["diameter"] < spec["d_hole"] - 0.2:
                rules["heat_set_insert"]["status"] = "fail"
                rules["heat_set_insert"]["findings"].append({
                    "status": "fail",
                    "location": {"point": h["representative_point"], "face": h["faces"][0]},
                    "message": (f"Hole Ø {h['diameter']:.1f} mm is too small for {m_size} heat-set insert: "
                                f"ruthex {spec['code']} requires hole Ø {spec['d_hole']:.1f} mm"),
                    "value": round(h["diameter"], 4),
                    "threshold": round(spec["d_hole"], 4),
                    "source": src_ruthex,
                })
            elif h["is_blind"] and act_depth < spec["min_depth"] - 1e-4:
                rules["heat_set_insert"]["status"] = "fail"
                rules["heat_set_insert"]["findings"].append({
                    "status": "fail",
                    "location": {"point": h["representative_point"], "face": h["faces"][0]},
                    "message": (f"Blind hole depth {act_depth:.1f} mm < {spec['min_depth']:.1f} mm for {m_size} "
                                f"heat-set insert (ruthex {spec['code']} requires L={spec['L']:.1f} mm + 1 mm clearance)"),
                    "value": round(act_depth, 4),
                    "threshold": round(spec["min_depth"], 4),
                    "source": src_ruthex,
                })

    # 6. CNC pocket corner radius: check vertical internal/concave pocket corners
    min_corner_r = cfg.get("min_pocket_corner_radius")
    src_pcr = kt_vals["src_pocket_corner_radius"]
    if min_corner_r is not None:
        tool_dir = g.unit(cfg.get("build_direction") or [0, 0, 1])
        f_map = {f["name"]: f for f in faces}

        for f in faces:
            if f.get("cylinder") and g.blend_parts(f.get("name", "")) is not None:
                axis = f["cylinder"]["axis"]
                if abs(g.dot(axis, tool_dir)) > 0.9:
                    touch_names = g.blend_parts(f["name"]) or []
                    is_concave = False
                    if len(touch_names) >= 2 and touch_names[0] in f_map and touch_names[1] in f_map:
                        f1, f2 = f_map[touch_names[0]], f_map[touch_names[1]]
                        n1, n2 = f1.get("plane_normal"), f2.get("plane_normal")
                        c1 = f1.get("centroid") or f1.get("point")
                        c2 = f2.get("centroid") or f2.get("point")
                        if n1 and n2 and c1 and c2:
                            if abs(g.dot(n1, tool_dir)) < 0.1 and abs(g.dot(n2, tool_dir)) < 0.1:
                                p0 = f["cylinder"]["origin"]
                                d1 = g.dot(g.sub(p0, c1), n1)
                                d2 = g.dot(g.sub(p0, c2), n2)
                                if d1 > 0.05 and d2 > 0.05:
                                    is_concave = True
                    if not is_concave:
                        continue

                    r_blend = f["cylinder"]["radius"]
                    if r_blend < min_corner_r - 1e-4:
                        rules["pocket_corner_radius"]["status"] = "fail"
                        rules["pocket_corner_radius"]["findings"].append({
                            "status": "fail",
                            "location": {"point": f.get("point") or f.get("centroid"), "face": f["name"]},
                            "message": (f"Internal pocket corner radius {r_blend:.2f} mm < {min_corner_r:.2f} mm: "
                                        "smaller than common CNC milling cutter radius (Hubs CNC guide)"),
                            "value": round(r_blend, 4),
                            "threshold": round(min_corner_r, 4),
                            "source": src_pcr,
                        })

        # Rounds that are no fillet between two flat walls (drawn in the sketch, slot ends): SolidCraft says which are inside (#397)
        known = {n for h in holes for n in h["faces"]} | {x["location"].get("face") for x in rules["pocket_corner_radius"]["findings"]}
        small = {f["name"] for f in faces if f.get("cylinder") and f["name"] not in known
                 and f["cylinder"]["radius"] < min_corner_r - 1e-4 and abs(g.dot(f["cylinder"]["axis"], tool_dir)) > 0.9}
        if small:
            try:
                report, unmeasured = session.cmd("inspect.machinability", {"body": body["name"], "setups": [tool_dir],
                                                                           "min_internal_radius_mm": min_corner_r}), None
            except Exception as e:
                report, unmeasured = {}, str(e).strip().split("\n")[0][:200]
            inside = {i.get("face") for i in report.get("issues", []) if i.get("kind") == "small_internal_radius"}
            for idx, f in enumerate(faces):
                if idx not in inside or f["name"] not in small:
                    continue
                r_round = f["cylinder"]["radius"]
                rules["pocket_corner_radius"]["status"] = "fail"
                rules["pocket_corner_radius"]["findings"].append({
                    "status": "fail",
                    "location": {"point": f.get("point") or f.get("centroid"), "face": f["name"]},
                    "message": (f"Internal pocket corner radius {r_round:.2f} mm < {min_corner_r:.2f} mm: "
                                "smaller than common CNC milling cutter radius (Hubs CNC guide)"),
                    "value": round(r_round, 4),
                    "threshold": round(min_corner_r, 4),
                    "source": src_pcr,
                })
            if unmeasured:
                if rules["pocket_corner_radius"]["status"] == "ok":
                    rules["pocket_corner_radius"]["status"] = "warn"
                rules["pocket_corner_radius"]["findings"].append({
                    "status": "warn",
                    "location": {"body": body["name"]},
                    "message": f"Corner radii drawn in a sketch were not checked: {unmeasured}",
                    "value": None,
                    "threshold": round(min_corner_r, 4),
                    "source": src_pcr,
                })

        for e in edges:
            p1, p2 = e["start"], e["end"]
            edge_vec = g.sub(p2, p1)
            edge_len = g.norm(edge_vec)
            if edge_len > 0.5:
                e_u = g.scale(edge_vec, 1.0 / edge_len)
                if abs(g.dot(e_u, tool_dir)) > 0.9:
                    t = e.get("touches", [])
                    if not t and "|" in e.get("name", ""):
                        t = e["name"].split("|")
                    if len(t) >= 2 and t[0] in f_map and t[1] in f_map:
                        f1, f2 = f_map[t[0]], f_map[t[1]]
                        n1, n2 = f1.get("plane_normal"), f2.get("plane_normal")
                        if n1 and n2:
                            if abs(g.dot(n1, tool_dir)) < 0.1 and abs(g.dot(n2, tool_dir)) < 0.1:
                                mid = g.scale(g.add(p1, p2), 0.5)
                                c1 = f1.get("centroid") or f1.get("point")
                                c2 = f2.get("centroid") or f2.get("point")
                                v1 = g.sub(c1, mid)
                                v2 = g.sub(c2, mid)
                                if g.dot(v1, n2) > 0.1 and g.dot(v2, n1) > 0.1:
                                    rules["pocket_corner_radius"]["status"] = "fail"
                                    rules["pocket_corner_radius"]["findings"].append({
                                        "status": "fail",
                                        "location": {"point": mid, "edge": e.get("name")},
                                        "message": (f"Sharp vertical inside corner at {e.get('name', 'edge')} (radius 0 mm < {min_corner_r:.2f} mm): "
                                                    "CNC end mills cannot cut sharp 90° internal corners; add a fillet or relief (Hubs CNC guide)"),
                                        "value": 0.0,
                                        "threshold": round(min_corner_r, 4),
                                        "source": src_pcr,
                                    })

    # 7. CNC hole depth-to-diameter ratio (twist drill depth limit)
    max_depth_factor = cfg.get("max_hole_depth_factor")
    src_hdr = kt_vals["src_hole_depth_ratio"]
    if max_depth_factor is not None:
        for h in holes:
            if any(":cbore:" in fn for fn in h["faces"]):
                continue
            feat_defn = h["feature"].get("definition", {})
            depth_val = _eval_length(session, feat_defn.get("depth"), default=h["length"])
            act_depth = min(depth_val, h["length"]) if depth_val else h["length"]
            if h["diameter"] > 1e-4:
                ratio = act_depth / h["diameter"]
                if ratio > max_depth_factor + 1e-4:
                    if rules["hole_depth_ratio"]["status"] != "fail":
                        rules["hole_depth_ratio"]["status"] = "warn"
                    rules["hole_depth_ratio"]["findings"].append({
                        "status": "warn",
                        "location": {"point": h["representative_point"], "face": h["faces"][0]},
                        "message": (f"Hole depth-to-diameter ratio {ratio:.1f} > {max_depth_factor:.1f} "
                                    f"(depth {act_depth:.1f} mm for Ø {h['diameter']:.1f} mm exceeds standard twist drill ratio 10 × d, Hubs CNC guide)"),
                        "value": round(ratio, 4),
                        "threshold": round(max_depth_factor, 4),
                        "source": src_hdr,
                    })

    # 8. CNC undercuts (downward-facing surfaces above part bottom not reachable from tool direction)
    if cfg.get("check_undercuts"):
        tool_dir = g.unit(cfg.get("build_direction") or [0, 0, 1])
        src_uc = kt_vals["src_undercut"]
        lo, hi = bbox["min"], bbox["max"]
        corners = [[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
        min_h = min(g.dot(c, tool_dir) for c in corners)
        hole_faces = {fn for h in holes for fn in h["faces"]}
        for f in faces:
            if f["name"] in hole_faces or any(k in f.get("name", "") for k in (":bore:", ":cbore:", ":csink:")):
                continue
            n = f.get("plane_normal")
            if n and g.dot(n, tool_dir) < -0.1:
                pt = f.get("centroid") or f.get("point")
                if pt and g.dot(pt, tool_dir) > min_h + 0.1:
                    if rules["undercut"]["status"] != "fail":
                        rules["undercut"]["status"] = "warn"
                    rules["undercut"]["findings"].append({
                        "status": "warn",
                        "location": {"point": pt, "face": f["name"]},
                        "message": (f"Possible undercut on face {f['name']} (normal {n}, centroid {pt}): "
                                    "downward surface is not directly accessible from above in 3-axis CNC milling (Hubs CNC guide)"),
                        "source": src_uc,
                    })

    return rules


def body_material(session) -> str | None:
    """The material assigned to the part's bodies in SolidCraft (material.assign), as a key of the
    engagement table; None when unassigned (Default), mixed or not in the table."""
    # only the measure tool reports the material; document.inspect leaves it out
    bodies = session.tool("measure", {}).get("bodies", [])
    names = {b.get("material") for b in bodies} - {None, "Default"}
    if len(names) != 1:
        return None
    try:
        return hole_tables.normalize_material(names.pop())
    except ValueError:
        return None


def saved_rules(doc) -> dict:
    """Profile and material saved in the part file (save_rules), {} for none or a bare session."""
    if not hasattr(doc, "metadata"):
        return {}
    return dict(doc.metadata().get("rules") or {})


def save_rules(doc, profile: str | None = None, material: str | None = None) -> dict:
    """Save the profile and material for the design rules in the part file's metadata and save the file.

    An empty material clears it (the bodies' SolidCraft material applies again)."""
    rules = saved_rules(doc)
    if profile is not None:
        _get_cfg(profile)  # unknown profile: ValueError, nothing saved
        rules["profile"] = profile
    if material is not None:
        if material:
            try:
                rules["material"] = hole_tables.normalize_material(material)
            except ValueError:  # no thread depth for it, but still the part's material (check says so)
                rules["material"] = material.strip()
        else:
            rules.pop("material", None)
    meta = doc.metadata()
    meta["rules"] = rules
    doc.set_metadata(meta)
    doc.save()
    return rules


def check(session_or_doc, profile: str | dict | None = None,
          build_direction: str | list[float] | None = None, material: str | None = None,
          verbose: bool = False) -> dict:
    """Check a part against design rules using the open SolidCraft session.

    profile: without it the profile saved in the part file (save_rules) applies, else fdm_0.4.
    material: the part's material (steel, cast_iron, alu, alu_wrought, brass, ...): the thread depth
    then follows the engagement table in hole_tables instead of the profile's flat factor. Without it
    the material saved in the part file applies, then the material assigned to the bodies in
    SolidCraft, if the table knows it. A material without a value in the table leaves threads unchecked
    (a warning per thread and `material_note`); all other rules run.
    verbose: by default, passing ('ok') checks are only counted in each rule's `ok_count` and full
    findings and `source` are included only for rules with warnings or failures; pass `verbose=True`
    to include `ok` findings and their rule sources as well."""
    session = getattr(session_or_doc, "session", session_or_doc)
    saved = saved_rules(session_or_doc)
    if profile is None:
        profile = saved.get("profile") or "fdm_0.4"
    cfg = _get_cfg(profile, build_direction=build_direction)
    material_source = "argument" if material else None
    if not material and saved.get("material"):
        material, material_source = saved["material"], "saved"
    if not material:
        material = body_material(session)
        material_source = "body" if material else None
    material_note = None
    mat = None
    if material:
        try:
            mat = hole_tables.normalize_material(material)
        except ValueError as e:
            # only the thread depth depends on the material: the other rules still apply (#391)
            cfg["thread_depth_unknown"] = hole_tables.no_engagement_value(material)
            material_note = f"thread depth not checked: {e}"
        else:
            entry = hole_tables.MATERIAL_ENGAGEMENT_DEPTHS[mat]
            cfg["thread_depth_factor"] = entry["factor"]
            cfg["thread_depth_basis"] = f" in {mat}" + ("" if entry.get("verified") else ", unverified value")
    private_problems: list = []
    private = _apply_private_rules(cfg, profile, mat, private_problems)
    profile_name = profile if isinstance(profile, str) else cfg.get("name", "custom")

    doc_info = session.cmd("document.inspect", {"measure": True})
    bodies = doc_info.get("bodies", [])
    timeline = doc_info.get("timeline", [])
    threads = session.cmd("model.threads").get("threads", [])

    tl_map = {f["id"]: f for f in timeline if isinstance(f, dict) and "id" in f}
    for f in tl_map.values():
        ftype = f.get("type") or ""
        if (ftype in ("HoleFeature", "CylinderFeature", "ExtrudeFeature", "MirrorFeature")
                or ftype.endswith("PatternFeature")) and not f.get("definition"):
            # no fallback: without its definition a blind hole counts as a through hole and passes thread_depth (#417)
            insp = session.cmd("timeline.inspect", {"feature": f["id"]})
            if isinstance(insp, dict):
                f["definition"] = insp.get("definition", {})

    all_rules = {
        "min_wall_thickness": {"status": "ok", "ok_count": 0, "findings": []},
        "hole_edge_distance": {"status": "ok", "ok_count": 0, "findings": []},
        "thread_depth": {"status": "ok", "ok_count": 0, "findings": []},
        "printability": {"status": "ok", "ok_count": 0, "findings": []},
        "countersink_clearance": {"status": "ok", "ok_count": 0, "findings": []},
        "horizontal_hole": {"status": "ok", "ok_count": 0, "findings": []},
        "heat_set_insert": {"status": "ok", "ok_count": 0, "findings": []},
        "pocket_corner_radius": {"status": "ok", "ok_count": 0, "findings": []},
        "hole_depth_ratio": {"status": "ok", "ok_count": 0, "findings": []},
        "undercut": {"status": "ok", "ok_count": 0, "findings": []},
    }

    for body in bodies:
        b_rules = _check_body(session, body, tl_map, threads, cfg)
        for r_name, r_data in b_rules.items():
            all_rules[r_name]["findings"].extend(r_data["findings"])
            if r_data["status"] == "fail":
                all_rules[r_name]["status"] = "fail"
            elif r_data["status"] == "warn" and all_rules[r_name]["status"] != "fail":
                all_rules[r_name]["status"] = "warn"

    sources = rule_sources()
    for r_name, r_data in all_rules.items():
        raw_findings = r_data["findings"]
        r_data["ok_count"] = sum(1 for f in raw_findings if f.get("status") == "ok")
        kept = list(raw_findings) if verbose else [f for f in raw_findings if f.get("status") != "ok"]

        # `source` is attached once per rule when findings are returned: the catalog source object wins;
        # without the catalog (a pip install has no katalog/ folder) the rule's own URL stays as {"url": ...}.
        rule_src = None
        if kept:
            src = sources.get(r_name)
            if private.get(r_name, {}).get("privat"):
                rule_src = _private_source(r_name, private[r_name])
            elif src:
                rule_src = _profile_source(r_name, dict(src), cfg)
            else:
                for f in kept:
                    f_src = f.get("source")
                    if isinstance(f_src, str) and f_src.startswith(("http://", "https://")):
                        rule_src = {"url": f_src}
                        break

        for f in kept:
            f.pop("source", None)
            if private.get(r_name, {}).get("privat") and f.get("message"):
                f["message"] = _private_message(r_name, f["message"], private[r_name]["wert"])

        r_data["findings"] = kept
        if rule_src is not None:
            r_data["source"] = rule_src

    has_fail = any(r["status"] == "fail" for r in all_rules.values())
    has_warn = any(r["status"] == "warn" for r in all_rules.values())
    verdict = "fail" if has_fail else ("warn" if has_warn else "ok")

    failed_rules = [k for k, v in all_rules.items() if v["status"] == "fail"]
    warn_rules = [k for k, v in all_rules.items() if v["status"] == "warn"]

    if not bodies:
        # nothing to check is no pass
        verdict = "warn"
        summary = f"Design check ({profile_name}): WARN - the part has no solid bodies"
    elif verdict == "ok":
        summary = f"Design check ({profile_name}): OK - all rules passed"
    elif verdict == "fail":
        summary = f"Design check ({profile_name}): FAIL - failed rules: {', '.join(failed_rules)}"
    else:
        summary = f"Design check ({profile_name}): WARN - warnings in: {', '.join(warn_rules)}"

    return {
        "status": verdict,
        "verdict": verdict,
        "profile": profile_name,
        "material": material,
        "material_source": material_source,
        **({"material_note": material_note} if material_note else {}),
        **({"private_rules": [{"rule": r, "value": d["wert"], "entry": d["privat"]["id"] if d["privat"] else None, "reason": d["grund"],
                               "public_value": d["oeffentlich"], "not_used": d["uebergangen"]} for r, d in private.items()]}
           if private else {}),
        **({"private_problems": private_problems} if private_problems else {}),
        "rules": all_rules,
        "summary": summary,
    }

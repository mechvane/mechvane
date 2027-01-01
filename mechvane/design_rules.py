"""Design rule checks for parts: wall thickness, hole edge distances, thread engagement
depth, and FDM printability. Operates via the SolidCraft session."""

import json
import math
import os
import re
import warnings
from pathlib import Path

from . import geometry as g, hole_tables, private_rules, shaft_groove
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

# Series of model.threads that fasten and whose size is not metric (Unified, Whitworth): their major diameter is the nominal diameter.
# Pipe threads (the size is the pipe's), trapezoidal and other forms have no engagement rule here (#476).
INCH_SERIES = ("unc", "unf", "unef", "un_constant_pitch", "uns", "unj", "whitworth_bsw", "whitworth_bsf")


# a feature name that marks its hole as one for a heat-set insert
INSERT_NAME = re.compile(r"(?:^|[_ -])(insert|ruthex|gewindeeinsatz|einschmelz)(?:[_ -]|$)", re.IGNORECASE)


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
    min_corner_r = 1.5  # Mechvane's own: the radius of a 3 mm end mill; the source gives a share of the depth only (mechvane/mechvane#4)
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
    if not sel:
        return src
    entry = sel.get("entry") or src.get("entry")
    if entry != src.get("entry"):  # a material's value from another entry: the rule's own source does not state it
        src = {"entry": entry, "url": sel["url"]}
    if katalog is None:
        return src
    try:
        e = katalog.get_entry(entry, eintraege=katalog.load())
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


# Rule -> the key of its threshold, for the rules a material can change (`material_rules` in design_profiles.json)
# Plastics the engagement table has no value for; for edge distance and wall they are plastic like any other
PLASTICS = ("pla", "petg", "abs", "asa")
MATERIAL_THRESHOLDS = {"hole_edge_distance": "hole_edge_distance_factor", "min_wall_thickness": "min_wall_thickness"}


def _apply_material_rules(cfg: dict, profile: str | dict, material: str) -> None:
    """Edge distance and wall thickness of the material where the catalog has a value for it (#47); a gap leaves the profile's value.
    `other_value`: the edge distance of slot ends, blind holes and threads, which the standard's bolt clearance holes do not cover
    (a thread is measured by its tap drill). A value the caller set in a profile of their own stays. The Rust plugin (`common::Profile::apply_material`) does the same."""
    for rule, m in ((cfg.get("material_rules") or {}).get(material) or {}).items():
        key = MATERIAL_THRESHOLDS[rule]
        if isinstance(profile, dict) and key in profile:
            continue
        cfg[key] = m["value"]
        if "other_value" in m:
            cfg["other_edge_distance_factor"] = m["other_value"]
        if "note" in m:
            cfg["material_notes"] = {**cfg.get("material_notes", {}), rule: m["note"]}
        cfg["material_basis"] = {**cfg.get("material_basis", {}), rule: f" in {material}"}
        cfg["source_select"] = {**(cfg.get("source_select") or {}), rule: {"entry": m["entry"], "url": m["url"]}}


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
            cfg.get("material_basis", {}).pop(rule, None)
            cfg.get("material_notes", {}).pop(rule, None)
            if rule == "hole_edge_distance" and (other := cfg.pop("other_edge_distance_factor", None)) and d["grund"] != "replaces":
                cfg["other_edge_distance_factor"] = max(other, d["wert"])  # stricter for bolt holes is not yet stricter for the others
            if rule == "thread_depth":
                cfg["thread_depth_basis"] = (f" in {material}" if material else "") + ", private value"
                cfg["thread_depth_any"] = False  # the entry does not say whether it holds beyond metric threads
    return got


def _factor(x: float) -> str:
    """A factor in a message: one decimal, more only when the value has more (1.25 is not 1.2)."""
    return f"{x:.1f}" if abs(x - round(x, 1)) < 1e-9 else f"{x:g}"


def _private_message(rule: str, message: str, value: float) -> str:
    """A message about a private threshold: it must not credit the public guide with it."""
    message = message.replace("standard twist drill ratio 10 × d", f"{value:g} × d")
    message = re.sub(r"\s*\(Hubs \w+ guide\)|, Hubs \w+ guide|\s*\(Mechvane's own limit;[^)]*\)", "", message)
    return message if "private value" in message else f"{message} [private value]"


def _private_source(rule: str, decision: dict, cfg: dict) -> dict:
    """Source of a finding whose threshold comes from a private entry, with the public value it took the place of."""
    e = decision["privat"]
    out = _source_info(e, (e.get("quellen") or [{}])[0])
    out["oeffentlich"] = {"entry": ((cfg.get("source_select") or {}).get(rule) or {}).get("entry") or RULE_SOURCES.get(rule), "wert": decision["oeffentlich"]}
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
        if any(p["min_hole_text"] == base["min_hole_text"] and p["min_hole_diameter"] != base["min_hole_diameter"] for p in PROFILES.values()):
            base["min_hole_text"] = "the profile's own limit"  # the text gives the source of another value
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
                   timeline_map: dict, threads: list[dict], problems: list[str] | None = None,
                   edges: list[dict] | None = None, unsplit: list[str] | None = None) -> tuple[list[dict], list[dict], list[dict]]:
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
    # a blind hole and its copy from the other side share the axis: two holes, not one twice as deep (#496)
    groups = g.split_at_material(session, body_name, groups, faces, edges or [], unsplit)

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
            "arcs": g.cylinder_group_arcs(grp) if closed_side else None,
            "faces": [f["name"] for f in grp],
            "representative_point": grp[0]["point"],
            "points": [f["point"] for f in grp if f.get("point")],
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

    _mark_steps(holes)
    holes += _bare_countersinks(session, faces, edges or [], holes, timeline_map)
    return holes, ext_cylinders, open_rounds


def _mark_steps(holes: list[dict]) -> None:
    """Steps of a hole made of separate cuts or read from a STEP file (#476). `stepped`: a narrower hole on the same axis goes on from the
    end of this one. `head_recess`: diameters and depth are those of a bolt's clearance hole and its head recess (`head_recess` in
    data/thread_engagement.json); then it counts like the counterbore of a hole feature. A thread, a heat-set insert, a dowel or a
    bearing seat above a narrower bore is none: where the measures leave a doubt, the step stays a hole of its own."""
    for h in holes:
        feat = h["feature"]
        threaded = h["thread"] or (feat.get("definition") or {}).get("thread")
        for o in holes:
            if (o["radius"] < h["radius"] - 0.05 and g.parallel(h["axis"], o["axis"], tol=1e-3) and g.dist_to_line(o["center"], h["center"], h["axis"]) < 0.05
                    and abs(abs(g.dot(g.sub(o["center"], h["center"]), h["axis"])) - (h["length"] + o["length"]) / 2.0) < 0.05):
                h["stepped"] = True
                if not threaded and not o["thread"] and not INSERT_NAME.search(feat.get("name") or "") and any(
                        b0 - 0.05 <= o["diameter"] <= b1 + 0.05 and d0 - 0.05 <= h["diameter"] <= d1 + 0.05 and t0 - 0.05 <= h["length"] <= t1 + 0.05
                        for b0, b1, d0, d1, t0, t1 in hole_tables.HEAD_RECESS.values()):
                    h["head_recess"] = True


def _is_recess(h: dict) -> bool:
    """A counterbore is the head recess of its bore, not a hole of its own."""
    return bool(h.get("head_recess")) or any(":cbore:" in fn for fn in h["faces"])


def _bare_countersinks(session, faces: list[dict], edges: list[dict], holes: list[dict], timeline_map: dict) -> list[dict]:
    """Hole features whose countersink is as deep as the material or deeper (#476): only the cone is left, no cylinder. As holes of the
    diameter their feature names; `cone`: see geometry.radius_at, walls are measured from it (#488); `narrow`: the diameter at the cone's narrow end; `unread`: the feature's diameter could not be read,
    the narrow end's (at least as wide) stands in for it. A countersink whose bore is there goes to the bore as `csink`, one such hole per
    cone: only the wall beside it counts, for the bore (#510)."""
    out = []
    for f in faces:
        cone, feat_id = f.get("cone"), g._feature_id_from_name(f.get("name", ""))
        feat = timeline_map.get(feat_id, {})
        if not cone or ":csink:side" not in f["name"] or feat.get("type") != "HoleFeature":
            continue
        axis = g.unit(cone["axis"])
        ends = [p for e in edges if g.edge_touches(e.get("name", ""), f["name"]) for p in (e["start"], e["end"])]
        if not ends:
            continue
        ts = [g.dot(p, axis) for p in ends]
        lo, hi, tip = min(ts), max(ts), g.dot(cone["apex"], axis)
        end = lo if abs(lo - tip) < abs(hi - tip) else hi  # the narrow end
        narrow = 2.0 * abs(end - tip) * math.tan(math.radians(cone["half_angle_deg"]))
        # a wider hole there is a pocket the cone ends in, not its bore
        bore = next((h for h in holes + out if h["diameter"] <= narrow + 0.05 and g.parallel(h["axis"], axis, tol=1e-3)
                     and g.dist_to_line(h["center"], cone["apex"], axis) < 0.05 and abs(g.dot(h["center"], axis) - end) <= h["length"] / 2.0 + 0.05), None)
        if bore and bore.get("cone"):
            continue  # the cone's other piece
        if bore:
            slope = math.tan(math.radians(cone["half_angle_deg"]))
            same = next((k for k in bore.setdefault("csink", []) if abs(k["cone"][0] - tip) < 1e-3), None)
            if same:  # the cone's other piece
                same["faces"].append(f["name"])
                lo, hi = min(lo, same["cone"][2]), max(hi, same["cone"][3])
            else:
                bore["csink"].append(same := {**bore, "faces": [f["name"]], "axis": axis, "points": [], "thread": None, "csink": []})
            same.update(center=g.add(cone["apex"], g.scale(axis, (lo + hi) / 2.0 - tip)), length=hi - lo, cone=(tip, slope, lo, hi))
            continue
        read = _eval_length(session, (feat.get("definition") or {}).get("diameter"), default=None)
        d = read or narrow
        center = g.add(cone["apex"], g.scale(axis, (lo + hi) / 2.0 - tip))
        out.append({
            "closed_side": None, "faces": [f["name"]], "representative_point": f.get("point") or center, "points": [],
            "radius": d / 2.0, "diameter": d, "axis": axis, "center": center, "length": hi - lo, "feature": feat,
            "is_blind": g.has_floor([x for x in faces if not x.get("cone")], feat_id, center, axis, d / 2.0, hi - lo), "thread": None,
            "narrow": narrow, "unread": not read, "cone": (tip, math.tan(math.radians(cone["half_angle_deg"])), lo, hi),
        })
    return out


OVERHANG_TOL = 0.5  # degrees: a 45 degree chamfer, the usual cure for an overhang, lies on the limit and not beyond it


def _longest_run(session, body: str, hole: dict, edges: list[dict], span: tuple[float, float] | None = None,
                 standing: list[tuple[float, float]] | None = None) -> float | None:
    """How much of a hole one lug holds, where it crosses separate lugs (a fork): its longest piece, within `span` along
    its axis if given. Pieces with material beside the gap on two opposite sides (a channel crossing the hole, not the web of
    a fork) belong together, without the gap. `standing`: where the hole's wall still stands (`_standing_wall`), of each piece that counts.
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

    def length_of(lo: float, hi: float) -> float:
        return sum(max(0.0, min(hi, b) - max(lo, a)) for a, b in ([(lo, hi)] if standing is None else standing))
    held = [length_of(*runs[0])]
    for i, (lo, hi) in enumerate(runs[1:]):
        length = length_of(lo, hi)
        at = inside[24 * i:24 * i + 24]
        if any(at[8 * m + k] and at[8 * m + k + 4] for m in range(3) for k in range(4) if at):
            held[-1] += length
        else:
            held.append(length)
    return max(held)


def _standing_wall(session, body: str, hole: dict, span: tuple[float, float], faces: list[dict], edges: list[dict]) -> list[tuple[float, float]]:
    """The stretches of `span` along a hole's axis where its wall still stands, when the hole was cut after tapping (#509).
    A rim that goes all the way round counts where the hole's axis meets the flat or round face it lies on. Where only such rims end the
    wall, nothing is asked. Else it is asked at 24 places round the wall, at most every millimetre: more than half of them must be material.
    Raises when no edge tells where the hole ends or SolidCraft refuses to look."""
    axis, c, d = hole["axis"], hole["center"], hole["diameter"]
    base, near = g.dot(c, axis), {f["name"]: f for f in faces if f.get("plane_normal") or f.get("cylinder")}
    heights, rims, whole = [], {fn: [] for fn in hole["faces"]}, True
    for e in edges:
        name = e.get("name", "")
        mine = [fn for fn in hole["faces"] if g.edge_touches(name, fn)]
        if not mine or name in hole["faces"]:
            continue  # not its edge, or the seam of a wall that goes all the way round
        pts = [e["start"], e.get("mid") or e["start"], e["end"]]
        at = [g.dot(p, axis) for p in pts]
        off = [g.sub(g.sub(p, c), g.scale(axis, t - base)) for p, t in zip(pts, at)]
        round_it = g.norm(g.sub(pts[0], pts[2])) < 1e-6 and g.dot(off[0], off[1]) < 0
        other = next((f for fn, f in near.items() if fn not in hole["faces"] and g.edge_touches(name, fn)), None)
        meets = []  # where the axis goes through the face behind the edge
        if other and other.get("plane_normal"):
            n = other["plane_normal"]
            if abs(g.dot(n, axis)) > 0.1:  # not the side of a slot or a step
                meets = [base + g.dot(g.sub(other["point"], c), n) / g.dot(n, axis)]
        elif other and not g.parallel(axis, other["cylinder"]["axis"], tol=1e-3):
            way, to = g.unit(other["cylinder"]["axis"]), g.sub(other["cylinder"]["origin"], c)
            u, v = g.sub(axis, g.scale(way, g.dot(axis, way))), g.sub(to, g.scale(way, g.dot(to, way)))
            mid = g.dot(u, v) / g.dot(u, u)
            rest = other["cylinder"]["radius"] ** 2 - g.dot(g.sub(v, g.scale(u, mid)), g.sub(v, g.scale(u, mid)))
            if rest > 0:
                meets = [base + mid + s * math.sqrt(rest / g.dot(u, u)) for s in (-1, 1)]
        if round_it:
            t = min(meets, key=lambda x: abs(x - at[0])) if meets else (at[0] + at[1]) / 2.0
            heights.append(t)
            for fn in mine:
                rims[fn].append(t)
        else:
            whole = False
            heights += at + meets
    if not heights:
        raise ValueError("no edge tells where the hole ends")
    out = []
    if whole and all(len(r) == 2 for r in rims.values()):
        pieces = [(max(min(r), span[0]), min(max(r), span[1]), True) for r in sorted(rims.values(), key=min)]
    else:
        lo, hi = max(min(heights), span[0]), min(max(heights), span[1])
        cuts = [lo]
        for t in [*sorted(heights), hi]:
            if cuts[-1] + 0.02 < t <= hi:
                steps, last = math.ceil(t - cuts[-1] - 1e-6), cuts[-1]
                cuts += [last + (t - last) * (k + 1) / steps for k in range(steps)]
        u = g.unit(g.cross(axis, [1.0, 0.0, 0.0] if abs(axis[0]) < 0.9 else [0.0, 1.0, 0.0]))
        w, turns = g.cross(axis, u), [(k + 0.5) * math.pi / 12 for k in range(24)]
        classes = g._classes(session, body, [
            g.add(c, g.add(g.scale(axis, (a + b) / 2.0 - base), g.add(g.scale(u, 0.55 * d * math.cos(x)), g.scale(w, 0.55 * d * math.sin(x)))))
            for a, b in zip(cuts, cuts[1:]) for x in turns])
        pieces = [(a, b, classes[24 * i:24 * i + 24].count("inside") > 12) for i, (a, b) in enumerate(zip(cuts, cuts[1:]))]
    for a, b, stands in pieces:
        if stands and b > a:
            if out and a <= out[-1][1] + 0.05:
                out[-1] = (out[-1][0], max(b, out[-1][1]))
            else:
                out.append((a, b))
    return out


def _broken_out(h: dict, dist: float, height: float, names: list[str], edges: list[dict]) -> bool:
    """Whether a countersink that is all of its hole reaches a wall at this height, or all but reaches it (#488): there is nothing left between
    them to ask about. A face it merely passes above or below does not adjoin it, one behind the hole's axis (`dist` below 0) is another side's."""
    r = g.radius_at(h, height)
    return bool(h.get("cone")) and 0 < dist <= r + 0.02 and (dist > r or any(
        any(g.edge_touches(e["name"], n) for n in names) and any(g.edge_touches(e["name"], n) for n in h["faces"]) for e in edges))


BESIDE_RAY = (0, 12, -12, 35, -35, 65, -65)  # degrees off the way from a hole to an edge, where the material may end there


BESIDE_FLANK = 10.0  # degrees off the edge's own face, to its open side: a notch narrower than the steps above


def _free_edges(session, body: str, h: dict, faces: list[dict], edges: list[dict], corners: list[tuple], own_rounds: list[tuple], span: tuple[float, float], nearer_than: float,
                unasked: list[str], gaps: bool = False) -> list[tuple]:
    """Of the edges beside a hole that has its own round (a boss, a lug, a plate's round corner) those the hole could break out to (#407):
    at the edge's height the material reaches from the hole to the edge and ends there, and that end is not the round itself.
    It ends there where it is open on any way on from the edge: a radial or undercut flank leaves material straight behind it (#551).
    So a rib, a chamfer or a foot rounding on a boss is no edge. `gaps`: material just before the edge is enough, a keyway may lie between. Only edges nearer than the nearest face matter.
    When SolidCraft refuses to look, all of them count and the reason goes to `unasked`."""
    c, axis = h["center"], h["axis"]
    asked, points = {}, []
    normals = {f["name"]: f["plane_normal"] for f in faces if f.get("plane_normal")}
    for p, name, (lo, hi) in corners:
        dist, lo, hi = g.norm(p), max(lo, span[0]), min(hi, span[1])
        key = tuple(round(x, 3) for x in (*p, lo, hi))
        if dist >= nearer_than or key in asked:
            continue
        asked[key] = (p, name, (lo, hi))
        way, turn = g.unit(p), g.cross(axis, g.unit(p))
        behind = [g.add(g.scale(way, math.cos(math.radians(a))), g.scale(turn, math.sin(math.radians(a)))) for a in BESIDE_RAY]
        n = normals.get(name)
        along = g.cross(axis, n) if n else None
        aside = g.dot(p, along) if n else 0.0
        behind.append(g.add(g.scale(along, math.copysign(math.cos(math.radians(BESIDE_FLANK)), aside)), g.scale(n, math.sin(math.radians(BESIDE_FLANK))))
                      if abs(aside) > 1e-3 else way)
        for part in (0.25, 0.5, 0.75):
            height = lo + part * (hi - lo)
            at = g.add(c, g.scale(axis, height - g.dot(c, axis)))
            points += [g.add(at, g.scale(way, x)) for x in _along(g.radius_at(h, height), dist)[:4]]
            points += [g.add(at, g.add(p, g.scale(x, 1e-2))) for x in behind]
    try:
        classes = g._classes(session, body, points) if points else []
    except Exception as e:
        unasked.append(str(e).strip().split("\n")[0][:200])
        return list(asked.values())
    each = 5 + len(BESIDE_RAY)
    out = []
    for k, (p, name, (lo, hi)) in enumerate(asked.values()):
        for m, part in enumerate((0.25, 0.5, 0.75)):
            at, height = each * (3 * k + m), lo + part * (hi - lo)
            own = any(abs(g.norm(p) - ec["radius"]) < 1e-2 and t0 - 1e-3 <= height <= t1 + 1e-3 for ec, t0, t1 in own_rounds)
            if not own and (all(x == "inside" for x in classes[at + 3 * gaps:at + 4]) and "outside" in classes[at + 4:at + each] or _broken_out(h, g.norm(p), height, [name], edges)):
                out.append((p, name, (lo, hi)))
                break
    return out


def _lying_rounds(session, body: str, h: dict, faces: list[dict], edges: list[dict], ext_cyls: list[dict], span: tuple[float, float],
                  nearer_than: float, towards_wall, unasked: list[str]) -> list[tuple[float, str, float]]:
    """Outer rounds that lie across the hole (a bar an eye sits on, a full round along a plate's edge): distance, face and wall of those that are
    a wall beside it (#452). Measured where the round is widest, or where a flat cuts it off before (a flat cut from a bar, #501); it
    counts where the material reaches from the hole to there and ends there. A hole that stops before (through one wall of a tube, shallow in a
    shaft) has the wider rest of the body behind it. A fillet along an edge touches the flat side it belongs to, which is measured already."""
    c, axis = h["center"], h["axis"]
    base = g.dot(c, axis)
    asked, points = [], []

    def wall(ec: dict, off: float, t: float, sine: float, dist: float, high: float) -> float:
        """At the widest place of the round; beside a countersink the thinnest at any height the round has (#488).
        `dist` for a bore: where a flat cuts the round off before its widest place, the round's end further away from there (#510)."""
        if not h.get("cone"):
            return dist - h["radius"]
        ends = [x for n in ec["faces"] for x in _reach({"name": n, "cylinder": ec}, edges, axis) or ()]
        half = ec["radius"] / sine
        lo, hi = max([span[0], t - half] + ([min(ends)] if ends else [])), min([span[1], t + half] + ([max(ends)] if ends else []))
        if high > t:
            lo = max(lo, high)
        elif high < t:
            hi = min(hi, high)
        if lo > hi:  # a cut that leans across the bar can meet the round above or below the whole hole: its nearest end counts
            return dist - g.radius_at(h, hi if high > t else lo)
        at = (lo + k * (hi - lo) / 16 for k in range(17))
        return min(off + math.sqrt(max(0.0, ec["radius"] ** 2 - ((x - t) * sine) ** 2)) - g.radius_at(h, x) for x in at)
    flats = [(f["name"], f["plane_normal"], f["point"]) for f in faces if f.get("plane_normal") and f.get("point") and abs(g.dot(f["plane_normal"], axis)) > 0.1]
    for ec in ext_cyls:
        if g.parallel(axis, ec["axis"], tol=1e-3):
            continue
        u, along = g.cross(axis, ec["axis"]), g.dot(axis, ec["axis"])
        sine = g.norm(u)
        u, to = g.scale(u, 1.0 / sine), g.sub(ec["origin"], c)
        # height at which the two axes pass each other: there the round is widest
        t = base + (g.dot(to, axis) - along * g.dot(to, ec["axis"])) / sine ** 2
        up = g.scale(g.sub(axis, g.scale(ec["axis"], along)), 1.0 / sine)  # the hole's direction, across the round's axis
        beside = None
        for way in (1.0, -1.0):
            side, off = g.scale(u, way), way * g.dot(to, u)

            def reach(x: float) -> float:
                return off + math.sqrt(max(0.0, ec["radius"] ** 2 - ((x - t) * sine) ** 2))

            def ask(high: float, level, cut: bool, last: bool = True, thin: float = math.inf, over: bool = False) -> None:
                """`level`: the height at a distance from the hole's axis. `thin`: how near the round comes to a bore's axis at its other end.
                `over`: the flat cuts the round off beyond its widest place, seen from the hole, so that place counts (#514)."""
                dist, r = reach(t if over else high), g.radius_at(h, high)
                foot = g.add(ec["origin"], g.add(g.scale(side, dist - off), g.scale(up, (high - t) * sine)))
                broken = last and not over and _broken_out(h, dist, high, ec["faces"], edges) and g.arcs_face(ec["arcs"], foot, ec["origin"], ec["axis"])
                # the flat of a cut bar can be nearer than a side that is nearer than the bar's widest place (mechvane/mechvane#7)
                if (r + 1e-3 < (min(dist, thin) if over else dist) < nearer_than - 1e-3 or broken) and towards_wall(side):
                    asked.append((dist, ec["faces"][0], wall(ec, off, t, sine, min(dist, thin), t if over else high), broken, "over" if over else cut))
                    for more in (1e-2, -1e-2) if high >= t else (-1e-2, 1e-2):  # the body can end at that very height; first away from the widest place
                        r, far = g.radius_at(h, high + more), reach(high + more)
                        if cut and h.get("cone"):  # where a countersink ends along a cut that leans across the bar
                            near, end = 0.0, far
                            for _ in range(30):
                                r = (near + end) / 2.0
                                near, end = (r, end) if r < g.radius_at(h, level(r) + more) else (near, r)
                        points.extend(g.add(c, g.add(g.scale(side, x), g.scale(axis, level(x) + more - base))) for x in _along(r, far))
            whole = span[0] - 1e-2 <= t <= span[1] + 1e-2
            if whole:
                ask(t, lambda x: t, False)
            elif h.get("cone") and towards_wall(side):  # a countersink that ends before the widest place is thinnest at its rim (#510)
                up_there = span[0] + span[1] > 2.0 * t
                # on a round bar the rim is sharp and lies on the round itself: only one that begins in a flat has a wall there
                flat_rim = any(g.edge_touches(e.get("name", ""), f[0]) and any(g.edge_touches(e.get("name", ""), fn) for fn in h["faces"]) for f in flats for e in edges)
                high = min(span[1], t + ec["radius"] / sine) if up_there else max(span[0], t - ec["radius"] / sine)
                dist, r, more = reach(high), g.radius_at(h, high), -1e-2 if up_there else 1e-2
                foot = g.add(ec["origin"], g.add(g.scale(side, dist - off), g.scale(up, (high - t) * sine)))
                broken = _broken_out(h, dist, high, ec["faces"], edges) and g.arcs_face(ec["arcs"], foot, ec["origin"], ec["axis"])
                if flat_rim and span[0] - 1e-6 <= high <= span[1] + 1e-6 and (dist > r + 1e-3 or broken):
                    asked.append((reach(t), ec["faces"][0], dist - r, broken, "rim"))
                    points.extend(2 * [g.add(c, g.add(g.scale(side, x), g.scale(axis, high + more - base)))
                                       for x in _along(g.radius_at(h, high + more), reach(high + more))])
            cuts = []
            if any(g.blend_parts(n) is not None for n in ec["faces"]):
                continue
            for name, n, p in flats:  # cut off before it gets that wide
                def level(x: float, n=n, p=p) -> float:
                    return base + g.dot(g.sub(p, g.add(c, g.scale(side, x))), n) / g.dot(axis, n)
                # the flat meets the round at x from its axis: x^2 + (sine * (rise + slope * x))^2 = radius^2
                slope, rise = level(1.0) - level(0.0), level(off) - t
                k = 1.0 + (sine * slope) ** 2
                root = k * ec["radius"] ** 2 - (sine * rise) ** 2
                if root < 0:
                    continue
                for x in ((-sine ** 2 * rise * slope + sign * math.sqrt(root)) / k for sign in (1, -1)):
                    high = level(off + x)
                    near = abs(high - level(0.0)) + 1e-2  # `span` comes from the ends of the hole's rims: on a leaning flat anywhere on it
                    if not (x > 0 and 1e-6 < abs(high - t) < ec["radius"] / sine and span[0] - near <= high <= span[1] + near):
                        continue
                    if beside is None:
                        beside = [e["name"] for e in edges if any(g.edge_touches(e.get("name", ""), n) for n in ec["faces"])]
                    if any(g.edge_touches(e, name) for e in beside):
                        cuts.append((high, level, name))
            nearest = min((abs(high - t) for high, _, _ in cuts), default=0.0)
            middle = (span[0] + span[1]) / 2.0
            for high, level, _ in cuts:
                if not whole and (high - t) * (middle - t) < 0:
                    ask(high, level, True, over=True)
            # a bore past the widest place, through a flat square to it: the wall is thinnest at the flat. No more than 0.5 mm thinner per mm along
            # the bore, as in `geometry.thin_radial_walls`: beyond that the rim is as sharp as on any round bar (mechvane/mechvane#7)
            for high, level, name in cuts if whole and not h.get("cone") else ():
                gentle = sine ** 2 * abs(high - t) <= 0.5 * (reach(high) - off)
                if (gentle and reach(high) > h["radius"] + 1e-3 and any(abs(g.dot(n, axis)) > 0.999 for fn, n, _ in flats if fn == name)
                        and any(g.edge_touches(e.get("name", ""), name) and any(g.edge_touches(e.get("name", ""), fn) for fn in h["faces"]) for e in edges)):
                    ask(high, level, True, thin=reach(high), over=True)
            # the ends of what is left of the round on this side, at the flats the bore goes through and where it does not break out through the round.
            # Not where the bar has its widest place beside the bore: the loop above has the flats that count there
            left = [reach(high) for high, _, name in cuts if (high - t) * (middle - t) > 0 and reach(high) > h["radius"] + 1e-3
                    and any(g.edge_touches(e.get("name", ""), name) and any(g.edge_touches(e.get("name", ""), fn) for fn in h["faces"]) for e in edges)]
            for high, level, _ in cuts:  # a countersink broken out at the far flat of a bar says nothing about its widest place
                ask(high, level, True, not whole and abs(high - t) <= nearest + 1e-6, math.inf if whole else min(left, default=math.inf))
    try:
        classes = g._classes(session, body, points) if points else []
    except Exception as e:
        unasked.append(str(e).strip().split("\n")[0][:200])
        return [a[:3] for a in asked]

    def ends_there(m: int) -> bool:
        return classes[m:m + 4] == ["inside"] * 4 and classes[m + 4] == "outside"
    # where the round goes on towards its widest place, the flat does not cut it off here
    return [a[:3] for k, a in enumerate(asked) if a[3] or (ends_there(10 * k + 5) if a[4] in ("over", "rim") else ends_there(10 * k) and not ends_there(10 * k + 5) if a[4] else ends_there(10 * k) or ends_there(10 * k + 5))]


def _land(h: dict, n: list[float], at: list[float], start: list[float], end: list[float]) -> tuple[float, float, list[float], list[float]]:
    """The land a bore at an angle leaves on a flat face (normal `n`, point `at`) up to an edge of it: distance of the bore's middle and of its rim
    to the edge, the point of the rim and the one of the edge (#566). The rim is an ellipse: the bore can run askew to the edge."""
    axis = h["axis"]
    lean = g.dot(axis, n)
    mid = g.add(h["center"], g.scale(axis, g.dot(g.sub(at, h["center"]), n) / lean))
    r, along = g.radius_at(h, g.dot(mid, axis)), g.unit(g.sub(end, start))
    flat = g.sub(axis, g.scale(n, lean))  # the axis as seen on the face
    foot = g.add(start, g.scale(along, g.dot(g.sub(mid, start), along)))
    across = g.norm(g.sub(foot, mid))
    if across < 1e-6:
        return 0.0, 0.0, mid, mid
    to = g.unit(g.sub(foot, mid))
    reach = r * math.sqrt(1.0 + (g.dot(to, axis) / lean) ** 2)
    rim = g.add(mid, g.scale(g.add(to, g.scale(flat, g.dot(to, axis) / lean ** 2)), r * r / reach))
    foot = g.add(rim, g.scale(to, across - reach))
    t, length = g.dot(g.sub(foot, start), along), g.norm(g.sub(end, start))
    if not -1e-6 <= t <= length + 1e-6:  # the edge ends before: up to its end
        foot = start if t < 0 else end
        to, across = g.unit(g.sub(foot, mid)), g.norm(g.sub(foot, mid))
        reach = r / math.sqrt(1.0 - g.dot(to, axis) ** 2)
        rim = g.add(mid, g.scale(to, reach))
    return across, across - reach, rim, foot


def _before_ridge(end: list[float], axis: list[float], r: float, edge: list[float], far: list[float], entry: list[float]) -> tuple | None:
    """What is left between the end of a blind hole (middle `end`) and the ridge before it (point `edge` of it): the wall, the point of the rim and
    the way from there, square to the face `far` it does not go through; to the edge where that way would end beyond it (#566). None: no wall."""
    def rim_at(out: list[float], reach: float) -> list[float]:
        rim = g.add(end, g.scale(out, reach))
        above, steep = g.dot(g.sub(rim, edge), entry), g.dot(out, entry)
        # where the hole is open up to the face it goes through: from that face on
        return g.sub(rim, g.scale(out, (above + 1e-3) / steep)) if above > -1e-3 and steep > 1e-3 else rim
    flat = g.sub(far, g.scale(axis, g.dot(far, axis)))
    if g.norm(flat) > 1e-9:
        rim = rim_at(g.unit(flat), r)
        wall = g.dot(g.sub(edge, rim), far)
        if wall <= 1e-3:
            return None
        if g.dot(g.sub(g.add(rim, g.scale(far, wall)), edge), entry) <= 0.0:
            return wall, rim, far
    to = g.sub(edge, end)
    side = g.sub(to, g.scale(axis, g.dot(to, axis)))
    rim = rim_at(g.unit(side), min(r, g.norm(side)))
    way = g.sub(edge, rim)
    # asked just below the surface: the way can run along the face the hole goes through
    return g.norm(way), g.sub(rim, g.scale(g.unit(g.add(entry, far)), 1e-3)), g.unit(way)


def _sharp_edges(session, body: str, h: dict, faces: list[dict], edges: list[dict], span: tuple[float, float], nearer_than: float,
                 unasked: list[str]) -> list[tuple[float, str, float]]:
    """Edges beside the hole where a top and a floor meet that lean too much to be sides of it (`LEAN_MAX`): the material ends in a wedge there
    (#514). Distance, face and wall; asked about half way between the two faces. Also on the open side of an open round: a leaning floor can
    open a bore half way down that is closed all round at its top. A steeper face is no side either where the hole goes through it: a wedge of
    up to 84 degrees counts there when the hole reaches the height of its edge (mechvane/mechvane#7), and an edge of any angle when the hole goes through both of its faces (#563). At an edge of
    90 degrees and more one face is enough where the hole leans about as much against both (`CORNER_LEAN`): a bore at an angle that leaves the
    floor beside the edge, a blind hole or a step that ends below a ridge of any angle or just before it (#566). Where such a bore runs towards the edge, both faces lie at its
    end: the land between its rim and the edge counts, measured on the face it leaves through."""
    c, axis = h["center"], h["axis"]
    base = g.dot(c, axis)
    flats = {f["name"]: (g.dot(f["plane_normal"], axis), f["plane_normal"], f["point"]) for f in faces if f.get("plane_normal") and f.get("point")}

    def entered(name: str) -> bool:
        return any(g.edge_touches(e.get("name", ""), name) and any(g.edge_touches(e.get("name", ""), fn) for fn in h["faces"]) for e in edges)
    cut = {k for k, x in flats.items() if abs(x[0]) > WEDGE_MIN and entered(k)}
    steep = {k for k, x in flats.items() if abs(x[0]) < LEAN_MAX and (k in cut or LAND_LEAN <= abs(x[0]))}
    flats = {k: x for k, x in flats.items() if abs(x[0]) >= LEAN_MAX or k in steep}
    if all(abs(x[0]) > 1.0 - 1e-6 for x in flats.values()):
        return []  # nothing leans
    asked, points = [], []
    for e in edges:
        # "~2" at the end: one of the pieces of an edge that a notch cuts in two
        two = [n for n in (x if x in flats else g.edge_base(x) for x in e.get("name", "").split("|")) if n in flats]
        if len(two) != 2:
            continue
        gone, corner = [n for n in two if n in cut], g.dot(flats[two[0]][1], flats[two[1]][1])
        land = flats[two[0]][0] * flats[two[1]][0] > 0
        if land and (len(gone) != 1 or corner > CHAMFER_MAX or abs(flats[gone[0]][0]) > (LAND_FACE if corner <= 0.45 else LAND_CHAMFER)):
            continue  # an edge blunter than that of a chamfer, or no bore at an angle
        a, b = (g.sub(p, c) for p in (e["start"], e["end"]))
        ta, tb = g.dot(a, axis), g.dot(b, axis)
        a, way = g.sub(a, g.scale(axis, ta)), g.sub(g.sub(b, a), g.scale(axis, tb - ta))
        part = min(1.0, max(0.0, -g.dot(a, way) / g.dot(way, way))) if g.dot(way, way) > 1e-12 else 0.0
        to, height = g.add(a, g.scale(way, part)), base + ta + part * (tb - ta)
        dist, r = g.norm(to), g.radius_at(h, height)
        # a blind hole that ends about below a ridge, behind it or a little before it: what is left there is the way
        # from its end square to the face it does not go through, or to the edge
        up = height > (span[0] + span[1]) / 2.0
        short = max(0.0, height - span[1], span[0] - height)
        ends = len(gone) == 1 and not land and (flats[gone[0]][0] < 0) == up and abs(height - span[up]) <= (RIDGE_NEAR if short else max(r, RIDGE_NEAR))
        left = None
        if ends and short and dist > 1e-3:
            left = _before_ridge(g.add(c, g.scale(axis, span[up] - base)), axis, r, g.add(g.add(c, to), g.scale(axis, height - base)),
                                 flats[two[two[0] == gone[0]]][1], flats[gone[0]][1])
            if left is None:
                continue
            dist = r + left[0]
        through = any(n in steep for n in two)
        if through and not land and not ends and len(gone) < 2 and (not gone or (min(abs(flats[n][0]) for n in two) < CORNER_LEAN if corner > -WEDGE_MIN
                                                                    else any(n in steep and n not in cut for n in two))):
            continue  # a corner the hole passes, a chamfer or a drafted side beside it
        if dist < 1e-3 or dist >= nearer_than - 1e-3 and not land:
            continue
        side = g.unit(to)

        def level(x: float, name: str, side=side) -> float:
            lean, n, p = flats[name]
            return base + g.dot(g.sub(p, g.add(c, g.scale(side, x))), n) / lean
        if land:
            across, wall, rim, foot = _land(h, flats[gone[0]][1], flats[gone[0]][2], e["start"], e["end"])
            if wall > 1e-3 and min(across, wall + r) < nearer_than - 1e-3:  # the rim reaches further than the radius: beside a nearer side the land can be thinner
                asked.append((across, gone[0], wall, False))
                into, way = math.copysign(3e-3, -flats[gone[0]][0]), g.unit(g.sub(foot, rim))
                points += [g.add(rim, g.add(g.scale(way, x), g.scale(axis, into))) for x in _along(0.0, wall)]
            continue
        if through:  # the hole can leave a face before it is beside the edge: at its upper end a face that looks up, at its lower one a face that looks down
            end = 1.0 if height > span[1] else -1.0
            near = float("inf") if any(flats[n][0] * end > 0 for n in gone) else max(r, RIDGE_NEAR) + 1e-2 if ends else 1e-2
        else:
            near = max([abs(level(r, n) - height) for n in two] + [RIDGE_NEAR] * ends) + 1e-2
        if not span[0] - near <= height <= span[1] + near:
            continue
        broken = _broken_out(h, dist, height, two, edges)
        if dist <= r + 1e-3 and not broken:
            continue
        asked.append((dist, two[0], dist - r, broken))
        if left:
            points += [g.add(left[1], g.scale(left[2], x)) for x in _along(0.0, left[0])]
            continue
        points += [g.add(c, g.add(g.scale(side, x), g.scale(axis, (level(x, two[0]) + level(x, two[1])) / 2.0 - base))) for x in _along(r, dist)]
    try:
        classes = g._classes(session, body, points) if points else []
    except Exception as e:
        unasked.append(str(e).strip().split("\n")[0][:200])
        return [a[:3] for a in asked]
    return [a[:3] for k, a in enumerate(asked) if a[3] or classes[5 * k:5 * k + 5] == ["inside"] * 4 + ["outside"]]


def _sunk_at_rounds(session, body: str, holes: list[dict], open_rounds: list[dict], edges: list[dict], min_wall: float) -> list[tuple[float, dict, dict, dict]]:
    """Thin walls between a countersink and the end of a slot beside it (mechvane/mechvane#7): (wall, countersink, slot end, hole). Measured where the
    countersink is widest beside the round, most often at the top face: the rays of `geometry.thin_radial_walls` start below that. It counts
    where the material reaches from one to the other, or where the countersink breaks out into the round. When SolidCraft refuses to look, all count."""
    asked, points = [], []
    for h in holes:
        for k in (h, *h.get("csink", ())):
            for o in open_rounds if k.get("cone") else ():
                if not g.parallel(k["axis"], o["axis"], tol=1e-3):
                    continue
                axis, sign = k["axis"], 1.0 if g.dot(k["axis"], o["axis"]) > 0 else -1.0
                to = g.sub(o["center"], k["center"])
                to = g.sub(to, g.scale(axis, g.dot(to, axis)))
                dist = g.norm(to) - o["radius"]
                if dist <= 0 or dist >= g.widest_radius(k) + min_wall or not g.arcs_face(o["arcs"], k["center"], o["center"], o["axis"]):
                    continue  # the hole lies in the round, too far away or beside the slot, whose straight side is measured
                r2 = sorted(sign * t for t in o["t_range"])
                lo, hi = max(k["t_range"][0], r2[0]), min(k["t_range"][1], r2[1])
                if hi - lo < 1e-3:
                    continue
                t = lo if g.radius_at(k, lo) > g.radius_at(k, hi) else hi
                wall = dist - g.radius_at(k, t)
                broken = _broken_out(k, dist, t, o["faces"], edges)
                if wall >= min_wall - 1e-4 or wall <= 0 and not broken:
                    continue
                asked.append((max(0.0, wall), k, o, h, broken))
                inner = t + math.copysign(min(1e-2, (hi - lo) / 2.0), lo + hi - 2.0 * t)  # just below the face
                at = g.add(k["center"], g.scale(axis, inner - g.dot(k["center"], axis)))
                points += [g.add(at, g.scale(g.unit(to), x)) for x in _along(g.radius_at(k, inner), dist)]
    try:
        classes = g._classes(session, body, points) if points else []
    except Exception:  # the walls around the holes ask the same way and say why
        classes = (["inside"] * 4 + ["outside"]) * len(asked)
    out = {}
    for i, (wall, k, o, h, broken) in enumerate(asked):
        key = h["faces"][0], o["faces"][0]
        if (broken or classes[5 * i:5 * i + 5] == ["inside"] * 4 + ["outside"]) and (key not in out or wall < out[key][0] - 1e-4):
            out[key] = (wall, k, o, h)
    return list(out.values())


def _own_side(session, body: str, h: dict, sf: dict, edges: list[dict], span: tuple[float, float], unasked: list[str]) -> bool:
    """Whether a flat face is the straight side of the cut-out an open round belongs to (a circle segment, a half round), not a wall behind
    the round (#476): the round begins and ends in the face's plane, the face adjoins it there, the round lies in front of the face, and behind
    the round, at the heights they share, is material. Where the round breaks out through the face, it lies behind the face; a face it meets
    with one end only (a step in the plate's outline) is a wall. When SolidCraft refuses to look, the face counts and the reason goes to `unasked`."""
    c, axis, n = h["center"], h["axis"], sf["plane_normal"]
    # an end of the round runs along its axis
    ends = [(e.get("name", ""), e["start"], e["end"]) for e in edges
            if g.norm(g.sub(e["end"], e["start"])) > 1e-3 and g.norm(g.cross(g.sub(e["end"], e["start"]), axis)) < 1e-3]
    ends = [e for e in ends if any(g.edge_touches(e[0], fn) for fn in h["faces"])]
    if (not any(g.edge_touches(e[0], sf["name"]) for e in ends)
            or any(abs(g.dot(g.sub(p, sf["point"]), n)) > 1e-3 for e in ends for p in e[1:])):
        return False
    ways = [g.sub(v, g.scale(axis, g.dot(v, axis))) for v in (g.sub(p, c) for p in h["points"])]
    way = max(ways, key=lambda v: g.dot(v, n), default=None)
    if way is None or g.dot(way, n) - g.dot(g.sub(sf["point"], c), n) < 1e-3:
        return False
    foot = g.add(c, g.scale(g.unit(way), h["radius"] + 1e-2))
    try:
        there = g._classes(session, body, [g.add(foot, g.scale(axis, span[0] + part * (span[1] - span[0]) - g.dot(c, axis)))
                                           for part in (0.25, 0.5, 0.75)])
    except Exception as e:
        unasked.append(str(e).strip().split("\n")[0][:200])
        return False
    return there == ["inside"] * 3


def _reach(f: dict, edges: list[dict], w: list[float]) -> tuple[float, float] | None:
    """Range of a face's edges along the direction w. A circle all round has one point as its start and end and its middle opposite."""
    n = f.get("plane_normal") or (f.get("cylinder") or f.get("cone") or {}).get("axis")
    out = []
    for e in edges:
        if g.edge_touches(e.get("name", ""), f["name"]):
            mid = e.get("mid") or e["start"]
            ts = [g.dot(p, w) for p in (e["start"], mid, e["end"])]
            if n and g.norm(g.sub(e["start"], e["end"])) < 1e-6:
                half = g.norm(g.sub(mid, e["start"])) / 2.0 * math.sqrt(max(0.0, 1.0 - g.dot(g.unit(n), w) ** 2))
                ts += [(ts[0] + ts[1]) / 2.0 - half, (ts[0] + ts[1]) / 2.0 + half]
            out += ts
    return (min(out), max(out)) if out else None


def _box_side_beside(i: int, way: float, lim: float, axis: list[float], span: tuple[float, float], faces: list[dict], edges: list[dict],
                     ext_cyls: list[dict], stretch) -> bool:
    """Whether the body reaches this side of its bounding box beside the hole, not only above or below it: a shoulder or a flange
    further down a shaft is no edge of the hole in its end (#477). True when nothing known touches the side (a free-form face)."""
    known, up = [], [1.0 if k == i else 0.0 for k in range(3)]
    for ec in ext_cyls:
        e = [0.0, 0.0, 0.0]
        e[i] = way
        if abs(ec["axis"][i]) < 1e-3 and abs(ec["origin"][i] + way * ec["radius"] - lim) < 1e-3 \
                and g.arcs_face(ec["arcs"], g.add(ec["origin"], e), ec["origin"], ec["axis"]):
            if not g.parallel(axis, ec["axis"], tol=1e-3):
                return True
            known.append(stretch(ec))
    for f in faces:
        across = _reach(f, edges, up)
        if across and abs(across[way > 0] - lim) < 1e-3:
            known.append(_reach(f, edges, axis))
    return not known or any(min(hi, span[1]) - max(lo, span[0]) >= 1e-3 for lo, hi in known)


LEAN_MAX = math.sin(math.radians(45.5))  # sides leaning up to 45 degrees against a hole; flatter ones are tops and floors
DRAFT_MAX = math.sin(math.radians(15.0))  # a drafted wall leans up to 15 degrees, a chamfer more
LAND_LEAN, LAND_FACE = 0.02, math.cos(math.radians(3.0))  # a bore that leans by 3 degrees and more can leave a face nearer to its edge than it passes the side there (#566)
RIDGE_NEAR = 3.0  # mm: a blind hole that ends this much before a ridge is still measured to it (#566)
CHAMFER_MAX = 0.72  # cosine between the normals: the land up to a chamfer of 45 degrees counts too, for a bore that leans by 15 degrees and more (#566)
LAND_CHAMFER = math.cos(math.radians(15.0))
CORNER_LEAN = math.sin(math.radians(40.0))  # both faces of an edge a hole passes at an angle: a side it leans against less is measured as a side (#566)
WEDGE_MIN = math.sin(math.radians(5.99))  # a face the hole goes through is its top or floor from 6 degrees on: a wedge of up to 84 degrees (mechvane/mechvane#7)


def _cone_radius(f: dict, axis: list[float]):
    """Radius of a conical face at the height t (point times axis) along `axis`, a direction of its own axis."""
    k, tip = math.tan(math.radians(f["cone"]["half_angle_deg"])), g.dot(f["cone"]["apex"], axis)
    return lambda t: abs(t - tip) * k


def _leaning_sides(session, body: str, faces: list[dict], edges: list[dict], h: dict, own_rounds: list[tuple],
                   nearer_than: float, towards_wall, unasked: list[str]) -> list[tuple[float, str, float]]:
    """Sides that lean against the hole (a drafted wall, a conical rim around it): distance, face and wall, across the hole's axis (#477).
    A side beside more than half of the hole (a quarter, up to 15 degrees) counts where it comes closest, a lower one and a chamfer
    along the edge of a side at its outer end. It counts where the material reaches from the hole to it and ends there, or where the
    hole breaks out through it; one within 5.7 degrees always, like a side along the hole.
    The wall is as thick as there; beside a hole that is all countersink (#488) its thinnest at any height counts, both sides lean."""
    c, axis = h["center"], h["axis"]
    rims = [e for e in edges if any(g.edge_touches(e.get("name", ""), n) for n in h["faces"])]
    # the middles too: a rim all round has one point as its start and end
    heights = [g.dot(e.get(k) or e["start"], axis) for e in rims for k in ("start", "mid", "end")]
    if not heights:
        return []
    span = (min(heights), max(heights))

    def on_axis(t: float) -> list[float]:
        return g.add(c, g.scale(axis, t - g.dot(c, axis)))

    def heights_of(f: dict) -> list[float]:
        return [g.dot(e.get(k) or e["start"], axis) for e in edges if g.edge_touches(e.get("name", ""), f["name"]) for k in ("start", "mid", "end")]

    def is_chamfer(f: dict, lean: float, height: float, end: float) -> bool:
        """The edge between a side and the face above or below it, broken: at most 2 mm high or half of the two. The hole or its
        countersink breaking out through the side is no such face (#488)."""
        if lean <= DRAFT_MAX:
            return False
        for o in faces:
            n, turned = o.get("plane_normal"), o.get("cylinder") or o.get("cone")
            if o is f or o["name"] in h["faces"] or ":csink:" in o["name"] or not (g.parallel(axis, turned["axis"], tol=1e-3) if turned else n and abs(g.dot(n, axis)) < LEAN_MAX):
                continue
            if any(g.edge_touches(e.get("name", ""), f["name"]) and g.edge_touches(e.get("name", ""), o["name"])
                   and abs(g.dot(e["start"], axis) - end) < 1e-3 and abs(g.dot(e["end"], axis) - end) < 1e-3 for e in edges):
                ts = heights_of(o)
                if height <= max(2.0, max(ts) - min(ts)) + 1e-3:
                    return True
        return False

    asked, points = [], []
    own_cones = [_cone_radius(f, axis) for f in faces if f.get("cone") and not (h.get("cone") and ":csink:side" in f["name"])
                 and g.parallel(axis, f["cone"]["axis"], tol=1e-3) and g.dist_to_line(c, f["cone"]["apex"], axis) < 0.05]
    for f in faces:
        n, cone = f.get("plane_normal"), f.get("cone")
        lines = [ends for e in edges if g.edge_touches(e.get("name", ""), f["name"])
                 for ends in ([(e["start"], e["mid"]), (e["mid"], e["end"])] if e.get("mid") else [(e["start"], e["end"])])]
        beside = [e for e in rims if g.edge_touches(e.get("name", ""), f["name"])]
        if not lines or f.get("cylinder") or any(g.norm(g.sub(e["start"], e["end"])) < 1e-6 for e in beside):
            continue  # a whole rim on the face: the hole enters there
        if n:
            lean = g.dot(n, axis)
            if not 1e-3 < abs(lean) < LEAN_MAX:
                continue
            flat = math.sqrt(1.0 - lean * lean)
            across = g.scale(g.sub(n, g.scale(axis, lean)), 1.0 / flat)
            along = g.cross(axis, across)

            def side(t: float) -> list[float]:  # from the axis to the nearest point of the face at this height
                out = g.scale(across, g.dot(n, g.sub(f["point"], on_axis(t))) / flat)
                cut = []
                for a, b in lines:
                    ta, tb = g.dot(a, axis), g.dot(b, axis)
                    if abs(tb - ta) > 1e-6 and min(ta, tb) - 1e-6 <= t <= max(ta, tb) + 1e-6:
                        cut.append(g.dot(g.sub(g.add(a, g.scale(g.sub(b, a), (t - ta) / (tb - ta))), c), along))
                return g.add(out, g.scale(along, max(min(cut), min(0.0, max(cut))))) if cut else out

            def before(t: float) -> bool:  # the hole is on the material's side of the face
                return g.dot(n, g.sub(f["point"], on_axis(t))) >= -1e-4
        elif cone and cone["half_angle_deg"] < 45.5 and g.parallel(axis, cone["axis"], tol=1e-3):
            off = g.sub(c, cone["apex"])
            off = g.sub(off, g.scale(axis, g.dot(off, axis)))
            if g.norm(off) < 0.05:
                continue  # around the hole itself: a wall, no edge
            radius = _cone_radius(f, axis)

            def side(t: float) -> list[float]:
                return g.scale(g.unit(off), radius(t) - g.norm(off))

            def before(t: float) -> bool:
                return radius(t) >= g.norm(off) - 1e-4
        else:
            continue
        lean = abs(lean) if n else math.sin(math.radians(cone["half_angle_deg"]))
        ts = [g.dot(p, axis) for line in lines for p in line]
        lo, hi = max(min(ts), span[0]), min(max(ts), span[1])
        if hi - lo < 1e-3 or not (before(lo) and before(hi)):  # above or below, or the hole enters through it
            continue
        near, far = sorted((lo, hi), key=lambda t: g.norm(side(t)))
        end = max(ts) if far == hi else min(ts)
        if is_chamfer(f, lean, max(ts) - min(ts), end):
            at = end
        else:
            at = near if hi - lo > (0.25 if lean <= DRAFT_MAX else 0.5) * (span[1] - span[0]) + 1e-3 else far
        dist = g.norm(side(at))
        if dist >= nearer_than - 1e-3 or not dist or not towards_wall(g.unit(side(at))):
            continue
        r = g.radius_at(h, at)
        wall = min(g.norm(side(t)) - g.radius_at(h, t) for t in (lo + k * (hi - lo) / 8 for k in range(9))) if h.get("cone") else dist - r
        if dist <= r + (0.05 if h.get("cone") else 0.02):
            if beside or h.get("cone") and dist > r:
                asked.append((dist, f["name"], wall, True))
            continue
        inner = at + math.copysign(min(0.02, (hi - lo) / 2.0), lo + hi - 2.0 * at)  # just inside the face, not on its rim
        to = side(inner)
        if any(abs(g.norm(to) - ec["radius"]) < 0.02 and t0 - 1e-3 <= inner <= t1 + 1e-3 for ec, t0, t1 in own_rounds) \
                or any(abs(g.norm(to) - radius(inner)) < 0.02 for radius in own_cones):
            continue  # it begins on the hole's own round: a rib, no edge
        if n and lean < 0.1 and not (own_rounds and abs(g.dot(to, along)) > 1e-3):
            asked.append((dist, f["name"], wall, True))
            continue
        asked.append((dist, f["name"], wall, False))
        points += [g.add(on_axis(inner), g.scale(g.unit(to), x)) for x in _along(g.radius_at(h, inner), g.norm(to))]
    try:
        classes = g._classes(session, body, points) if points else []
    except Exception as e:
        unasked.append(str(e).strip().split("\n")[0][:200])
        return [a[:3] for a in asked]
    out = []
    for *found, certain in asked:
        here, classes = ([], classes) if certain else (classes[:5], classes[5:])
        if certain or here == ["inside"] * 4 + ["outside"]:
            out.append(tuple(found))
    return out


def _slot_sides(open_rounds: list[dict], faces: list[dict], edges: list[dict], factor: float) -> list[dict]:
    """Slots that lie lengthwise beside an edge, closer than a hole of their width may: the edge distance is judged at their ends
    only (#130), so the result names them (#477)."""
    def length_to(h: dict, o: dict) -> float | None:  # from one end to the other: only at the same height, two flanges can have a slot each
        axis, way, to = h["axis"], g.scale(h["closed_side"], -1.0), g.sub(o["center"], h["center"])
        length, height = g.dot(to, way), g.dot(to, axis)
        if (abs(h["radius"] - o["radius"]) > 1e-3 or not g.parallel(axis, o["axis"], tol=1e-3) or g.dot(way, o["closed_side"]) < 0.999
                or length <= 0 or g.norm(g.sub(g.sub(to, g.scale(way, length)), g.scale(axis, height))) > 0.05
                or abs(height) > (h["length"] + o["length"]) / 2.0 - 1e-3):
            return None
        return length

    out = []
    for i, h in enumerate(open_rounds):
        # the nearest one is the slot's other end, one further on belongs to the next slot in the same line
        ends = [(length, j) for j, o in enumerate(open_rounds) for length in [length_to(h, o)] if length is not None]
        if ends and min(ends)[1] > i:
            length = min(ends)[0]
            c, axis, way = h["center"], h["axis"], g.scale(h["closed_side"], -1.0)
            near = None
            for f in faces:
                n = f.get("plane_normal")
                if not n or f.get("cylinder") or abs(g.dot(n, axis)) >= 0.1 or abs(g.dot(n, way)) >= 0.1:
                    continue
                pts = [g.sub(p, c) for e in edges if g.edge_touches(e.get("name", ""), f["name"]) for p in (e["start"], e["end"])]
                dist = g.dot(n, g.sub(f["point"], c))
                us, ts = [g.dot(p, way) for p in pts], [g.dot(p, axis) for p in pts]
                if (pts and dist > h["radius"] and max(us) > 0 and min(us) < length and max(ts) > -h["length"] / 2.0 + 1e-3
                        and min(ts) < h["length"] / 2.0 - 1e-3 and (near is None or dist < near[0] - 1e-3)):
                    near = (dist, f["name"])
            need = factor * h["diameter"]
            if near and near[0] < need - 1e-4:
                out.append({"rule": "hole_edge_distance", "location": {"point": h["representative_point"], "face": h["faces"][0]},
                            "message": (f"Slot of width {h['diameter']:.1f} mm runs {near[0]:.2f} mm (middle line) beside face {near[1]}: "
                                        f"the edge distance is checked at slot ends only, not along a slot (a hole there would need {need:.2f} mm)")})
    return out


def _tapering_walls(session, body: str, faces: list[dict], edges: list[dict], min_wall: float, measured: set[str]) -> list[dict]:
    """The thinnest wall no rule measures: between two flat faces at a small angle, two cones on one axis or a cone and a cylinder,
    two spheres (#477). Only an estimate up to three times the wall wanted, for a note that the wall was not checked."""
    close, found = 3.0 * min_wall, []

    def corners(f: dict) -> list[list[float]]:
        return [p for e in edges if g.edge_touches(e.get("name", ""), f["name"]) for p in (e["start"], e.get("mid") or e["start"], e["end"])]

    flat = [f for f in faces if f.get("plane_normal") and f.get("centroid") and not f.get("cylinder")]
    pts = {}
    for i, a in enumerate(flat):
        for b in flat[i + 1:]:
            cos = g.dot(a["plane_normal"], b["plane_normal"])
            if cos > -0.966 or g.norm(g.cross(a["plane_normal"], b["plane_normal"])) < 1e-3:
                continue  # more than 15 degrees apart, or parallel: that one is measured
            if any(g.edge_touches(e.get("name", ""), a["name"]) and g.edge_touches(e.get("name", ""), b["name"]) for e in edges):
                continue  # a wedge: it runs out in a common edge
            for one, two in ((a, b), (b, a)):
                n, edge_pts = two["plane_normal"], [pts.setdefault(f["name"], corners(f)) for f in (one, two)]
                if not all(edge_pts):
                    continue
                u = g.unit(g.cross(n, [1.0, 0.0, 0.0] if abs(n[0]) < 0.9 else [0.0, 1.0, 0.0]))
                box = [(min(g.dot(p, w) for p in edge_pts[1]), max(g.dot(p, w) for p in edge_pts[1]), w) for w in (u, g.cross(n, u))]
                for p in edge_pts[0]:
                    depth = g.dot(n, g.sub(two["point"], p))
                    if 1e-3 < depth <= close and all(lo - 1e-3 <= g.dot(p, w) <= hi + 1e-3 for lo, hi, w in box):
                        q = g.add(p, g.scale(g.sub(one["centroid"], p), 0.05))
                        found.append((depth, a["name"], b["name"], g.add(q, g.scale(n, g.dot(n, g.sub(two["point"], q)) / 2.0))))
    turned = [f for f in faces if (f.get("cone") or f.get("cylinder")) and f["name"] not in measured]
    for i, a in enumerate(turned):
        for b in turned[i + 1:]:
            if not (a.get("cone") or b.get("cone")):
                continue
            axis = g.unit((a.get("cone") or a["cylinder"])["axis"])
            origin, other = ((f.get("cone") or {}).get("apex") or f["cylinder"]["origin"] for f in (a, b))
            if not g.parallel(axis, (b.get("cone") or b["cylinder"])["axis"], tol=1e-3) or g.dist_to_line(other, origin, axis) > 0.05:
                continue
            ts = [[g.dot(p, axis) for p in pts.setdefault(f["name"], corners(f))] for f in (a, b)]
            if not all(ts):
                continue
            lo, hi = max(map(min, ts)), min(map(max, ts))
            ra, rb = (_cone_radius(f, axis) if f.get("cone") else (lambda t, r=f["cylinder"]["radius"]: r) for f in (a, b))
            if hi - lo < 1e-3:
                continue
            la, lb = (math.atan((r(hi) - r(lo)) / (hi - lo)) for r in (ra, rb))
            gaps = [(ra(t) - rb(t)) * math.cos((la + lb) / 2.0) for t in (lo, hi)]
            thin = min(map(abs, gaps))
            if gaps[0] * gaps[1] > 0 and 1e-3 < thin <= close and abs(la - lb) <= math.radians(15) and hi - lo >= 2 * max(map(abs, gaps)):
                t = (lo + hi) / 2.0
                foot = g.add(origin, g.scale(axis, t - g.dot(origin, axis)))
                out = g.sub(a["point"], foot)
                out = g.unit(g.sub(out, g.scale(axis, g.dot(out, axis))))
                found.append((thin, a["name"], b["name"], g.add(foot, g.scale(out, (ra(t) + rb(t)) / 2.0))))
    balls = [f for f in faces if f.get("sphere")]
    for i, a in enumerate(balls):
        for b in balls[i + 1:]:
            ca, cb = a["sphere"]["center"], b["sphere"]["center"]
            thin = abs(a["sphere"]["radius"] - b["sphere"]["radius"]) - g.norm(g.sub(ca, cb))
            if 1e-3 < thin <= close:
                found.append((thin, a["name"], b["name"], g.add(g.scale(g.add(ca, cb), 0.5), g.scale(
                    g.unit(g.sub(a["point"], ca)), (a["sphere"]["radius"] + b["sphere"]["radius"]) / 2.0))))
    pairs = {}  # each pair where it is thinnest
    for x in sorted(found, key=lambda x: round(x[0], 4)):
        pairs.setdefault(x[1:3], x)
    pairs = list(pairs.values())[:256]
    try:
        there = g._classes(session, body, [x[3] for x in pairs]) if pairs else []
    except Exception:  # nobody can say whether it is a wall or a gap: name it
        there = ["inside"] * len(pairs)
    walls = [x for x, cl in zip(pairs, there) if cl == "inside"]
    if not walls:
        return []
    thin, a, b, point = walls[0]
    more = f" and {len(walls) - 1} more like it" if len(walls) > 1 else ""
    return [{"rule": "min_wall_thickness", "location": {"point": point, "body": body},
             "message": (f"Wall between the tapering or curved faces {a} and {b} (about {thin:.2f} mm where it is thinnest){more} was not checked: "
                         "only walls between parallel flat faces and around holes are measured")}]


CORNER_PROBE = 0.02  # mm beside a corner edge: far beyond the kernel's tolerance, far below any wall


def _corner_probes(f1: dict, f2: dict, mid: list[float], tool: list[float]) -> list[list[float]]:
    """Points beside a vertical edge between two flat walls, or a flat and a round one, of which one lies in the material only when the edge is an
    inside corner. Across n1 - n2 one is in front of the first wall and behind the second: outside at an outer corner, material at an
    inside one (mechvane/mechvane#1: the walls' centres do not tell, a wall may go on above the rib that meets it). On which side a round wall has its
    material is not known here, so both are asked. Empty where the walls go on in one line (within 10 degrees: a slot's end, a seam)."""
    def upright(f):
        return f.get("plane_normal") and not f.get("cylinder") and abs(g.dot(f["plane_normal"], tool)) < 0.1
    if not upright(f1):
        f1, f2 = f2, f1
    if not upright(f1):
        return []
    if upright(f2):
        others = [f2["plane_normal"]]
    elif f2.get("cylinder") and abs(g.dot(f2["cylinder"]["axis"], tool)) > 0.9:
        axis = g.unit(f2["cylinder"]["axis"])
        out = g.sub(mid, f2["cylinder"]["origin"])
        r = g.unit(g.sub(out, g.scale(axis, g.dot(out, axis))))
        others = [r, g.scale(r, -1.0)]
    else:
        return []
    n = g.unit(f1["plane_normal"])
    return [g.add(mid, g.scale(g.unit(g.sub(n, o)), CORNER_PROBE)) for o in map(g.unit, others) if g.dot(n, o) < math.cos(math.radians(10))]


def _upright_wall(f: dict, edges: list[dict], tool: list[float]) -> bool:
    """Whether a curved face runs along the tool, like the wall of an engraved letter: a cylinder by its axis, any other by its edges, of which
    each is a straight one along the tool or lies at one height, with the same points at every height."""
    if f.get("cylinder"):
        return abs(g.dot(g.unit(f["cylinder"]["axis"]), tool)) > 1 - 1e-6
    levels: list[tuple[float, list]] = []
    for e in edges:
        pts = [e[k] for k in ("start", "mid", "end") if e.get(k)]
        if len(pts) < 3:
            return False
        along = g.sub(e["end"], e["start"])
        if abs(g.norm(along) - e["length"]) < 1e-6 and g.norm(along) > 1e-6 and abs(g.dot(g.unit(along), tool)) > 1 - 1e-6:
            continue
        h = g.dot(pts[0], tool)
        if any(abs(g.dot(p, tool) - h) > 1e-4 for p in pts):
            return False
        flat = [g.sub(p, g.scale(tool, g.dot(p, tool))) for p in pts]
        if not any(abs(lv - h) < 1e-4 for lv, _ in levels):
            levels.append((h, []))
        next(ps for lv, ps in levels if abs(lv - h) < 1e-4).extend(flat)

    def same(a, b):
        return all(any(g.norm(g.sub(p, q)) < 1e-4 for q in b) for p in a)
    return len(levels) == 2 and same(levels[0][1], levels[1][1]) and same(levels[1][1], levels[0][1])


def _slit(h: dict, edges: list[dict]) -> bool:
    """Whether a hole is open along its length (a round groove with a narrow mouth): a straight edge along the axis, at least half as long as the hole,
    leads from its wall to a face that is not part of it. The seam of a hole in two halves does not."""
    own = h["faces"]
    for e in edges:
        a, b = e.get("start"), e.get("end")
        if not a or not b or not any(g.edge_touches(e["name"], n) for n in own):
            continue
        along = g.sub(b, a)
        if g.norm(along) < 0.5 * h["length"] or abs(g.norm(along) - e["length"]) > 1e-6 or not g.parallel(along, h["axis"], tol=1e-3):
            continue
        t = e.get("touches") or g.edge_base(e["name"]).split("|")
        if any(n not in own for n in t):
            return True
    return False


SLOW_SPLINES = 3  # inspect.overhang.report takes about a second for each free-form face of the body (SolidCraft 0.73)


def _curved_undercuts(session, body: str, faces: list[dict], names: set[str], slit: set[str], tool: list[float], min_h: float) -> tuple[list[dict], list[dict]]:
    """Curved faces that look down (rule `undercut`, mechvane/mechvane#2), by the same limit as the flat ones: a round groove is a finding. An outer
    round that reaches the part's bottom (a lying shaft, a rounded bottom edge) is open from below, like the bottom itself. What is left (an outer
    round with something below it, a cone, a dome, a hole with a slit along its side: `slit`) is a note for `not_checked`: whether a cutter gets
    there is not measured."""
    def note(what: str, point=None) -> dict:
        return {"rule": "undercut", "location": {"point": point, "body": body} if point else {"body": body},
                "message": f"Undercut was not checked on {what}"}
    splines = sum(f.get("surface_type") == "spline" for f in faces)
    if splines > SLOW_SPLINES:
        return [], [note(f"{len(names)} curved face(s): measuring takes too long on a body with {splines} free-form faces")]
    try:
        report = session.cmd("inspect.overhang.report", {"body": body, "direction": tool, "angle": math.degrees(math.asin(0.1)), "angle_tolerance_deg": 0.01})
        down = [(faces[o["face"]], o) for o in report.get("faces", []) if o["face"] < len(faces) and faces[o["face"]]["name"] in names]
        left = [faces[u["face"]]["name"] for u in report.get("unchecked", []) if u.get("face") is not None and u["face"] < len(faces)]
        left = [n for n in left if n in names]
        probes = []
        for f, o in down:
            if not f.get("cylinder"):
                continue
            # both sides of the wall in the middle of the part that looks down: the reported points themselves lie on its edges
            axis, origin, p = g.unit(f["cylinder"]["axis"]), f["cylinder"]["origin"], o["steepest_point_mm"]

            def off_axis(q):
                out = g.sub(q, origin)
                return g.unit(g.sub(out, g.scale(axis, g.dot(out, axis))))
            r = g.unit(g.add(off_axis(p), off_axis(o["lowest_point_mm"])))
            along = 0.5 * (g.dot(g.sub(p, origin), axis) + g.dot(g.sub(f.get("centroid") or p, origin), axis))
            foot = g.add(origin, g.scale(axis, along))
            probes += [g.add(foot, g.scale(r, f["cylinder"]["radius"] + d)) for d in (CORNER_PROBE, -CORNER_PROBE)]
        inside = _inside(session, body, probes)
    except Exception as e:  # an older SolidCraft or a mesh body
        return [], [note(f"the curved faces: {str(e).strip().splitlines()[0][:200]}")]
    found, other, k = [], [], 0
    for f, o in down:
        hollow = False
        outer = g.blend_parts(f["name"]) is not None  # a fillet or a chamfer along the bottom edge
        if f.get("cylinder"):
            hollow, outer = inside[k] and not inside[k + 1], inside[k + 1] and not inside[k]
            k += 2
        if hollow and f["name"] not in slit:
            found.append({"status": "warn", "location": {"point": o["steepest_point_mm"], "face": f["name"]},
                          "message": (f"Possible undercut on curved face {f['name']}: {o['area_mm2']:.0f} mm² of it look down "
                                      "and are not directly accessible from above in 3-axis CNC milling (Hubs CNC guide)")})
        elif not outer or g.dot(o["lowest_point_mm"], tool) > min_h + 0.1:
            other.append((f["name"], o["steepest_point_mm"]))
    notes = []
    if other:
        more = f" and {len(other) - 1} more" if len(other) > 1 else ""
        notes.append(note(f"curved face {other[0][0]}{more}: it looks down, and whether a cutter reaches it from another side is not measured", other[0][1]))
    if left:
        notes.append(note(f"{', '.join(left[:5])}{' ...' if len(left) > 5 else ''}: SolidCraft could not measure {'it' if len(left) == 1 else 'them'}"))
    return found, notes


def _inside(session, body: str, points: list[list[float]]) -> list[bool]:
    """Whether each point lies in the material (inspect.classify_points, 256 at a time); raises when answers are missing."""
    out = []
    for i in range(0, len(points), 256):
        out += [r.get("class") == "inside" for r in session.cmd("inspect.classify_points", {"body": body, "points": points[i:i + 256]})["results"]]
    if len(out) != len(points):
        raise ValueError("inspect.classify_points: answers are missing")
    return out


def _far_on_arc(e: dict, n: list[float], ax: list[float], steps: int) -> list[list[float]]:
    """Points of a circular edge of a flat face (normal n), evenly from the direction across `ax`: the two farthest from an axis parallel
    to the face are among them. Empty for any other edge: start, mid and end do not tell where it runs."""
    a, m, b = e["start"], e.get("mid"), e["end"]
    if not m:
        return []
    closed = g.norm(g.sub(a, b)) < 1e-6
    if closed:
        cen = g.scale(g.add(a, m), 0.5)
    else:
        u, w = g.sub(m, a), g.sub(b, a)
        c = g.cross(u, w)
        c2 = g.dot(c, c)
        if c2 < 1e-12:
            return []
        cen = g.add(a, g.scale(g.cross(g.sub(g.scale(w, g.dot(u, u)), g.scale(u, g.dot(w, w))), c), 0.5 / c2))
    out = g.sub(m, cen)
    r = g.norm(out)
    if r < 1e-6:
        return []
    cos_half = -1.0 if closed else max(-1.0, min(1.0, g.dot(g.sub(a, cen), out) / (r * r)))
    if abs(e.get("length", 0.0) - 2.0 * r * math.acos(cos_half)) > 1e-3 * r:
        return []  # no circle
    q = g.unit(g.cross(n, ax))
    s = g.cross(n, q)
    dirs = [g.add(g.scale(q, math.cos(2.0 * math.pi * k / steps)), g.scale(s, math.sin(2.0 * math.pi * k / steps))) for k in range(steps)]
    return [g.add(cen, g.scale(d, r)) for d in dirs if g.dot(d, out) >= r * cos_half - 1e-9]


def _round_curve(e: dict, n: list[float]) -> list[list[float]]:
    """Points around everything a curved edge of a flat face (normal n) can reach that is no circle (an ellipse, a spline): of such an edge only
    start, mid, end and length are known. Each half lies in the ellipse with its ends as foci that its length allows. Empty for a straight one."""
    a, m, b, length = e["start"], e.get("mid"), e["end"], e.get("length") or 0.0
    if not m or length <= g.norm(g.sub(m, a)) + g.norm(g.sub(b, m)) + 1e-4:
        return []
    out = []
    for p, q, rest in ((a, m, g.norm(g.sub(b, m))), (m, b, g.norm(g.sub(m, a)))):
        chord, half = g.sub(q, p), (length - rest) / 2.0
        if g.norm(chord) < 1e-6:
            continue
        way, cen = g.unit(chord), g.scale(g.add(p, q), 0.5)
        side, wide = g.cross(n, way), math.sqrt(max(0.0, half ** 2 - g.dot(chord, chord) / 4.0))
        out += [g.add(cen, g.add(g.scale(way, half * math.cos(k * math.pi / 12)), g.scale(side, wide * math.sin(k * math.pi / 12)))) for k in range(24)]
    return out


def _flat_to_cylinder_walls(session, body_name: str, faces: list[dict], edges: list[dict], ext_cyls: list[dict], min_wall: float,
                            notes: list[dict] | None = None) -> list[tuple[float, str, str, list[float]]]:
    """Thin walls between a planar face and an outer cylinder behind it (e.g. a hub keyway floor to the hub outside, #525).

    Covers planar faces at any tilt up to 60 degrees to the cylinder axis (on a flat face the distance from the axis is largest on the
    boundary), including faces that intersect the outer cylinder. Where such a face runs out through the cylinder and is at least
    `min_wall` deep in the middle, there is no one thickness: `notes` gets one entry per body for `not_checked`, unless there is material
    behind it (a rib). So it does for a face with an edge that is neither straight nor a circle and could come too close (#549).
    Pre-indexes edges by face once, rejects non-overlapping face/cylinder pairs by AABB, finds points on the face's clipped boundary
    within `min_wall` of the cylinder where the outward normal faces back toward the axis (`dot(u, n) < -0.5`) and the cylinder arc
    covers that direction, then confirms all candidate spots in batched `inspect.classify_points` calls that material fills the gap
    and ends at the cylinder. Returns at most one (thinnest) verified wall per (flat face, cylinder) pair. Raises if SolidCraft
    refuses to classify the probe points, so callers report a warning instead of a false pass."""
    edges_by_face: dict[str, list[dict]] = {f["name"]: [] for f in faces if f.get("name")}
    for e in edges:
        en = e.get("name", "")
        if not en:
            continue
        base = g.edge_base(en)
        names = set()
        for nm in (en, base) if base != en else (en,):
            names.add(nm)
            idx = nm.find("|")
            while idx != -1:
                names.add(nm[:idx])
                names.add(nm[idx + 1:])
                idx = nm.find("|", idx + 1)
            names.update(nm.split("|"))
        for nm in names:
            lst = edges_by_face.get(nm)
            if lst is not None:
                lst.append(e)

    flat_data = []
    for sf in faces:
        n = sf.get("plane_normal")
        if not n or sf.get("cylinder"):
            continue
        sname = sf["name"]
        f_edges = edges_by_face.get(sname)
        if not f_edges:
            continue
        pts = [pt for e in f_edges for pt in (e["start"], e.get("mid") or e["start"], e["end"])]
        smin = [min(p[k] for p in pts) for k in range(3)]
        smax = [max(p[k] for p in pts) for k in range(3)]
        rings = []  # curves that are no circles, with the points around them and the box these fill
        across = g.unit(g.cross(n, [1.0, 0.0, 0.0] if abs(n[0]) < 0.9 else [0.0, 1.0, 0.0]))
        for e in f_edges:
            ring = [] if _far_on_arc(e, n, across, 24) else _round_curve(e, n)
            if ring:
                for i in range(0, len(ring), 24):  # smaller ones too: a long curve's bounds can lie above and below the body
                    cen = g.scale(g.add(ring[i], ring[i + 12]), 0.5)
                    ring += [g.add(cen, g.scale(g.sub(p, cen), part)) for part in (0.75, 0.5) for p in ring[i:i + 24]]
                rings.append((e, ring, [min(p[k] for p in ring) for k in range(3)], [max(p[k] for p in ring) for k in range(3)]))
        flat_data.append((sname, n, f_edges, pts, smin, smax, rings))

    groups = []  # (sf_name, ec_name, spots) where spot = (w, p_probe, u_probe, w_probe)
    run_out = []  # (depth, sf_name, ec_name, point, places behind it at its deepest and where it runs out): faces that run out through the cylinder without a confirmed thin spot
    curved = []  # (sf_name, ec_name, point, spots): faces whose outline is not known
    probes = []
    for ec in ext_cyls:
        R, ax, orig = ec["radius"], ec["axis"], ec["origin"]
        ec_spans = []
        for fn in ec["faces"]:
            ts = [g.dot(pt, ax) for e in edges_by_face.get(fn, ()) for pt in (e["start"], e["end"])]
            if ts:
                ec_spans.append((min(ts), max(ts)))
        if not ec_spans:
            mid = g.dot(ec["center"], ax)
            half = ec.get("length", 0.0) / 2.0
            ec_spans.append((mid - half, mid + half))
        # start and end do not show how far a cylinder with a slanted or notched end reaches: along the axis the whole body counts
        along = [g.dot(pt, ax) for e in edges for pt in (e["start"], e["end"])] or [t for s in ec_spans for t in s]
        ec_t_lo, ec_t_hi = min(along), max(along)
        orig_t = g.dot(orig, ax)
        p_lo = g.add(orig, g.scale(ax, ec_t_lo - orig_t))
        p_hi = g.add(orig, g.scale(ax, ec_t_hi - orig_t))
        ec_min = [min(p_lo[k], p_hi[k]) - R - 1e-3 for k in range(3)]
        ec_max = [max(p_lo[k], p_hi[k]) + R + 1e-3 for k in range(3)]

        for sname, n, f_edges, pts, smin, smax, rings in flat_data:
            na = g.dot(n, ax)
            if na * na > 0.75:
                continue  # more than 60 degrees: nowhere does the face look back at the axis (dot(u, n) < -0.5 below)
            for e, ring, rmin, rmax in rings:
                if any(rmax[k] < ec_min[k] or rmin[k] > ec_max[k] for k in range(3)) or any(g.edge_touches(e["name"], fn) for fn in ec["faces"]):
                    continue  # out of reach, or it lies on the cylinder
                side = g.unit(g.cross(ax, n))
                # it ends on the cylinder: the face runs out there, as one with a straight edge does; that says nothing about its other places
                exits = [p for p in (e["start"], e["end"]) if abs(g.dist_to_line(p, orig, ax) - R) < 1e-2]
                near = []  # places on this curve's bounds with a thin wall behind them
                for k, p in enumerate(ring):
                    to = g.sub(ring[k + 1 if k % 24 < 23 else k - 23], p)
                    steps = min(32, math.ceil(4.0 * g.norm(to) / min_wall))
                    for q in (g.add(p, g.scale(to, m / steps)) for m in range(steps)):
                        rad = g.sub(g.sub(q, orig), g.scale(ax, g.dot(g.sub(q, orig), ax)))
                        w = R - g.norm(rad)
                        if (1e-3 < w < min_wall - 1e-4 and g.dot(g.unit(rad), n) < -0.5 and ec_t_lo <= g.dot(q, ax) <= ec_t_hi
                                and g.arcs_face(ec["arcs"], q, orig, ax) and not any(
                                    g.dot(rad, side) * g.dot(g.sub(p, orig), side) > 0 and abs(g.dot(g.sub(q, p), ax)) <= 5.0 * min_wall for p in exits)):
                            near.append((q, g.unit(rad), w))
                if near:
                    some = min(12, len(near))
                    curved.append((sname, ec["faces"][0], e["start"], [near[m * len(near) // some] for m in range(some)]))
            if (smax[0] < ec_min[0] or smin[0] > ec_max[0] or smax[1] < ec_min[1] or smin[1] > ec_max[1]
                    or smax[2] < ec_min[2] or smin[2] > ec_max[2]):
                continue
            # Vector lying in the plane with dot(v_ax, ax) == 1 so axial clamping stays on tilted faces
            n_perp = g.sub(n, g.scale(ax, na))
            np2 = g.dot(n_perp, n_perp)
            v_ax = g.sub(ax, g.scale(n_perp, na / np2)) if np2 > 1e-12 else ax
            # start, mid and end of a round edge may lie side by side across the axis (a circle from a sketch)
            ts = [g.dot(pt, ax) for pt in pts + [p for e in f_edges for p in _far_on_arc(e, n, ax, 24)]]
            ts_min, ts_max = min(ts), max(ts)
            spots, met, deep = [], [], None
            # the whole face last: a slanted end hides part of the cylinder from its spans; the probes find where the wall ends
            for k, (te_min, te_max) in enumerate(ec_spans + [(ts_min, ts_max)]):
                lo, hi = max(ts_min, te_min), min(ts_max, te_max)
                if hi - lo < 1e-3:
                    continue
                clipped = []
                for e in f_edges:
                    segs = [(e["start"], e["mid"]), (e["mid"], e["end"])] if e.get("mid") else [(e["start"], e["end"])]
                    for a, b in segs:
                        ta, tb = g.dot(a, ax), g.dot(b, ax)
                        if max(ta, tb) < lo - 1e-6 or min(ta, tb) > hi + 1e-6:
                            continue
                        if abs(tb - ta) > 1e-6:
                            ab = g.sub(b, a)
                            pa = (g.add(a, g.scale(ab, (lo - ta) / (tb - ta))) if ta < lo else
                                  g.add(a, g.scale(ab, (hi - ta) / (tb - ta))) if ta > hi else a)
                            pb = (g.add(a, g.scale(ab, (lo - ta) / (tb - ta))) if tb < lo else
                                  g.add(a, g.scale(ab, (hi - ta) / (tb - ta))) if tb > hi else b)
                        else:
                            pa, pb = a, b
                        clipped.append(pa)
                        clipped.append(pb)
                        dab = g.sub(pb, pa)
                        dab_perp = g.sub(dab, g.scale(ax, g.dot(dab, ax)))
                        denom = g.dot(dab_perp, dab_perp)
                        if denom > 1e-9:
                            va = g.sub(pa, orig)
                            va_perp = g.sub(va, g.scale(ax, g.dot(va, ax)))
                            s_foot = -g.dot(va_perp, dab_perp) / denom
                            if 1e-6 < s_foot < 1.0 - 1e-6:
                                clipped.append(g.add(pa, g.scale(dab, s_foot)))
                for e in f_edges:
                    clipped += [p for p in _far_on_arc(e, n, ax, 2 if abs(na) < 1e-3 else 24) if lo <= g.dot(p, ax) <= hi]
                eps_t = min(0.02, (hi - lo) / 4.0)
                for p in clipped:
                    tp = g.dot(g.sub(p, orig), ax)
                    rad = g.sub(p, g.add(orig, g.scale(ax, tp)))
                    rp = g.norm(rad)
                    if rp <= 1e-3:
                        continue
                    w = R - rp
                    u = g.scale(rad, 1.0 / rp)
                    if w < -1e-3 or w >= 3.0 * min_wall and k == len(ec_spans) or g.dot(u, n) >= -0.5 or not g.arcs_face(ec["arcs"], p, orig, ax):
                        continue
                    if k < len(ec_spans):
                        if w <= 1e-3:
                            met.append((w, p))
                        if deep is None or w > deep[0] + 1e-6:
                            deep = (w, p)
                    if not (1e-3 < w < min_wall - 1e-4):
                        continue
                    tp_abs = g.dot(p, ax)
                    t_probe = min(max(tp_abs, lo + eps_t), hi - eps_t)
                    if abs(t_probe - tp_abs) > 1e-9:
                        p_probe = g.add(p, g.scale(v_ax, t_probe - tp_abs))
                        if abs(na) > 1e-6:
                            tp2 = g.dot(g.sub(p_probe, orig), ax)
                            rad2 = g.sub(p_probe, g.add(orig, g.scale(ax, tp2)))
                            rp2 = g.norm(rad2)
                            if rp2 <= 1e-3:
                                continue
                            w_probe = R - rp2
                            if w_probe <= 1e-3:
                                continue
                            u_probe = g.scale(rad2, 1.0 / rp2)
                        else:
                            w_probe, u_probe = w, u
                    else:
                        p_probe, w_probe, u_probe = p, w, u
                    if not any(g.norm(g.sub(p_probe, q[1])) < 1e-2 for q in spots):
                        spots.append((w, p_probe, u_probe, w_probe))
            spots.sort(key=lambda x: round(x[0], 4))
            is_chamfer = False
            if spots and abs(na) > 0.48 and deep and deep[0] >= min_wall:
                # a chamfer (about 30 degrees and more) at the cylinder's end: thin only there, for less than `min_wall` along the axis,
                # is an edge and no wall, as at a chamfered round hole
                t0 = g.dot(spots[0][1], ax)
                if ((min_wall - spots[0][0]) * math.sqrt(1.0 - na * na) / abs(na) < min_wall
                        and any(abs(t0 - t) < 0.03 for span in ec_spans for t in span)):
                    spots, is_chamfer = [], True
            if met and not is_chamfer and 1e-3 < deep[0] < 3.0 * min_wall - 1e-4:
                run_out.append((deep[0], sname, ec["faces"][0], deep[1], [
                    g.add(p, g.scale(g.unit(g.sub(g.sub(p, orig), g.scale(ax, g.dot(g.sub(p, orig), ax)))), w + 1e-2)) for w, p in [deep] + met]))
            if spots:
                groups.append((sname, ec["faces"][0], spots))
                for _, p_probe, u_probe, w_probe in spots:
                    near_end = max(0.9 * w_probe, w_probe - 1e-2)
                    probes.extend(g.add(p_probe, g.scale(u_probe, x))
                                  for x in (0.25 * w_probe, 0.5 * w_probe, 0.75 * w_probe, near_end, w_probe + 1e-2))

    for x in run_out:
        probes += x[4]
    for x in curved:
        probes += [g.add(p, g.scale(way, d)) for p, way, w in x[3] for d in (0.5 * w, w + 1e-2)]
    cls = g._classes(session, body_name, probes) if probes else []
    out, at = [], 0
    for sname, ec_name, spots in groups:
        hit = None
        for w, p_probe, _, _ in spots:
            if hit is None and cls[at:at + 5] == ["inside"] * 4 + ["outside"]:
                hit = (w, sname, ec_name, p_probe)
            at += 5
        if hit is not None:
            out.append(hit)
    hits = {x[1:3] for x in out}
    kept = []
    for x in run_out:  # with a rib behind all of it there is no wall
        if x[1:3] not in hits and any(there != "inside" for there in cls[at:at + len(x[4])]):
            kept.append(x)
        at += len(x[4])
    run_out, unsure = kept, []
    for x in curved:  # only where the material goes on to the cylinder and ends there
        there = cls[at:at + 2 * len(x[3])]
        at += len(there)
        if ("inside", "outside") in zip(there[::2], there[1::2]) and x[:2] not in hits and x[:2] not in {y[1:3] for y in run_out} | {y[:2] for y in unsure}:
            unsure.append(x)
    curved = unsure
    if curved and notes is not None:
        sname, ec_name, point = curved[0][:3]
        more = f" and {len(curved) - 1} more like it" if len(curved) > 1 else ""
        notes.append({"rule": "min_wall_thickness", "location": {"point": point, "body": body_name},
                      "message": (f"Wall between flat face {sname} and outer cylinder {ec_name}{more} was not checked: the face has a curved edge "
                                  f"that is no circle and may come closer than {min_wall:.2f} mm to the cylinder")})
    if run_out and notes is not None:
        depth, sname, ec_name, point = min(run_out, key=lambda x: round(x[0], 4))[:4]
        more = f" and {len(run_out) - 1} more like it" if len(run_out) > 1 else ""
        notes.append({"rule": "min_wall_thickness", "location": {"point": point, "body": body_name},
                      "message": (f"Wall between flat face {sname} and outer cylinder {ec_name}{more} was not checked: the face runs out through "
                                  f"the cylinder, the wall is {depth:.2f} mm at its thickest and thins to nothing there")})
    alone = []  # two faces that meet in an inner corner see the same wall there: the thinner one counts
    for x in sorted(out, key=lambda x: round(x[0], 4)):
        if not any(x[2] == y[2] and g.norm(g.sub(x[3], y[3])) < 0.05 for y in alone):
            alone.append(x)
    return [x for x in out if x in alone]


def _along(r: float, dist: float) -> list[float]:
    """Distances from the axis: four between the hole and an edge at `dist`, the last just before it, and one just behind it."""
    return [r + part * (dist - r) for part in (0.25, 0.5, 0.75)] + [dist - 1e-2, dist + 1e-2]


def _check_body(session, body: dict, timeline_map: dict, threads: list[dict], cfg: dict, not_checked: list[dict]) -> dict:
    faces = session.cmd("model.faces", {"body": body["name"]}).get("faces", [])
    # no fallback: without edges the distances to an edge are missing and a rule would say "ok" on them (#417)
    edges = session.cmd("model.edges", {"body": body["name"]}).get("edges", [])
    g.fill_plane_normals(session, body["name"], faces, edges)
    bbox = body["bbox"]
    guessed: list[str] = []
    unsplit: list[str] = []
    holes, ext_cyls, open_rounds = _extract_holes(session, body["name"], faces, bbox, timeline_map, threads, guessed, edges, unsplit)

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

    if unsplit:  # two blind holes counted as one would be deep enough (#496)
        for rule in ("thread_depth", *(("heat_set_insert",) if cfg.get("check_heat_set_inserts") else ())):
            rules[rule]["status"] = "warn"
            rules[rule]["findings"].append({
                "status": "warn", "location": {"body": body["name"]},
                "message": f"Holes drilled towards each other may count as one deep hole: {unsplit[0]}", "value": None, "threshold": None})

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
    for h in holes:  # the cone went through: its narrow end is wider than the bore it should lead into (#476)
        if h.get("unread") or h.get("narrow", 0.0) > h["diameter"] + 0.02:
            if rules["countersink_clearance"]["status"] == "ok":
                rules["countersink_clearance"]["status"] = "warn"
            rules["countersink_clearance"]["findings"].append({
                "status": "warn",
                "location": {"point": h["representative_point"], "face": h["faces"][0]},
                "message": (f"Countersink is as deep as the material or deeper: nothing of the bore is left, the hole is Ø {h['narrow']:.2f} mm "
                            "at its narrow end; the bore's own diameter could not be read") if h["unread"] else
                           (f"Countersink is deeper than the material: nothing of the bore Ø {h['diameter']:.1f} mm is left, "
                            f"the hole is Ø {h['narrow']:.2f} mm at its narrow end"),
                "value": round(h["narrow"], 4),
                "threshold": None if h["unread"] else round(h["diameter"], 4),
            })

    min_wall = cfg["min_wall_thickness"]
    wall_basis = cfg.get("material_basis", {}).get("min_wall_thickness", "")
    edge_basis = cfg.get("material_basis", {}).get("hole_edge_distance", "")

    # 1. Hole edge distance and wall thickness to boundaries; an open round (slot end, notch) only towards the
    # side its wall is on: its open side faces the cut-out it belongs to, not material (#130)
    unasked: list[str] = []
    csinks = [k for h in holes for k in h.get("csink", ())]  # before their bores, which take over the wall beside them (#510)
    for h in csinks + holes + open_rounds:
        c, r, d, axis = h["center"], h["radius"], h["diameter"], h["axis"]
        at_csink = any(h is k for k in csinks)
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

        side_faces = [f for f in faces if f.get("plane_normal") and not f.get("cylinder") and abs(g.dot(f["plane_normal"], axis)) <= 1e-3]
        dist_faces, corners = [], []  # distance, face and wall; corners: edges beside the hole, (vector from the hole across its axis, face, stretch along it)
        ends = []  # flat faces seen beside the hole only by their round outline (the end of a shaft): asked about
        blends = []  # fillets beside the hole: (distance, face, distance of the face's nearest point, stretch along the axis, reported face)

        def across(p) -> list[float]:
            return g.sub(g.sub(p, c), g.scale(axis, g.dot(g.sub(p, c), axis)))

        flat_blends = []  # planar chamfers ending beside the hole: (vector from the hole across its axis, face, stretch along it, whether close)
        close = []  # like corners, but at most a radius beside the hole's centre: the face stands before the hole, so its edge counts unasked
        for sf in side_faces:
            n = sf["plane_normal"]
            v_to_plane = g.sub(sf["point"], c)
            signed_dist = g.dot(v_to_plane, n)
            # Face normal must point outward from the hole, not inward as in interior steps/pockets
            if signed_dist < -1e-4 or not towards_wall(n):
                continue

            f_edges = [e for e in edges if g.edge_touches(e.get("name", ""), sf["name"])]
            t_sf_min, t_sf_max = -math.inf, math.inf
            if f_edges:
                sf_pts = [e["start"] for e in f_edges] + [e["end"] for e in f_edges]
                t_sf_min = min(g.dot(pt, axis) for pt in sf_pts)
                t_sf_max = max(g.dot(pt, axis) for pt in sf_pts)
                # Face must actually overlap the hole along the hole axis
                overlap = min(t_sf_max, t_h_max) - max(t_sf_min, t_h_min)
                if overlap < 1e-3:
                    lo, hi = _reach(sf, edges, axis) or (0.0, 0.0)
                    left, right = _reach(sf, edges, g.unit(g.cross(axis, n))) or (0.0, 0.0)
                    if min(hi, t_h_max) - max(lo, t_h_min) >= 1e-3 and left < g.dot(c, g.unit(g.cross(axis, n))) < right and signed_dist > r + 1e-3:
                        ends.append((g.scale(n, signed_dist), sf["name"], (lo, hi)))
                    continue
                if closed and _own_side(session, body["name"], h, sf, edges, (max(t_sf_min, t_h_min), min(t_sf_max, t_h_max)), unasked):
                    continue
                # Beside the hole in the transverse direction (the corner of a notch, a rib's side): the face's nearest edge counts (#397, #526).
                # Where the hole broke through the face, its plane distance counts: the face then ends on the bore, or on the cone of a
                # countersink (#488) with no upright edge of its own left there.
                u_trans = g.unit(g.cross(axis, n))
                u_hole = g.dot(c, u_trans)
                u_sf_min, u_sf_max = _reach(sf, edges, u_trans)
                if u_hole < u_sf_min - 1e-4 or u_hole > u_sf_max + 1e-4:
                    aside = u_sf_min - u_hole if u_hole < u_sf_min else u_sf_max - u_hole
                    p_near = g.add(g.scale(n, signed_dist), g.scale(u_trans, aside))
                    if g.norm(p_near) > r + 1e-3 and (g.norm(p_near) > g.widest_radius(h, t_sf_min, t_sf_max) + 1e-3 or any(
                            abs(g.dot(g.sub(e["end"], e["start"]), axis)) > 1e-3 and all(g.norm(g.sub(across(q), p_near)) < 1e-2 for q in (e["start"], e["end"]))
                            for e in f_edges)):
                        beside = (p_near, sf["name"], (t_sf_min, t_sf_max))
                        if g.blend_parts(sf["name"]) is not None:
                            flat_blends.append((*beside, abs(aside) <= r + 1e-4))
                        else:
                            (close if abs(aside) <= r + 1e-4 else corners).append(beside)
                        continue

            dist = abs(signed_dist)
            dist_faces.append((dist, sf["name"], dist - g.widest_radius(h, t_sf_min, t_sf_max)))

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
                dist_faces.append((dist, ec["faces"][0], dist - g.widest_radius(h, t_ec_min, t_ec_max)))
            else:  # the round lies beside the hole
                for fn in ec["faces"]:  # each piece on its own: a step or a fork can leave gaps between them
                    ts = [g.dot(p, axis) for e in edges if g.edge_touches(e.get("name", ""), fn) for p in (e["start"], e["end"])]
                    lo, hi = (min(ts), max(ts)) if ts else (t_ec_min, t_ec_max)
                    if min(hi, t_h_max) - max(lo, t_h_min) >= 1e-3:
                        blends.append((d_axes - ec["radius"], fn, d_axes - ec["radius"], (lo, hi), ec["faces"][0]))

        # a fillet or chamfer that begins on the hole's own round and leads away from it to a rib or an arm is no edge a screw could
        # break out to, nor is the rib's side that begins there (#443)
        def joint(a: str, b: str) -> list[dict]:
            return [e for e in edges if g.edge_touches(e.get("name", ""), a) and g.edge_touches(e.get("name", ""), b)]

        seams = []  # only as high as the two meet: below, the edge of a plate can end in the same fillet
        for dist, name, reach, (t_min, t_max), label in blends:
            met = [sorted((g.dot(e["start"], axis), g.dot(e["end"], axis))) for ec, _, _ in own_rounds if abs(reach - ec["radius"]) < 1e-2
                   for fn in ec["faces"] for e in joint(name, fn)] if g.blend_parts(name) is not None else []
            seams += [(name, lo, hi) for lo, hi in met]
            if not met:
                dist_faces.append((dist, label, dist - g.widest_radius(h, t_min, t_max)))
        for p, name, span, is_close in flat_blends:
            met = [sorted((g.dot(e["start"], axis), g.dot(e["end"], axis))) for ec, _, _ in own_rounds if abs(g.norm(p) - ec["radius"]) < 1e-2
                   for fn in ec["faces"] for e in joint(name, fn)]
            seams += [(name, lo, hi) for lo, hi in met]
            if not met:
                (close if is_close else corners).append((p, name, span))

        def at_seam(p, name, lo, hi) -> bool:
            return any(s_lo - 1e-3 <= max(lo, t_h_min) and min(hi, t_h_max) <= s_hi + 1e-3
                       and any(g.norm(g.sub(across(q), p)) < 1e-2 for e in joint(name, seam) for q in (e["start"], e["end"]))
                       for seam, s_lo, s_hi in seams)

        def on_own_round(p, lo, hi) -> str:
            # as in `_free_edges` at three heights (a foot rounding shortens the round): "on" its surface at all of them, "in" it at some
            lo, hi = max(lo, t_h_min), min(hi, t_h_max)
            there = [[ec["radius"] - g.norm(p) for ec, t0, t1 in own_rounds if t0 - 1e-3 <= lo + part * (hi - lo) <= t1 + 1e-3
                      and g.arcs_face(ec["arcs"], g.add(c, p), ec["origin"], ec["axis"])] for part in (0.25, 0.5, 0.75)]
            if not all(any(x > -1e-2 for x in at) for at in there):
                return ""
            return "on" if all(any(abs(x) < 1e-2 for x in at) for at in there) else "in"
        buried = []
        for p, name, (lo, hi) in close:
            where = "on" if at_seam(p, name, lo, hi) else on_own_round(p, lo, hi)
            if where == "in":  # an arm that lies buried in a stepped or rounded hub, or a cut into it: the material tells (#551)
                buried.append((p, name, (lo, hi)))
            elif not where:
                dist_faces.append((g.norm(p), name, g.norm(p) - g.widest_radius(h, lo, hi)))
        corners = [(p, name, (lo, hi)) for p, name, (lo, hi) in corners if not at_seam(p, name, lo, hi)]
        corners = [x for x in corners if g.norm(x[0]) > r + 1e-3 and towards_wall(g.unit(x[0]))]

        def nearest() -> float:  # a side further away can have the thinner wall beside a countersink (#488)
            return float("inf") if h.get("cone") else min((x[0] for x in dist_faces), default=float("inf"))

        def measured(edges_beside: list[tuple]) -> list[tuple[float, str, float]]:
            return [(g.norm(p), name, g.norm(p) - g.widest_radius(h, lo, hi)) for p, name, (lo, hi) in edges_beside]
        near = nearest()
        if buried:
            dist_faces += measured(_free_edges(session, body["name"], h, faces, edges, buried, own_rounds, (t_h_min, t_h_max), near, unasked, gaps=True))
        if own_rounds:
            corners = _free_edges(session, body["name"], h, faces, edges, corners, own_rounds, (t_h_min, t_h_max), near, unasked)
        dist_faces += _lying_rounds(session, body["name"], h, faces, edges, ext_cyls, (t_h_min, t_h_max), nearest(), towards_wall, unasked)
        dist_faces += _sharp_edges(session, body["name"], h, faces, edges, (t_h_min, t_h_max), nearest(), unasked)
        dist_faces += measured(corners)
        if ends and not own_rounds:  # with its own round: the end of a round arm on a boss, no edge
            dist_faces += measured(_free_edges(session, body["name"], h, faces, edges, ends, [], (t_h_min, t_h_max), nearest(), unasked))
        dist_faces += _leaning_sides(session, body["name"], faces, edges, h, own_rounds, nearest(), towards_wall, unasked)

        # Distance to bounding box only along lateral axes orthogonal to cylinder axis; in a direction the hole is tilted against it says nothing (#477)
        box_unused = float("inf")
        d_box, box_edge = [], float("inf")  # box_edge: without the sides that touch the hole's own round, the round is no edge (#443)
        for i in (0, 1, 2):
            if 1e-4 <= abs(axis[i]) < 0.5:
                box_unused = min([box_unused] + [abs(c[i] - lim) for way, lim in ((-1.0, bbox["min"][i]), (1.0, bbox["max"][i]))
                                                 if towards_wall([way if k == i else 0.0 for k in range(3)])])
            elif abs(axis[i]) < 0.5:
                e = [0.0, 0.0, 0.0]
                e[i] = 1.0
                sides = []
                for way, lim in ((g.scale(e, -1.0), bbox["min"][i]), (e, bbox["max"][i])):
                    if towards_wall(way) and _box_side_beside(i, way[i], lim, axis, (t_h_min, t_h_max), faces, edges, ext_cyls, _stretch):
                        sides.append(abs(c[i] - lim))
                        # its own round on that side at every height, the widest one touches the box (a stepped or chamfered hub, #551)
                        here = [(ec["radius"], t0, t1) for ec, t0, t1 in own_rounds if g.arcs_face(ec["arcs"], g.add(c, way), ec["origin"], ec["axis"])]
                        if not (any(abs(sides[-1] - x[0]) < 1e-3 for x in here) and all(
                                any(t0 - 1e-3 <= t_h_min + part * (t_h_max - t_h_min) <= t1 + 1e-3 for _, t0, t1 in here) for part in (0.25, 0.5, 0.75))):
                            box_edge = min(box_edge, sides[-1])
                if sides:
                    d_box.append(min(sides))
        dist_bbox = min(d_box) if d_box else float("inf")
        if not d_box and own_rounds:  # the box says nothing: the hole's own round bounds it, also one cut by a keyway or a flat
            around = max(ec["radius"] for ec, _, _ in own_rounds)

        # a tube, bush or boss: the bounding box touches the round itself or, across a tilted axis, means nothing. The round is no
        # edge a screw could break out to, only its wall counts (#397); flat faces count as ever
        tube = around > 0 and (dist_bbox <= around + 1e-3 or not d_box or max(map(abs, axis)) < 0.9999)
        if tube:
            dist_bbox = around
        if dist_faces:
            face_dist, nearest_face, _ = min(dist_faces, key=lambda x: x[0])
            min_dist = min(face_dist, dist_bbox)
        else:
            face_dist, min_dist, nearest_face = float("inf"), dist_bbox, "bbox"
        edge_dist = face_dist if tube else min(face_dist, box_edge)

        # a material's factor can hold for smooth through holes only (EN 1993-1-8, bolt clearance holes)
        smooth = not (closed or h["is_blind"] or h["thread"] or (h["feature"].get("definition") or {}).get("thread"))
        edge_factor = cfg["hole_edge_distance_factor"] if smooth else cfg.get("other_edge_distance_factor", cfg["hole_edge_distance_factor"])
        edge_in = edge_basis if smooth else ""
        req_edge = edge_factor * d
        if min_dist == float("inf"):
            if closed is None and not at_csink:
                not_checked.append({"rule": "hole_edge_distance", "location": {"point": h["representative_point"], "face": h["faces"][0]},
                                    "message": (f"Edge distance of the hole Ø {d:.1f} mm was not checked: "
                                                "no side that can be measured was found beside it")})
            continue  # an open round with no wall in reach of the check (nothing on its closed side)
        if edge_dist < face_dist - 1e-3:
            nearest_face = "bbox"
        if closed is None and not at_csink and box_unused < float("inf") and edge_dist >= req_edge - 1e-4:
            # the box is no side in a direction the hole is tilted against: name a curved face that nobody measured and that may be too close
            for f in faces:
                if (f.get("plane_normal") or f.get("cylinder") or (f.get("cone") and g.parallel(axis, f["cone"]["axis"], tol=1e-3))
                        or f["name"] in h["faces"] or g.blend_parts(f["name"]) is not None):
                    continue
                lo, hi = _reach(f, edges, axis) or (t_h_min, t_h_max)
                if f.get("sphere"):
                    near = f["sphere"]["radius"] - g.dist_to_line(f["sphere"]["center"], c, axis)
                elif min(hi, t_h_max) - max(lo, t_h_min) >= 1e-3:
                    near = min([box_unused] + [g.dist_to_line(p, c, axis) for e in edges if g.edge_touches(e["name"], f["name"])
                                               and not any(g.edge_touches(e["name"], fn) for fn in h["faces"])
                                               for p in (e["start"], e.get("mid") or e["start"], e["end"])])
                else:
                    continue
                if near < req_edge - 1e-4:
                    not_checked.append({"rule": "hole_edge_distance", "location": {"point": h["representative_point"], "face": h["faces"][0]},
                                        "message": (f"Edge distance of the hole Ø {d:.1f} mm to the curved face {f['name']} was not checked: "
                                                    "only flat, cylindrical and conical sides are measured")})
                    break
        if at_csink or _is_recess(h):
            pass  # the bore's edge distance counts; a counterbore is the head recess of its bore: the bore's own edge distance and the wall count
        elif edge_dist == float("inf"):
            pass  # a tube without a flat face beside the hole
        elif h.get("unread") and edge_dist < req_edge - 1e-4:  # the bore is narrower than `d`: no number to fail on
            if rules["hole_edge_distance"]["status"] == "ok":
                rules["hole_edge_distance"]["status"] = "warn"
            rules["hole_edge_distance"]["findings"].append({
                "status": "warn",
                "location": {"point": h["representative_point"], "face": h["faces"][0]},
                "message": f"Hole edge distance {edge_dist:.2f} mm to face {nearest_face} not checked: the hole's diameter could not be read",
                "value": round(edge_dist, 4),
                "threshold": None,
            })
        elif edge_dist < req_edge - 1e-4:
            rules["hole_edge_distance"]["status"] = "fail"
            rules["hole_edge_distance"]["findings"].append({
                "status": "fail",
                "location": {"point": h["representative_point"], "face": h["faces"][0]},
                "message": (f"{'Slot end' if closed else 'Hole'} edge distance {edge_dist:.2f} mm < {req_edge:.2f} mm "
                            f"({_factor(edge_factor)} × d{edge_in} for Ø {d:.1f} mm) to face {nearest_face}"),
                "value": round(edge_dist, 4),
                "threshold": round(req_edge, 4),
            })
        else:
            rules["hole_edge_distance"]["findings"].append({
                "status": "ok",
                "location": {"point": h["representative_point"], "face": h["faces"][0]},
                "message": (f"{'Slot end' if closed else 'Hole'} edge distance {edge_dist:.2f} mm >= {req_edge:.2f} mm "
                            f"({_factor(edge_factor)} × d{edge_in} for Ø {d:.1f} mm)"),
                "value": round(edge_dist, 4),
                "threshold": round(req_edge, 4),
            })

        w_edge = max(0.0, min([min_dist - r] + [x[2] for x in dist_faces]))  # a wall can be thinner than where its distance counts (#510)
        if h.get("cone"):  # its own round is measured below; the box is never nearer than the side at the widest place
            w_edge = max(0.0, min([x[2] for x in dist_faces] + ([] if tube else [dist_bbox - g.widest_radius(h)]), default=float("inf")))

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
            widest = g.widest_radius(h, t_ec_min, t_ec_max)
            if d_axes < 0.05:
                # Coaxial hollow cylinder / Dom: wall = R_outer - r_inner
                w_cyl = max(0.0, ec["radius"] - widest)
            elif d_axes + r <= ec["radius"] + 1e-4:
                w_cyl = max(0.0, ec["radius"] - d_axes - widest)
            else:
                w_cyl = max(0.0, d_axes - ec["radius"] - widest)

            if w_cyl < w_edge:
                w_edge = w_cyl

        if at_csink:
            h["wall"] = w_edge
            continue
        sunk = min((k["wall"] for k in h.get("csink", ()) if "wall" in k), default=float("inf"))
        beside = " beside its countersink" if sunk < w_edge - 1e-4 else ""
        w_edge = min(w_edge, sunk)
        if w_edge < min_wall - 1e-4:
            rules["min_wall_thickness"]["status"] = "fail"
            rules["min_wall_thickness"]["findings"].append({
                "status": "fail",
                "location": {"point": h["representative_point"], "face": h["faces"][0]},
                "message": (f"Wall thickness to edge is {w_edge:.2f} mm < {min_wall:.2f} mm{wall_basis} "
                            f"for {'slot end' if closed else 'hole'} Ø {d:.1f} mm{beside}"),
                "value": round(w_edge, 4),
                "threshold": round(min_wall, 4),
            })
        else:
            rules["min_wall_thickness"]["findings"].append({
                "status": "ok",
                "location": {"point": h["representative_point"], "face": h["faces"][0]},
                "message": f"Wall thickness to edge is {w_edge:.2f} mm >= {min_wall:.2f} mm{wall_basis}{beside}",
                "value": round(w_edge, 4),
                "threshold": round(min_wall, 4),
            })

    not_checked += _slot_sides(open_rounds, faces, edges, cfg.get("other_edge_distance_factor", cfg["hole_edge_distance_factor"]))
    not_checked += _tapering_walls(session, body["name"], faces, edges, min_wall, {n for h in holes + open_rounds for n in h["faces"]})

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
            found = None  # the thinnest of bore and countersink against bore and countersink (#510)
            for h1, h2 in ((a, b) for a in (holes[i], *holes[i].get("csink", ())) for b in (holes[j], *holes[j].get("csink", ()))):
                if not g.parallel(h1["axis"], h2["axis"], tol=1e-3):
                    continue
                # Coaxial holes (e.g. counterbore and bore of the same stepped hole) are not adjacent holes
                if g.dist_to_line(h1["center"], h2["center"], h1["axis"]) < 0.05:
                    continue
                # Holes that do not overlap along their axis (e.g. blind holes from opposite sides)
                # are separated by material along the axis, not by a wall between them
                sign = 1.0 if g.dot(h1["axis"], h2["axis"]) > 0 else -1.0
                r2 = sorted(sign * t for t in h2["t_range"])
                shared = max(h1["t_range"][0], r2[0]), min(h1["t_range"][1], r2[1])
                if shared[1] - shared[0] < 1e-3:
                    continue
                delta = g.sub(h1["center"], h2["center"])
                proj_dist = g.norm(g.sub(delta, g.scale(h1["axis"], g.dot(delta, h1["axis"]))))
                # both where they are widest together: beside a hole that is all countersink the wall gets thinner upwards (#488)
                both = max(g.radius_at(h1, t) + g.radius_at(h2, sign * t) for t in shared)
                w_between = max(0.0, proj_dist - both)
                if found is None or w_between < found[0] - 1e-4:
                    found = (w_between, h1, h2)
            if found and found[0] < min_wall - 1e-4:
                w_between, h1, h2 = found
                for h in (holes[i], holes[j]):
                    thin_holes[h["faces"][0]] = min(w_between, thin_holes.get(h["faces"][0], w_between))
                rules["min_wall_thickness"]["status"] = "fail"
                rules["min_wall_thickness"]["findings"].append({
                    "status": "fail",
                    "location": {"point": h1["representative_point"], "face": h1["faces"][0]},
                    "message": (f"Wall thickness between holes is {w_between:.2f} mm < {min_wall:.2f} mm{wall_basis} "
                                f"({h1['faces'][0]} to {h2['faces'][0]})"),
                    "value": round(w_between, 4),
                    "threshold": round(min_wall, 4),
                })

    # Wall between a countersink and the end of a slot
    for wall, k, o, h in _sunk_at_rounds(session, body["name"], holes, open_rounds, edges, min_wall):
        for x in (h, o):
            thin_holes[x["faces"][0]] = min(wall, thin_holes.get(x["faces"][0], wall))
        rules["min_wall_thickness"]["status"] = "fail"
        rules["min_wall_thickness"]["findings"].append({
            "status": "fail",
            "location": {"point": k["representative_point"], "face": k["faces"][0]},
            "message": (f"Wall thickness between countersink and slot end is {wall:.2f} mm < {min_wall:.2f} mm{wall_basis} "
                        f"({k['faces'][0]} to {o['faces'][0]})"),
            "value": round(wall, 4),
            "threshold": round(min_wall, 4),
        })

    # Walls the distances above do not see: to slanted and curved faces, slot ends and crossing holes (#407). Where a wall is
    # reported already, only a thinner one counts.
    rounds = holes + open_rounds + csinks
    named = [h["faces"][0] for h in holes + open_rounds] + [h["faces"][0] for h in holes for _ in h.get("csink", ())]
    try:
        walls = g.thin_radial_walls(session, body["name"], rounds, [min(min_wall, thin_holes.get(n, min_wall + 0.02) - 0.02) for n in named])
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
                            f"{thin[0]:.2f} mm < {min_wall:.2f} mm{wall_basis} at this point"),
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
            "message": f"Body minimum dimension {min_dim:.2f} mm < {min_wall:.2f} mm{wall_basis}",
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
            "message": f"Wall between two flat faces is {w:.2f} mm < {min_wall:.2f} mm{wall_basis}",
            "value": round(w, 4),
            "threshold": round(min_wall, 4),
        })

    # Thin walls between interior planar faces and outer cylinders (e.g. hub keyway floor to hub OD, #525)
    try:
        fc_walls = _flat_to_cylinder_walls(session, body["name"], faces, edges, ext_cyls, min_wall, not_checked)
    except Exception as e:
        fc_walls = []
        if rules["min_wall_thickness"]["status"] == "ok":
            rules["min_wall_thickness"]["status"] = "warn"
        rules["min_wall_thickness"]["findings"].append({
            "status": "warn",
            "location": {"body": body["name"]},
            "message": f"Walls between flat faces and outer cylinders were not measured: {str(e).strip().split(chr(10))[0][:200]}",
            "value": None,
            "threshold": round(min_wall, 4),
        })
    for w, sf_name, ec_name, point in fc_walls:
        rules["min_wall_thickness"]["status"] = "fail"
        rules["min_wall_thickness"]["findings"].append({
            "status": "fail",
            "location": {"point": point, "face": sf_name},
            "message": f"Wall between flat face {sf_name} and outer cylinder {ec_name} is {w:.2f} mm < {min_wall:.2f} mm{wall_basis}",
            "value": round(w, 4),
            "threshold": round(min_wall, 4),
        })

    # 2. Thread engagement depth
    thread_factor = cfg["thread_depth_factor"]
    for o in open_rounds:  # so much of the wall was cut away after tapping that the bore is open at its side (#509)
        def on_axis(p, axis, o=o) -> bool:
            return g.parallel(axis, o["axis"], tol=1e-3) and g.dist_to_line(p, o["center"], o["axis"]) < 0.05
        if any(h["thread"] and on_axis(h["center"], h["axis"]) for h in holes):
            continue  # another piece of the bore carries the thread
        mid = g.dot(o["center"], o["axis"])
        for x in threads:
            if not x.get("internal") or x.get("body") != body["name"] or not on_axis(x["axis_point"], x.get("axis") or o["axis"]):
                continue
            t0, ta = g.dot(x["axis_point"], o["axis"]), g.dot(g.unit(x.get("axis") or o["axis"]), o["axis"])
            lo, hi = sorted((t0 + ta * x["start"], t0 + ta * x["end"]))
            if min(hi, mid + o["length"] / 2.0) - max(lo, mid - o["length"] / 2.0) > 0.05:
                if rules["thread_depth"]["status"] == "ok":
                    rules["thread_depth"]["status"] = "warn"
                rules["thread_depth"]["findings"].append({
                    "status": "warn",
                    "location": {"point": o["representative_point"], "face": o["faces"][0]},
                    "message": f"Thread engagement depth of {x.get('designation') or 'a thread'} not checked: its bore is open at the side",
                    "value": None,
                    "threshold": None,
                })
                break
    for h in holes:
        # Counterbores are bolt head recesses, never threaded; a step taken for one by its measures can still be a tap drill (M16 and M8)
        if _is_recess(h) and not (h.get("head_recess") and match_iso_tap_drill(h["diameter"])):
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
                    nom_d = float(thread_spec.upper()[1:].removeprefix("J").split("X")[0])  # MJ6x1 is a 6 mm thread too
                except ValueError:
                    pass
        scope = None  # why the factor says nothing about this thread
        if thread_spec and not nom_d:  # not metric, so no tap drill of a metric thread either (#476)
            if th and th.get("series") in INCH_SERIES and th.get("major_diameter"):
                nom_d = th["major_diameter"]
                if not cfg.get("thread_depth_any", True):
                    scope = "the value used here is for metric threads only"
            else:
                scope = "there is no rule for this kind of thread"
        elif not nom_d and (h["is_blind"] or h["thread"]):
            matched = match_iso_tap_drill(h["diameter"])
            if matched:
                nom_d, pitch, tap_drill = matched
                thread_spec = f"M{nom_d:.0f} tap drill (Kernloch Ø {tap_drill:.1f} mm)"

        if nom_d or scope:
            req_depth = thread_factor * (nom_d or 0.0)
            unsure, ts = None, []
            if th:
                act_depth = abs(th["end"] - th["start"])
                # SolidCraft lists a thread per piece of the hole: together they reach from the first to the last
                for x in threads:
                    if x.get("internal") and x.get("body") == th.get("body") and g.dist_to_line(x["axis_point"], h["center"], h["axis"]) < 0.05:
                        t0, ta = g.dot(x["axis_point"], h["axis"]), g.dot(g.unit(x.get("axis") or h["axis"]), h["axis"])
                        ts += [t0 + ta * x["start"], t0 + ta * x["end"]]
            elif "narrow" in h:
                act_depth = 0.0  # only the countersink is left, nothing carries a thread
            else:
                depth_val = _eval_length(session, feat_defn.get("depth"), default=h["length"])
                act_depth = min(depth_val, h["length"]) if depth_val else h["length"]
            standing = None
            if ts:
                try:
                    standing = _standing_wall(session, body["name"], h, (min(ts), max(ts)), faces, edges)
                except Exception as e:  # noqa: BLE001
                    unsure = f"part of the hole's wall may be cut away and what is left could not be read: {e}"
            try:
                run = _longest_run(session, body["name"], h, edges, (min(ts), max(ts)) if ts else None, standing)
            except Exception as e:  # noqa: BLE001
                run = None
                unsure = f"the hole is in several pieces and what lies between them could not be read: {e}"
            if run is not None:  # a screw holds in one lug at a time
                act_depth = run if th else min(act_depth, run)
            elif standing is not None:
                act_depth = min(act_depth, sum(b - a for a, b in standing))  # on both sides of a cross hole
            unknown = cfg.get("thread_depth_unknown") or scope or unsure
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
                    "message": (f"{'Hole step' if h.get('stepped') else 'Blind hole'} depth {act_depth:.1f} mm < {req_depth:.1f} mm "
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
                            f"({cfg.get('min_hole_text', 'minimum hole diameter of the profile')})"),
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
                                    "needs support or a teardrop/diamond profile to avoid bridging sag (Mechvane's own limit; the Hubs FDM guide describes the sag without a size)"),
                        "value": round(h["diameter"], 4),
                        "threshold": round(max_horiz_d, 4),
                        "source": src_hh,
                    })

    # 5. FDM heat-set inserts (Ruthex RX series / CNC Kitchen)
    if cfg.get("check_heat_set_inserts"):
        RUTHEX_SPECS = kt_vals["ruthex_specs"]
        src_ruthex = kt_vals["src_ruthex"]
        for h in holes:
            if _is_recess(h):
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
            elif INSERT_NAME.search(feat_name):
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
                                        f"needs an end mill of less than {2 * min_corner_r:g} mm (Mechvane's own limit; the Hubs CNC guide asks for ⅓ of the depth)"),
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
                                f"needs an end mill of less than {2 * min_corner_r:g} mm (Mechvane's own limit; the Hubs CNC guide asks for ⅓ of the depth)"),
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

        corners, probes = [], []
        for e in edges:
            p1, p2 = e["start"], e["end"]
            edge_vec = g.sub(p2, p1)
            if g.norm(edge_vec) <= 0.5 or abs(g.dot(g.unit(edge_vec), tool_dir)) <= 0.9:
                continue
            t = e.get("touches", [])
            if not t and "|" in e.get("name", ""):
                t = g.edge_base(e["name"]).split("|")
            if len(t) >= 2 and t[0] in f_map and t[1] in f_map:
                f1, f2 = f_map[t[0]], f_map[t[1]]
                mid = g.scale(g.add(p1, p2), 0.5)
                own = _corner_probes(f1, f2, mid, tool_dir)
                if own:
                    corners.append((e, mid, "90° " if f1.get("plane_normal") and f2.get("plane_normal") else "", len(probes), len(own)))
                    probes += own
        try:
            inside = _inside(session, body["name"], probes)
        except Exception as e:
            corners = []
            if rules["pocket_corner_radius"]["status"] == "ok":
                rules["pocket_corner_radius"]["status"] = "warn"
            rules["pocket_corner_radius"]["findings"].append({
                "status": "warn",
                "location": {"body": body["name"]},
                "message": f"Sharp inside corners were not checked: {str(e).strip().splitlines()[0][:200]}",
                "value": None,
                "threshold": round(min_corner_r, 4),
                "source": src_pcr,
            })
        for e, mid, angle, first, count in corners:
            if any(inside[first:first + count]):
                rules["pocket_corner_radius"]["status"] = "fail"
                rules["pocket_corner_radius"]["findings"].append({
                    "status": "fail",
                    "location": {"point": mid, "edge": e.get("name")},
                    "message": (f"Sharp vertical inside corner at {e.get('name', 'edge')} (radius 0 mm): "
                                f"CNC end mills cannot cut sharp {angle}internal corners; add a fillet or relief (Hubs CNC guide)"),
                    "value": 0.0,
                    "threshold": round(min_corner_r, 4),
                    "source": src_pcr,
                })

    # 7. CNC hole depth-to-diameter ratio (twist drill depth limit)
    max_depth_factor = cfg.get("max_hole_depth_factor")
    src_hdr = kt_vals["src_hole_depth_ratio"]
    if max_depth_factor is not None:
        for h in holes:
            if _is_recess(h):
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
        slit = {fn for h in holes if _slit(h, edges) for fn in h["faces"]}
        curved = {f["name"] for f in faces if not f.get("plane_normal") and (f["name"] in slit or f["name"] not in hole_faces
                  and not any(k in f["name"] for k in (":bore:", ":cbore:", ":csink:")))
                  and not _upright_wall(f, [e for e in edges if g.edge_touches(e["name"], f["name"])], tool_dir)}
        if curved:
            found, notes = _curved_undercuts(session, body["name"], faces, curved, slit, tool_dir, min_h)
            if found and rules["undercut"]["status"] != "fail":
                rules["undercut"]["status"] = "warn"
            rules["undercut"]["findings"].extend({**f, "source": src_uc} for f in found)
            not_checked += notes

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
    then follows the engagement table in hole_tables instead of the profile's flat factor, and edge distance and wall
    thickness the material's value where the profile has one (`material_rules`; the finding then names the material, and
    `material_limits` says where the material allows less than the profile). Without it
    the material saved in the part file applies, then the material assigned to the bodies in
    SolidCraft, if the table knows it. A material without a value in the table leaves threads unchecked
    (a warning per thread and `material_note`); all other rules run.
    verbose: by default, passing ('ok') checks are only counted in each rule's `ok_count` and full
    findings and `source` are included only for rules with warnings or failures; pass `verbose=True`
    to include `ok` findings and their rule sources as well.
    `not_checked` in the result (only where there is something to say) names walls and edge distances a rule would cover but could
    not measure, with the reason; they do not change the verdict."""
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
            # no engagement value: the threads stay unchecked, the other rules still apply (#391)
            cfg["thread_depth_unknown"] = hole_tables.no_engagement_value(material)
            material_note = f"thread depth not checked: {e}"
            if material.strip().lower() in PLASTICS:
                _apply_material_rules(cfg, profile, "plastic")
        else:
            entry = hole_tables.MATERIAL_ENGAGEMENT_DEPTHS[mat]
            cfg["thread_depth_factor"] = entry["factor"]
            cfg["thread_depth_any"] = bool(entry.get("any_thread"))
            cfg["thread_depth_basis"] = f" in {mat}" + ("" if entry.get("verified") else ", unverified value")
            _apply_material_rules(cfg, profile, mat)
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

    not_checked: list[dict] = []  # what a rule would cover but does not measure on this part; no part of the verdict (#477)
    for body in bodies:
        b_rules = _check_body(session, body, tl_map, threads, cfg, not_checked)
        for r_name, r_data in b_rules.items():
            all_rules[r_name]["findings"].extend(r_data["findings"])
            if r_data["status"] == "fail":
                all_rules[r_name]["status"] = "fail"
            elif r_data["status"] == "warn" and all_rules[r_name]["status"] != "fail":
                all_rules[r_name]["status"] = "warn"

    grooves = shaft_groove.stale(session_or_doc)
    if grooves:
        all_rules["shaft_groove"] = {"status": "fail", "ok_count": 0, "findings": grooves}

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
                rule_src = _private_source(r_name, private[r_name], cfg)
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
    if not_checked:
        summary += f"; {len(not_checked)} not checked (see not_checked)"

    return {
        "status": verdict,
        "verdict": verdict,
        "profile": profile_name,
        "material": material,
        "material_source": material_source,
        **({"material_note": material_note} if material_note else {}),
        **({"material_limits": cfg["material_notes"]} if cfg.get("material_notes") else {}),
        **({"private_rules": [{"rule": r, "value": d["wert"], "entry": d["privat"]["id"] if d["privat"] else None, "reason": d["grund"],
                               "public_value": d["oeffentlich"], "not_used": d["uebergangen"]} for r, d in private.items()]}
           if private else {}),
        **({"private_problems": private_problems} if private_problems else {}),
        "rules": all_rules,
        **({"not_checked": not_checked} if not_checked else {}),
        "summary": summary,
    }

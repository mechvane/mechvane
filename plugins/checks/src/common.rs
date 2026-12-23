// Shared helpers of the rule modules: vector maths, face and edge naming, cylinder grouping and hole classification
// (ports of mechvane/geometry.py). Every rule that works on holes builds on this file.

#[cfg(not(test))]
use crate::craft::plugin::commands;
use crate::craft::plugin::types::PluginError;
use crate::invalid;
use serde_json::{Map, Value, json};

pub type V = [f64; 3];

pub fn v(x: &Value) -> Option<V> {
    let a = x.as_array()?;
    Some([a.first()?.as_f64()?, a.get(1)?.as_f64()?, a.get(2)?.as_f64()?])
}
pub fn dot(a: V, b: V) -> f64 { a[0] * b[0] + a[1] * b[1] + a[2] * b[2] }
pub fn sub(a: V, b: V) -> V { [a[0] - b[0], a[1] - b[1], a[2] - b[2]] }
pub fn add(a: V, b: V) -> V { [a[0] + b[0], a[1] + b[1], a[2] + b[2]] }
pub fn scale(a: V, s: f64) -> V { [a[0] * s, a[1] * s, a[2] * s] }
pub fn cross(a: V, b: V) -> V { [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]] }
pub fn norm(a: V) -> f64 { dot(a, a).sqrt() }
pub fn unit(a: V) -> V { let n = norm(a); if n > 0.0 { scale(a, 1.0 / n) } else { a } }
pub fn dist_to_line(p: V, origin: V, axis: V) -> f64 {
    let a = unit(axis);
    let d = sub(p, origin);
    norm(sub(d, scale(a, dot(d, a))))
}
pub fn parallel(a: V, b: V, tol: f64) -> bool { norm(cross(unit(a), unit(b))) < tol }
// Python round() takes ties to even
pub fn round4(x: f64) -> f64 { (x * 1e4).round_ties_even() / 1e4 }

/// geometry.edge_touches: an edge "<face A>|<face B>" borders a face; face names may contain "|" themselves.
pub fn edge_touches(edge: &str, face: &str) -> bool {
    edge == face
        || edge.strip_prefix(face).is_some_and(|r| r.starts_with('|'))
        || edge.strip_suffix(face).is_some_and(|r| r.ends_with('|'))
        || edge.split('|').any(|s| s == face)
}

/// geometry.blend_parts is not None: "F4:blend(...)" (since 0.40) or "F4:blend:..." (up to 0.30).
pub fn is_blend(name: &str) -> bool { blend_parts(name).is_some() }

/// Feature id from a face name "F{id}:...", as `_extract_holes` reads it.
pub fn feature_id(name: &str) -> Option<i64> {
    let head = name.split(':').next()?;
    let digits = head.strip_prefix('F')?;
    if !digits.is_empty() && digits.chars().all(|c| c.is_ascii_digit()) { digits.parse().ok() } else { None }
}

/// Commands a run may give (the app's default ceiling); one more ends it, and every rule is lost.
pub const MAX_CALLS: usize = 256;
/// Kept for the panel at the end of a run and for `run_kept`.
pub const PANEL_CALLS: usize = 16;
thread_local!(static CALLS: std::cell::Cell<usize> = const { std::cell::Cell::new(0) });
pub fn reset_calls() { CALLS.with(|c| c.set(0)) }

/// Commands given so far in this run.
pub fn calls() -> usize { CALLS.with(|c| c.get()) }

pub fn run(cmd: &str, args: Value) -> Result<Value, PluginError> {
    // the app would stop the run and every rule with it; a refused command is one the rules know how to report (#422)
    if calls() >= MAX_CALLS - PANEL_CALLS { return Err(PluginError::LimitExceeded("the part has too many holes or bodies for one plugin run".into())) }
    run_kept(cmd, args)
}

/// For the few commands without which no rule can run (saved profile and material): they may use the reserve.
pub fn run_kept(cmd: &str, args: Value) -> Result<Value, PluginError> {
    CALLS.with(|c| c.set(c.get() + 1));
    #[cfg(test)]
    return tests::answer(cmd, args);
    #[cfg(not(test))]
    {
    let out = commands::run(cmd, &args.to_string())?;
    serde_json::from_str(&out).map_err(|e| invalid(cmd, e))
    }
}

/// A cylindrical face as model.faces reports it.
#[derive(Clone)]
pub struct Cyl {
    pub name: String,
    pub axis: V,
    pub origin: V,
    pub radius: f64,
    pub area: f64,
    pub centroid: Option<V>,
    pub point: Option<V>,
    pub normal: Option<V>,
}

pub fn cyl_of(f: &Value) -> Option<Cyl> {
    let c = f.get("cylinder").filter(|c| !c.is_null())?;
    Some(Cyl {
        name: f["name"].as_str().unwrap_or_default().to_string(),
        axis: v(&c["axis"])?,
        origin: v(&c["origin"])?,
        radius: c["radius"].as_f64()?,
        area: f["area"].as_f64().unwrap_or(0.0),
        centroid: v(&f["centroid"]),
        point: v(&f["point"]),
        // Python: grp[0].get("normal") or grp[0].get("plane_normal"); null counts as absent
        normal: v(&f["normal"]).or_else(|| v(&f["plane_normal"])),
    })
}

/// geometry.group_cylindrical_faces
pub fn group_cylinders(faces: &[Cyl]) -> Vec<Vec<Cyl>> {
    let mut groups = Vec::new();
    let mut used = vec![false; faces.len()];
    for i in 0..faces.len() {
        if used[i] { continue }
        let c1 = &faces[i];
        let mut grp = vec![c1.clone()];
        used[i] = true;
        for j in 0..faces.len() {
            if used[j] { continue }
            let c2 = &faces[j];
            if parallel(c1.axis, c2.axis, 1e-3) && dist_to_line(c1.origin, c2.origin, c2.axis) < 0.05
                && (c1.radius - c2.radius).abs() < 0.05 {
                grp.push(c2.clone());
                used[j] = true;
            }
        }
        groups.push(grp);
    }
    groups
}

pub fn group_centroid(grp: &[Cyl]) -> Option<V> {
    let area: f64 = grp.iter().map(|f| f.area).sum();
    if area <= 0.0 || grp.iter().any(|f| f.centroid.is_none()) { return None }
    let mut cen = [0.0; 3];
    for f in grp {
        let c = f.centroid.unwrap_or_default();
        for i in 0..3 { cen[i] += f.area * c[i] / area }
    }
    Some(cen)
}

/// geometry.cylinder_group_is_open
pub fn group_is_open(grp: &[Cyl]) -> bool {
    let c = &grp[0];
    if c.radius <= 0.0 { return false }
    match group_centroid(grp) {
        Some(cen) => dist_to_line(cen, c.origin, unit(c.axis)) > 0.3 * c.radius,
        None => false,
    }
}

/// geometry.cylinder_group_closed_side
pub fn group_closed_side(grp: &[Cyl]) -> Option<V> {
    if !group_is_open(grp) { return None }
    let c = &grp[0];
    let axis = unit(c.axis);
    let vv = sub(group_centroid(grp)?, c.origin);
    Some(unit(sub(vv, scale(axis, dot(vv, axis)))))
}

/// geometry.cylinder_group_arcs: per face its middle direction and half opening angle, None when the faces close the circle
pub fn group_arcs(grp: &[Cyl]) -> Option<Vec<(V, f64)>> {
    let mut arcs = Vec::new();
    for i in 0..grp.len() {
        let one = &grp[i..=i];
        let side = group_closed_side(one)?;
        let c = &one[0];
        let ratio = dist_to_line(group_centroid(one)?, c.origin, unit(c.axis)) / c.radius;
        let (mut lo, mut hi) = (1e-6, std::f64::consts::PI);
        for _ in 0..50 {
            let mid: f64 = (lo + hi) / 2.0;
            if mid.sin() / mid > ratio { lo = mid } else { hi = mid }
        }
        arcs.push((side, (lo + hi) / 2.0));
    }
    // closed only where the arcs together go round: pieces above each other (a fork, a groove) cover the same angles
    let tau = 2.0 * std::f64::consts::PI;
    let (axis, u) = (unit(grp[0].axis), arcs.first()?.0);
    let w = cross(axis, u);
    let mut spans: Vec<(f64, f64)> = arcs.iter().flat_map(|&(side, half)| {
        let mid = dot(side, w).atan2(dot(side, u));
        [-1.0, 0.0, 1.0, 2.0].map(|k| (mid + tau * k - half, mid + tau * k + half))
    }).collect();
    spans.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let mut reach: f64 = 0.0;
    for (start, end) in spans {
        if start <= reach + 2e-2 { reach = reach.max(end) }
    }
    if reach >= tau - 2e-2 { None } else { Some(arcs) }
}

/// geometry.arcs_face: whether the point of the circle nearest to `point` lies on one of the arcs
pub fn arcs_face(arcs: &Option<Vec<(V, f64)>>, point: V, origin: V, axis: V) -> bool {
    let Some(arcs) = arcs else { return true };
    let rel = sub(point, origin);
    let radial = sub(rel, scale(axis, dot(rel, axis)));
    if norm(radial) < 1e-9 { return true }
    let u = unit(radial);
    arcs.iter().any(|(side, half)| dot(u, *side).clamp(-1.0, 1.0).acos() <= half + 1e-2)
}

/// geometry.cylinder_group_length
pub fn group_length(grp: &[Cyl]) -> f64 {
    let c = &grp[0];
    let r = c.radius;
    let area: f64 = grp.iter().map(|f| f.area).sum();
    let lone_half = grp.len() == 1
        && grp[0].centroid.is_some_and(|cen| dist_to_line(cen, c.origin, unit(c.axis)) > 0.3 * r);
    if lone_half { area / (std::f64::consts::PI * r) } else { area / (2.0 * std::f64::consts::PI * r) }
}

pub fn group_feature(grp: &[Cyl]) -> Option<i64> { grp.iter().find_map(|f| feature_id(&f.name)) }

fn is_pattern_or_mirror(info: &Value) -> bool {
    let t = info["type"].as_str().unwrap_or("");
    t == "MirrorFeature" || t.ends_with("PatternFeature")
}

/// geometry._pattern_blend_sources: ids of the FilletFeatures a pattern or mirror replicates, transitively.
fn pattern_blend_sources(feat_id: i64, timeline: &Map<String, Value>) -> Vec<i64> {
    let (mut out, mut visited, mut stack) = (Vec::new(), Vec::new(), vec![feat_id]);
    while let Some(cid) = stack.pop() {
        if visited.contains(&cid) { continue }
        visited.push(cid);
        let Some(info) = timeline.get(&cid.to_string()) else { continue };
        if !is_pattern_or_mirror(info) { continue }
        for r in info["definition"]["features"].as_array().cloned().unwrap_or_default() {
            let src = match &r {
                Value::Number(n) => n.as_i64().filter(|i| timeline.contains_key(&i.to_string())),
                Value::String(t) => match t.parse::<i64>() {
                    Ok(i) if timeline.contains_key(&i.to_string()) => Some(i),
                    _ => timeline.iter().find(|(_, f)| f["name"].as_str() == Some(t.as_str()))
                        .and_then(|(k, _)| k.parse::<i64>().ok()),
                },
                _ => None,
            };
            let Some(src) = src else { continue };
            let sinfo = &timeline[&src.to_string()];
            if is_pattern_or_mirror(sinfo) { stack.push(src) }
            else if sinfo["type"].as_str() == Some("FilletFeature") { out.push(src) }
        }
    }
    out
}

/// geometry._is_copied_blend_group (#229): an open cylinder group made by a pattern or mirror whose fillet name
/// was dropped by SolidCraft, with the radius of a replicated FilletFeature (read from its faces or its definition;
/// a parametric radius Python resolves with `expr.evaluate` counts as unknown here).
fn is_copied_blend_group(grp: &[Cyl], feat_id: Option<i64>, groups: &[Vec<Cyl>], timeline: &Map<String, Value>) -> bool {
    let Some(feat_id) = feat_id else { return false };
    let Some(info) = timeline.get(&feat_id.to_string()) else { return false };
    if !is_pattern_or_mirror(info) { return false }
    if grp.iter().any(|f| f.name.contains(":bore:") || f.name.contains(":cut:") || f.name.to_lowercase().contains("hole")) {
        return false;
    }
    if !group_is_open(grp) { return false }
    let sources = pattern_blend_sources(feat_id, timeline);
    if sources.is_empty() { return false }
    let mut radii = Vec::new();
    let mut seen = Vec::new();
    for og in groups {
        if let Some(fid) = og.iter().find_map(|f| feature_id(&f.name).filter(|id| sources.contains(id))) {
            // Python takes the first face of the group that carries a source id, then the group's first radius
            seen.push(fid);
            radii.push(og[0].radius);
        }
    }
    for sid in &sources {
        if seen.contains(sid) { continue }
        let r = eval_length(&timeline[&sid.to_string()]["definition"]["radius"], 0.0);
        if r > 0.0 { radii.push(r) }
    }
    let r = grp[0].radius;
    radii.iter().any(|fr| (r - fr).abs() < 0.05)
}

/// geometry.classify_hole_groups with keep_open=True and probe=False (see the header comment).
pub fn classify(body: &str, groups: &[Vec<Cyl>], timeline: &Map<String, Value>, threads: &[Value], bmin: V, bmax: V)
             -> (Vec<bool>, Option<String>) {
    let mut is_hole = vec![false; groups.len()];
    let mut guessed = None; // why SolidCraft could not say on which side the material is
    let mut ambiguous = Vec::new();
    for (idx, grp) in groups.iter().enumerate() {
        let feat = group_feature(grp).and_then(|id| timeline.get(&id.to_string())).cloned().unwrap_or(Value::Null);
        let ftype = feat["type"].as_str().unwrap_or("");
        if matches!(ftype, "FilletFeature" | "ChamferFeature") || grp.iter().any(|f| is_blend(&f.name) || f.name.contains(":bend."))
            || is_copied_blend_group(grp, group_feature(grp), groups, timeline) {
            continue;
        }
        let op = feat["definition"]["operation"].as_str().or_else(|| feat["operation"].as_str()).unwrap_or("");
        if ftype == "HoleFeature" { is_hole[idx] = true; continue }
        // keep_open: an open round is classified like any other group
        if grp.iter().any(|f| f.name.contains(":bore:") || f.name.contains(":cut:")) { is_hole[idx] = true; continue }
        if grp.iter().any(|f| f.name.to_lowercase().contains("hole")) { is_hole[idx] = true; continue }
        let (p0, axis) = (grp[0].origin, unit(grp[0].axis));
        let internal_thread = threads.iter().any(|th| {
            th["internal"].as_bool().unwrap_or(false)
                && v(&th["axis_point"]).is_some_and(|ap| dist_to_line(ap, p0, axis) < 0.05)
        });
        if internal_thread { is_hole[idx] = true; continue }
        if let (Some(n), Some(pt)) = (grp[0].normal, grp[0].point.or(grp[0].centroid)) {
            let p_axis = add(p0, scale(axis, dot(sub(pt, p0), axis)));
            let s = dot(n, sub(pt, p_axis));
            if s < -1e-4 { is_hole[idx] = true; continue }
            if s > 1e-4 { continue }
        }
        // a cut leaves holes and pins alike: the side of the material decides
        ambiguous.push((idx, op.to_string()));
    }
    // Probe: the point just outside the cylinder wall, in material or not (Python's probe sphere centre)
    let mut probes: Vec<(usize, V)> = Vec::new();
    for (idx, _) in &ambiguous {
        let c = &groups[*idx][0];
        let Some(pt) = c.point else { continue };
        let (axis, p0) = (unit(c.axis), c.origin);
        let rad = sub(pt, add(p0, scale(axis, dot(sub(pt, p0), axis))));
        let d_rad = norm(rad);
        if d_rad < 1e-4 { continue }
        let delta = (0.05 * c.radius).min(0.1);
        probes.push((*idx, add(pt, scale(rad, delta / d_rad))));
    }
    let mut handled = vec![false; groups.len()];
    for chunk in probes.chunks(256) {
        let pts: Vec<V> = chunk.iter().map(|(_, p)| *p).collect();
        let res = match run("inspect.classify_points", json!({"body": body, "points": pts})) {
            Ok(res) => res,
            Err(e) => { guessed.get_or_insert(reason(&e)); continue }
        };
        let results = res["results"].as_array().cloned().unwrap_or_default();
        for ((idx, _), r) in chunk.iter().zip(&results) {
            match r["class"].as_str() {
                Some("inside") => { is_hole[*idx] = true; handled[*idx] = true }
                Some("outside") => { is_hole[*idx] = false; handled[*idx] = true }
                _ => {}
            }
        }
    }
    // Geometric fallback (Python: groups the probe did not handle)
    for (idx, op) in ambiguous {
        if handled[idx] { continue }
        let c = &groups[idx][0];
        let (r, axis, p0) = (c.radius, unit(c.axis), c.origin);
        let (mut larger, mut smaller) = (false, false);
        for (other_idx, other) in groups.iter().enumerate() {
            if other_idx == idx { continue }
            let oc = &other[0];
            if parallel(axis, oc.axis, 1e-3) && dist_to_line(p0, oc.origin, oc.axis) < 0.05 {
                if oc.radius > r + 1e-3 { larger = true } else if oc.radius < r - 1e-3 { smaller = true }
            }
        }
        is_hole[idx] = if op == "cut" || larger {
            true
        } else if smaller || matches!(op.as_str(), "join" | "new_body" | "new") {
            false
        } else {
            // Python checks x and y only, whatever the axis is
            bmin[0] + r < p0[0] && p0[0] < bmax[0] - r && bmin[1] + r < p0[1] && p0[1] < bmax[1] - r
        };
    }
    (is_hole, guessed)
}


/// A hole, an open round (slot end, notch) or an external cylinder, as `_extract_holes` builds them.
pub struct Hole {
    pub faces: Vec<String>,
    /// representative_point: the pick point of the group's first face
    pub point: Value,
    pub radius: f64,
    pub axis: V,
    pub origin: V,
    pub center: V,
    pub length: f64,
    pub closed_side: Option<V>,
    /// external cylinders only: `group_arcs`
    pub arcs: Option<Vec<(V, f64)>>,
    /// the timeline entry of the feature that made it (`{}` when unknown)
    pub feature: Value,
    /// `_extract_holes` "is_blind": the feature left an end cap face (the floor of a counterbore or countersink does not count)
    pub is_blind: bool,
    /// the internal thread (`model.threads` entry) matched to the hole
    pub thread: Option<Value>,
}

impl Hole {
    pub fn diameter(&self) -> f64 { 2.0 * self.radius }
    /// A counterbore is a recess for the bolt head, not a hole of its own.
    pub fn has_cbore(&self) -> bool { self.faces.iter().any(|f| f.contains(":cbore:")) }
}

/// The thread match of `_extract_holes`: internal threads on the hole's axis with an axial overlap; each thread goes to at most
/// one hole, the highest overlap first (then the thread nearest the hole's centre).
fn match_threads(holes: &mut [Hole], threads: &[Value]) {
    let mut cands: Vec<(f64, f64, usize, usize)> = Vec::new();
    for (hi, h) in holes.iter().enumerate() {
        let c_proj = dot(h.center, h.axis);
        let (h_min, h_max) = (c_proj - h.length / 2.0, c_proj + h.length / 2.0);
        for (ti, th) in threads.iter().enumerate() {
            if th["internal"].as_bool() != Some(true) { continue }
            let th_axis = v(&th["axis"]);
            if th_axis.is_some_and(|a| !parallel(a, h.axis, 1e-3)) { continue }
            let Some(ap) = v(&th["axis_point"]) else { continue };
            if dist_to_line(ap, h.center, h.axis) >= 0.05 { continue }
            let t_axis = th_axis.map(unit).unwrap_or(h.axis);
            let at = |k: &str| add(ap, scale(t_axis, th[k].as_f64().unwrap_or(0.0)));
            let (a, b) = (dot(at("start"), h.axis), dot(at("end"), h.axis));
            let (t_min, t_max) = (a.min(b), a.max(b));
            let overlap = h_max.min(t_max) - h_min.max(t_min);
            let axial = ((t_min + t_max) / 2.0 - c_proj).abs();
            if overlap > -0.05 { cands.push((overlap, -axial, hi, ti)) }
        }
    }
    // sorted(candidates, reverse=True): descending by overlap, then -axial, then the indices
    cands.sort_by(|a, b| b.partial_cmp(a).unwrap_or(std::cmp::Ordering::Equal));
    let (mut used_h, mut used_t) = (vec![false; holes.len()], vec![false; threads.len()]);
    for (_, _, hi, ti) in cands {
        if !used_h[hi] && !used_t[ti] {
            holes[hi].thread = Some(threads[ti].clone());
            used_h[hi] = true;
            used_t[ti] = true;
        }
    }
}

/// Python truthiness of a JSON value (`if x:`).
pub fn truthy(x: &Value) -> bool {
    match x {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().is_some_and(|f| f != 0.0),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}

/// The blind-hole test of `_extract_holes`: a hole feature with a `depth` (and no `to`) is blind when it has an end cap face
/// (not the floor of a counterbore or countersink); any other feature is blind when it has a non-cylindrical face.
/// Sheet metal bends (`:bend.inner:`) are no holes, see geometry.is_bend_face; a profile hole of a plate is no blind hole, see geometry.has_floor (#391).
fn blind_hole(faces: &[Value], fid: Option<i64>, feature: &Value, center: V, axis: V, radius: f64, length: f64) -> bool {
    let prefix = fid.map(|id| format!("F{id}:"));
    let own = |f: &Value| prefix.as_ref().is_some_and(|p| f["name"].as_str().is_some_and(|n| n.starts_with(p)));
    if feature["type"].as_str() == Some("HoleFeature") {
        let defn = &feature["definition"];
        if defn.get("depth").is_some() && defn.get("to").is_none() {
            return faces.iter().filter(|f| own(f) && !truthy(&f["cylinder"])).any(|f| { let n = f["name"].as_str().unwrap_or(""); !n.contains(":cbore:") && !n.contains(":csink:") });
        }
        false
    } else {
        faces.iter().filter(|f| !truthy(&f["cylinder"])).any(|f| {
            // on the face; the centroid of a plate around a central hole lies in the hole
            let Ok(p) = serde_json::from_value::<V>(f["point"].clone()) else { return false };
            let v = sub(p, center);
            let t = dot(v, axis);
            let radial = sub(v, scale(axis, t));
            dot(radial, radial).sqrt() < radius - 1e-3 && (own(f) || t.abs() <= length / 2.0 + 0.05)
        })
    }
}

pub struct Extracted {
    pub faces: Vec<Value>,
    pub edges: Vec<Value>,
    pub holes: Vec<Hole>,
    pub open_rounds: Vec<Hole>,
    pub ext: Vec<Hole>,
    pub debug: Vec<Value>,
    /// Set when `inspect.classify_points` failed: holes and pins were told apart by the geometry alone (#417).
    pub guessed: Option<String>,
    /// `hole_distances::distances`, asked for once and read by two rules.
    pub dists: std::cell::OnceCell<(Vec<crate::hole_distances::Distances>, Option<String>)>,
}

impl Extracted {
    /// The warning the rules that read every hole start with then: a hole taken for a pin is not measured, so they must not pass.
    pub fn guess_finding(&self, rule: &str, body: &Value) -> Option<Value> {
        self.guessed.as_ref().map(|why| json!({
            "rule": rule, "status": "warn", "location": {"body": body["name"]},
            "message": format!("Holes and pins could not be told apart for certain: {why}"), "value": null, "threshold": null,
        }))
    }
}

/// design_rules._extract_holes: group the cylindrical faces per feature, classify the groups, split them into holes,
/// open rounds and external cylinders.
fn extract_holes(body: &Value, faces: Vec<Value>, edges: Vec<Value>, timeline: &Map<String, Value>, threads: &[Value]) -> Extracted {
    let name = body["name"].as_str().unwrap_or_default();
    let (bmin, bmax) = (v(&body["bbox"]["min"]).unwrap_or_default(), v(&body["bbox"]["max"]).unwrap_or_default());

    // group per feature (in order of first appearance), then classify all groups together
    let mut per_feature: Vec<(Option<i64>, Vec<Cyl>)> = Vec::new();
    for c in faces.iter().filter_map(cyl_of) {
        let fid = feature_id(&c.name);
        match per_feature.iter_mut().find(|(k, _)| *k == fid) {
            Some((_, list)) => list.push(c),
            None => per_feature.push((fid, vec![c])),
        }
    }
    let groups: Vec<Vec<Cyl>> = per_feature.iter().flat_map(|(_, l)| group_cylinders(l)).collect();
    let (is_hole, guessed) = classify(name, &groups, timeline, threads, bmin, bmax);

    let (mut holes, mut open_rounds, mut ext, mut debug) = (Vec::new(), Vec::new(), Vec::new(), Vec::new());
    for (grp, &hole) in groups.iter().zip(&is_hole) {
        let c = &grp[0];
        let axis = unit(c.axis);
        let total_area: f64 = grp.iter().map(|f| f.area).sum();
        if total_area <= 0.0 || c.radius <= 0.0 { continue } // degenerate face: Python would divide by zero
        let weighted_t = grp.iter().map(|f| f.area * dot(sub(f.centroid.unwrap_or(c.origin), c.origin), axis))
            .sum::<f64>() / total_area;
        let center = add(c.origin, scale(axis, weighted_t));
        let rep = |p: Option<V>| p.map(|p| json!(p)).unwrap_or(json!(center));
        let closed_side = if hole { group_closed_side(grp) } else { None };
        let fid = group_feature(grp);
        let feature = fid.and_then(|id| timeline.get(&id.to_string()).cloned()).unwrap_or_else(|| json!({}));
        let is_blind = hole && blind_hole(&faces, fid, &feature, center, axis, c.radius, group_length(grp));
        let round = Hole {
            faces: grp.iter().map(|f| f.name.clone()).collect(),
            point: if hole { rep(c.point) } else { rep(c.point.or(c.centroid)) },
            radius: c.radius,
            axis,
            origin: c.origin,
            center,
            length: group_length(grp),
            closed_side,
            arcs: if hole { None } else { group_arcs(grp) },
            feature,
            is_blind,
            thread: None,
        };
        debug.push(json!({"faces": round.faces, "hole": hole, "closed_side": closed_side, "center": center}));
        if !hole { ext.push(round) } else if closed_side.is_some() { open_rounds.push(round) } else { holes.push(round) }
    }
    match_threads(&mut holes, threads);
    Extracted { faces, edges, holes, open_rounds, ext, debug, guessed, dists: Default::default() }
}

/// First line of a command's error, as the Python checks show it.
pub fn reason(e: &PluginError) -> String {
    if let PluginError::LimitExceeded(why) = e { return why.clone() } // our own words
    format!("{e:?}").lines().next().unwrap_or_default().chars().take(200).collect()
}

/// The open design as the rules read it: every body with its holes, and the timeline by feature id.
pub struct Design {
    pub bodies: Vec<(Value, Extracted)>,
    pub timeline: Map<String, Value>,
    pub threads: Vec<Value>,
}

/// document.inspect plus, per body, `extract_holes`. `model.threads` is refused to a read entry up to SolidCraft 0.60 (not marked
/// read-only, ticket 6174) and allowed from 0.62; the manifest requires 0.69, so it is available. A refused command ended the run
/// up to 0.68; since 0.69 the plugin gets the error and goes on. Threads, edges and feature definitions are therefore passed on
/// with `?`: a rule must not say "ok" on data that is missing (#417). Without `inspect.classify_points` the geometry decides,
/// and the rules that read every hole warn (`Extracted::guess_finding`), as in Python.
pub fn load_design() -> Result<Design, PluginError> {
    let doc = run("document.inspect", json!({"measure": true}))?;
    // model.threads is read-only since SolidCraft 0.62 (min_host_version is 0.69)
    let threads: Vec<Value> = run("model.threads", json!({}))?["threads"].as_array().cloned().unwrap_or_default();
    // feature id -> timeline entry, with its definition for the feature types whose operation matters
    let mut timeline = Map::new();
    let mut bare: Vec<i64> = Vec::new();
    for f in doc["timeline"].as_array().cloned().unwrap_or_default() {
        let Some(id) = f["id"].as_i64() else { continue };
        let ftype = f["type"].as_str().unwrap_or("");
        if (matches!(ftype, "HoleFeature" | "CylinderFeature" | "ExtrudeFeature" | "MirrorFeature" | "FilletFeature")
            || ftype.ends_with("PatternFeature")) && f["definition"].as_object().is_none_or(|d| d.is_empty()) {
            bare.push(id);
        }
        timeline.insert(id.to_string(), f);
    }
    if !bare.is_empty() { // all in one command: a run has 256 (#422)
        let seen = run("timeline.inspect", json!({"features": bare}))?; // `features` since 0.69
        let seen = seen["features"].as_array().cloned().unwrap_or_default();
        for id in bare {
            let Some(f) = seen.iter().find(|f| f["id"] == id) else { return Err(invalid("timeline.inspect", format!("feature {id} is missing"))) };
            timeline[&id.to_string()]["definition"] = f["definition"].clone();
        }
    }
    let mut bodies = Vec::new();
    // faces and edges of each body are two commands; without them there is nothing to judge
    let count = doc["bodies"].as_array().map_or(0, Vec::len);
    if 2 * count + calls() > MAX_CALLS - PANEL_CALLS {
        return Err(PluginError::LimitExceeded(format!("the part has {count} bodies, one plugin run can read about {}: use check_design of the Mechvane server", (MAX_CALLS - PANEL_CALLS) / 2 - 2)));
    }
    let list = |cmd: &str, key: &str, body: &Value| Ok(run(cmd, json!({"body": body["name"]}))?[key].as_array().cloned().unwrap_or_default());
    // all faces and edges before the first probe, which may do without an answer
    let mut read: Vec<(Value, Vec<Value>, Vec<Value>)> = Vec::new();
    for body in doc["bodies"].as_array().cloned().unwrap_or_default() {
        let (faces, edges) = (list("model.faces", "faces", &body)?, list("model.edges", "edges", &body)?);
        read.push((body, faces, edges));
    }
    for (body, faces, edges) in read {
        let ex = extract_holes(&body, faces, edges, &timeline, &threads);
        bodies.push((body, ex));
    }
    Ok(Design { bodies, timeline, threads })
}

/// geometry.eval_length without the command: a number as it is, a string as "<number>" or "<number> mm", else `default`.
/// Python also asks `expr.evaluate` for any other expression; SolidCraft refuses that command to a read entry (it is
/// not marked read-only up to 0.60 and the refusal ends the run), so such a depth falls back to `default` here.
pub fn eval_length(val: &Value, default: f64) -> f64 {
    match val {
        Value::Number(n) => n.as_f64().unwrap_or(default),
        Value::String(s) => {
            let t = s.trim();
            let t = t.strip_suffix("mm").map(str::trim).unwrap_or(t);
            t.parse::<f64>().unwrap_or(default)
        }
        _ => default,
    }
}

/// design_rules._get_cfg for a named profile: the shared table `mechvane/data/design_profiles.json`.
pub struct Profile {
    pub cfg: Value,
    pub build_direction: V,
}

const PROFILES: &str = include_str!("../../../mechvane/data/design_profiles.json");

pub fn load_profile(name: &str, build_direction: Option<&str>) -> Result<Profile, PluginError> {
    let all: Value = serde_json::from_str(PROFILES).map_err(|e| invalid("profiles", e))?;
    let cfg = all.get(name).cloned().ok_or_else(|| invalid("profile", format!("unknown profile `{name}`")))?;
    let dir = match build_direction {
        Some(s) => match s.trim().to_uppercase().as_str() {
            "+Z" => [0.0, 0.0, 1.0], "-Z" => [0.0, 0.0, -1.0], "+X" => [1.0, 0.0, 0.0],
            "-X" => [-1.0, 0.0, 0.0], "+Y" => [0.0, 1.0, 0.0], "-Y" => [0.0, -1.0, 0.0],
            _ => return Err(invalid("build_direction", format!("invalid build_direction `{s}`, expected one of +Z -Z +X -X +Y -Y"))),
        },
        None => v(&cfg["build_direction"]).unwrap_or([0.0, 0.0, 1.0]),
    };
    Ok(Profile { cfg, build_direction: dir })
}

/// A value of a catalog entry by (lowercase) name part: the catalog is the only source.
pub fn catalog_value(entry: &str, name_parts: &[&str]) -> Option<f64> {
    let e: Value = serde_json::from_str(entry).ok()?;
    e["werte"].as_array()?.iter()
        .find(|w| w["name"].as_str().is_some_and(|n| { let n = n.to_lowercase(); name_parts.iter().any(|p| n.contains(p)) }))
        .and_then(|w| w["wert"].as_f64())
}

/// A rule's result: its status (fail before warn before ok) and findings.
pub fn rule_result(findings: Vec<Value>) -> Value {
    let status = if findings.iter().any(|f| f["status"] == "fail") { "fail" }
        else if findings.iter().any(|f| f["status"] == "warn") { "warn" } else { "ok" };
    json!({"status": status, "findings": findings})
}

/// The rule's source as design_rules.rule_sources() gives it: the first source of the catalog entry that states it.
pub fn rule_source(entry: &str) -> Value {
    let Ok(e) = serde_json::from_str::<Value>(entry) else { return Value::Null };
    let q = &e["quellen"][0];
    if q.is_null() { return Value::Null }
    json!({"entry": e["id"], "titel": e["aussage"], "url": q["url"], "stelle": q["stelle"], "zitat": q["zitat"]})
}

/// The source for a rule under a profile: the profile may name another source of the same catalog entry by URL
/// (`source_select` in design_profiles.json) and keep only the sentences of the entry's statement that contain a word.
/// Same as `design_rules._profile_source`; the source stays as it is when the profile names none or the URL is not found.
pub fn profile_source(entry: &str, rule: &str, profile: &Profile) -> Value {
    let src = rule_source(entry);
    let sel = &profile.cfg["source_select"][rule];
    let (Ok(e), Some(url)) = (serde_json::from_str::<Value>(entry), sel["url"].as_str()) else { return src };
    let Some(q) = e["quellen"].as_array().and_then(|qs| qs.iter().find(|q| q["url"] == url)) else { return src };
    let mut out = json!({"entry": e["id"], "titel": e["aussage"], "url": q["url"], "stelle": q["stelle"], "zitat": q["zitat"]});
    if let Some(word) = sel["titel_contains"].as_str() {
        let parts: Vec<&str> = e["aussage"].as_str().unwrap_or("").split(". ").filter(|p| p.contains(word)).collect();
        if !parts.is_empty() {
            let titel = parts.join(". ");
            out["titel"] = json!(if titel.ends_with('.') { titel } else { format!("{titel}.") });
        }
    }
    out
}

/// Python's repr of a float (`str(0.1)`, `1e-05`, `-0.0`), as the messages print numbers inside f-strings of lists.
pub fn py_float(x: f64) -> String {
    if x.is_nan() { return "nan".into() }
    if x.is_infinite() { return if x > 0.0 { "inf".into() } else { "-inf".into() } }
    if x == 0.0 { return if x.is_sign_negative() { "-0.0".into() } else { "0.0".into() } }
    let e = format!("{x:e}"); // shortest digits that round-trip, like repr
    let (mant, exp) = e.split_once('e').unwrap_or((&e, "0"));
    let exp: i32 = exp.parse().unwrap_or(0);
    let sign = if mant.starts_with('-') { "-" } else { "" };
    let digits: String = mant.chars().filter(|c| c.is_ascii_digit()).collect();
    if (-4..16).contains(&exp) {
        if exp >= 0 {
            let int_len = exp as usize + 1;
            let mut d = digits.clone();
            while d.len() < int_len { d.push('0') }
            let (i, f) = d.split_at(int_len);
            format!("{sign}{i}.{}", if f.is_empty() { "0" } else { f })
        } else {
            format!("{sign}0.{}{digits}", "0".repeat((-exp - 1) as usize))
        }
    } else {
        let (first, rest) = digits.split_at(1);
        let m = if rest.is_empty() { first.to_string() } else { format!("{first}.{rest}") };
        format!("{sign}{m}e{}{:02}", if exp < 0 { "-" } else { "+" }, exp.abs())
    }
}

/// Python's `str()` of a JSON value inside an f-string: numbers as Python prints them, lists as `[a, b]`.
pub fn py_str(val: &Value) -> String {
    match val {
        Value::Number(n) => if let Some(i) = n.as_i64() { i.to_string() } else { py_float(n.as_f64().unwrap_or(0.0)) },
        Value::Array(a) => format!("[{}]", a.iter().map(py_str).collect::<Vec<_>>().join(", ")),
        Value::String(s) => s.clone(),
        other => other.to_string(),
    }
}

/// geometry.blend_parts: the faces a blend face joins, from its name ("F4:blend(F1:+x|F1:+z)", wrapped as
/// "F4:inner(F3:blend(...))", with a copy suffix like "@F5.1", or "F4:blend:F1:+x|F1:+z" up to 0.30).
pub fn blend_parts(name: &str) -> Option<Vec<String>> {
    if let Some(i) = name.find(":blend(") {
        let start = i + ":blend(".len();
        let (mut depth, mut cur, mut parts) = (1, start, Vec::new());
        for (off, ch) in name[start..].char_indices() {
            let pos = start + off;
            match ch {
                '(' => depth += 1,
                ')' => {
                    depth -= 1;
                    if depth == 0 { parts.push(name[cur..pos].to_string()); return Some(parts) }
                }
                '|' if depth == 1 => { parts.push(name[cur..pos].to_string()); cur = pos + 1 }
                _ => {}
            }
        }
    }
    let i = name.find(":blend:")?;
    let rest = &name[i + ":blend:".len()..];
    let rest = rest.split('@').next().unwrap_or(rest);
    Some(rest.split('|').map(str::to_string).collect())
}

/// `f.get("centroid") or f.get("point")` of a face dictionary.
pub fn centroid_or_point(f: &Value) -> Option<V> { v(&f["centroid"]).or_else(|| v(&f["point"])) }

/// The corners of a body's bounding box.
pub fn bbox_corners(body: &Value) -> Vec<V> {
    let (lo, hi) = (v(&body["bbox"]["min"]).unwrap_or_default(), v(&body["bbox"]["max"]).unwrap_or_default());
    let mut out = Vec::new();
    for x in [lo[0], hi[0]] { for y in [lo[1], hi[1]] { for z in [lo[2], hi[2]] { out.push([x, y, z]) } } }
    out
}

/// A finding with the rule's catalog source attached, as `design_rules.check` returns it (one source object per rule).
pub fn finding(mut f: Value, source: &Value) -> Value {
    if !source.is_null() { f["source"] = source.clone() }
    f
}

/// Refused commands (#417): SolidCraft is a table of answers here, `cargo test` needs no host.
#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;

    thread_local!(static REFUSED: RefCell<&'static str> = const { RefCell::new("") });

    /// A 20 mm plate with one round wall that neither its name nor a feature explains.
    pub fn answer(cmd: &str, _args: Value) -> Result<Value, PluginError> {
        if REFUSED.with(|r| *r.borrow() == cmd) { return Err(invalid(cmd, "refused")) }
        Ok(match cmd {
            "document.inspect" => json!({"bodies": [{"name": "Plate", "bbox": {"min": [0, 0, 0], "max": [20, 20, 5]}}],
                                         "timeline": [{"id": 1, "type": "ExtrudeFeature"}]}),
            "timeline.inspect" => json!({"features": [{"id": 1, "definition": {"operation": "new_body"}}]}),
            "model.threads" => json!({"threads": []}),
            "model.edges" => json!({"edges": []}),
            "model.faces" => json!({"faces": [{"name": "F1:side:0", "area": 47.1, "point": [11.5, 10, 2.5], "centroid": [10, 10, 2.5],
                                               "cylinder": {"axis": [0, 0, 1], "origin": [10, 10, 0], "radius": 1.5}}]}),
            "inspect.classify_points" => json!({"results": [{"class": "inside"}]}),
            _ => return Err(invalid(cmd, "not in the test")),
        })
    }

    fn load(refused: &'static str) -> Result<Design, PluginError> {
        REFUSED.with(|r| *r.borrow_mut() = refused);
        load_design()
    }

    #[test]
    fn missing_data_ends_the_run() {
        assert!(load("").is_ok());
        for cmd in ["model.edges", "model.threads", "timeline.inspect"] {
            let err = load(cmd).err().unwrap_or_else(|| panic!("{cmd}: a refusal was taken for empty data"));
            assert!(format!("{err:?}").contains("refused"), "{cmd}: {err:?}");
        }
    }

    #[test]
    fn a_guessed_hole_is_a_warning() {
        let status = |refused| {
            let out = crate::edge_distance::check(&load(refused).unwrap(), 1.5, false).unwrap();
            out["hole_edge_distance"]["status"].clone()
        };
        assert_eq!(status(""), "ok");
        assert_eq!(status("inspect.classify_points"), "warn");
        let design = load("inspect.classify_points").unwrap();
        for (name, rules) in [("fdm_0.4", vec![crate::min_wall_thickness::check as fn(&Design, &Profile) -> Value, crate::printability::check,
                                               crate::horizontal_hole::check, crate::heat_set_insert::check,
                                               |d, p| crate::thread_depth::check(d, p, None)]),
                              ("cnc_alu", vec![crate::hole_depth_ratio::check])] {
            let profile = load_profile(name, None).unwrap();
            for (i, rule) in rules.iter().enumerate() {
                let out = rule(&design, &profile);
                assert!(out["findings"].to_string().contains("told apart"), "{name} rule {i}: {out}");
                assert_ne!(out["status"], "ok", "{name} rule {i}");
            }
        }
        assert!(load("").unwrap().bodies[0].1.guessed.is_none());
    }
}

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
pub fn dist_to_line(p: V, origin: V, axis: V) -> f64 { off_line(sub(p, origin), unit(axis)) }
/// `dist_to_line` from a point `d` beside the origin to a line along the unit vector `a`, for loops that have it already.
pub fn off_line(d: V, a: V) -> f64 { norm(sub(d, scale(a, dot(d, a)))) }
pub fn parallel(a: V, b: V, tol: f64) -> bool { a == b || norm(cross(unit(a), unit(b))) < tol } // most pairs of holes share their axis
// Python round() takes ties to even
pub fn round4(x: f64) -> f64 { (x * 1e4).round_ties_even() / 1e4 }

/// geometry.edge_base: without the number that tells several edges between the same two faces apart ("F1:a|F1:b~2", #477).
pub fn edge_base(name: &str) -> &str {
    let stem = name.trim_end_matches(|c: char| c.is_ascii_digit());
    stem.strip_suffix('~').filter(|_| stem.len() < name.len()).unwrap_or(name)
}

/// geometry.edge_touches: an edge "<face A>|<face B>" borders a face; face names may contain "|" themselves. The number at the end of
/// one of several edges between the same two faces belongs to the edge, not to its second face (#486).
pub fn edge_touches(edge: &str, face: &str) -> bool {
    if names_face(edge, face) { return true }
    let base = edge_base(edge);
    base.len() < edge.len() && names_face(base, face)
}

fn names_face(edge: &str, face: &str) -> bool {
    edge == face
        || edge.strip_prefix(face).is_some_and(|r| r.starts_with('|'))
        || edge.strip_suffix(face).is_some_and(|r| r.ends_with('|'))
        || edge.split('|').any(|s| s == face)
}

/// The names an edge name borders, as `edge_touches` compares them: looked up instead of compared with every face.
fn touched(edge: &str) -> Vec<&str> {
    let mut out = Vec::new();
    for name in [edge, edge_base(edge)] {
        out.push(name);
        for (i, _) in name.match_indices('|') { out.extend([&name[..i], &name[i + 1..]]) }
        out.extend(name.split('|'));
    }
    out.sort_unstable();
    out.dedup();
    out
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
/// At the start of a run; `all`: it runs every rule.
pub fn reset_calls(all: bool) { CALLS.with(|c| c.set(0)); FULL.with(|f| f.set(false)); ALL.with(|a| a.set(all)) }

/// Commands given so far in this run.
pub fn calls() -> usize { CALLS.with(|c| c.get()) }

thread_local!(static FULL: std::cell::Cell<bool> = const { std::cell::Cell::new(false) });
thread_local!(static ALL: std::cell::Cell<bool> = const { std::cell::Cell::new(false) });
/// `memory_mib` of plugin.json in bytes: a run cannot ask for it.
pub const MEMORY: usize = 16 << 20;
/// Kept free for what is not asked for by itself: a finding, one answer to 256 points, the words at the end.
pub const SPARE: usize = 128 << 10;

/// Whether the memory of the run can still grow by this much. When it cannot, nothing large is begun any more and the run ends with `enough_memory`:
/// once it asks for too much, SolidCraft stops it with words that do not say what to do with the part (mechvane/mechvane#11).
pub fn room(bytes: usize) -> bool {
    #[cfg(target_arch = "wasm32")]
    let used = core::arch::wasm32::memory_size::<0>() << 16;
    #[cfg(not(target_arch = "wasm32"))]
    let used = 0;
    if used + bytes > MEMORY { FULL.with(|f| f.set(true)) }
    !FULL.with(|f| f.get())
}

/// An error once `room` had to say no: whatever was found until then is not all of it.
pub fn enough_memory() -> Result<(), PluginError> {
    if FULL.with(|f| f.get()) { Err(too_large("it needs more than the memory one plugin run may use")) } else { Ok(()) }
}

/// What a part gets that one run cannot check, and what to do instead.
pub fn too_large(why: &str) -> PluginError {
    let what = if ALL.with(|a| a.get()) { "Run the rules one by one, or check" } else { "Check" };
    PluginError::LimitExceeded(format!("this part is too large for one run: {why}. {what} a copy of the part with fewer repeats of the same feature"))
}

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

/// design_rules.CORNER_PROBE: mm beside an edge or a face, far beyond the kernel's tolerance, far below any wall.
pub const PROBE: f64 = 0.02;

/// design_rules._inside: whether each point lies in the material, 256 points to a command.
pub fn points_inside(body: &Value, points: &[V]) -> Result<Vec<bool>, PluginError> {
    let mut out = Vec::with_capacity(points.len());
    for part in points.chunks(256) {
        let res = run("inspect.classify_points", json!({"body": body, "points": part}))?;
        out.extend(res["results"].as_array().into_iter().flatten().map(|r| r["class"] == "inside"));
    }
    if out.len() == points.len() { Ok(out) } else { Err(invalid("inspect.classify_points", "answers are missing")) }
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
    let ways: Vec<V> = faces.iter().map(|f| unit(f.axis)).collect();
    for i in 0..faces.len() {
        if used[i] { continue }
        let c1 = &faces[i];
        let mut grp = vec![c1.clone()];
        used[i] = true;
        for j in i + 1..faces.len() {
            if used[j] { continue }
            let c2 = &faces[j];
            if (c1.radius - c2.radius).abs() < 0.05 && off_line(sub(c1.origin, c2.origin), ways[j]) < 0.05
                && parallel(c1.axis, c2.axis, 1e-3) {
                grp.push(c2.clone());
                used[j] = true;
            }
        }
        groups.push(grp);
    }
    groups
}

/// A surface an axis can meet, for `axis_stops`.
enum Surface { Cylinder(V, V, f64), Cone(V, V, f64), Plane(V, V) }

fn surface_of(f: &Value) -> Option<Surface> {
    if let Some(c) = cyl_of(f) { return Some(Surface::Cylinder(unit(c.axis), c.origin, c.radius)) }
    let cone = &f["cone"];
    if let (Some(a), Some(apex), Some(half)) = (v(&cone["axis"]), v(&cone["apex"]), cone["half_angle_deg"].as_f64()) {
        return Some(Surface::Cone(unit(a), apex, half.to_radians().cos().powi(2)));
    }
    Some(Surface::Plane(v(&f["plane_normal"])?, v(&f["point"])?))
}

/// geometry._axis_stops: places along a line where it may change between material and air: where it meets the faces' surfaces.
fn axis_stops(o: V, axis: V, surfaces: &[Surface]) -> Vec<f64> {
    let mut at: Vec<f64> = Vec::new();
    for s in surfaces {
        match *s {
            Surface::Cylinder(a, origin, r) => {
                let (d, m) = (sub(axis, scale(a, dot(axis, a))), sub(o, origin));
                let m = sub(m, scale(a, dot(m, a)));
                let (dd, dm) = (dot(d, d), dot(d, m));
                let disc = dm * dm - dd * (dot(m, m) - r * r);
                if dd > 1e-12 && disc >= 0.0 { at.extend([(-dm - disc.sqrt()) / dd, (-dm + disc.sqrt()) / dd]) }
            }
            Surface::Cone(a, apex, k) => {
                let m = sub(o, apex);
                let (da, ma) = (dot(axis, a), dot(m, a));
                let (qa, qb, qc) = (da * da - k, da * ma - k * dot(axis, m), ma * ma - k * dot(m, m));
                let disc = qb * qb - qa * qc;
                if disc <= -1e-9 { continue }
                let root = disc.max(0.0).sqrt(); // through the apex it is zero
                if qa.abs() > 1e-12 { at.extend([(-qb - root) / qa, (-qb + root) / qa]) } else if qb.abs() > 1e-12 { at.push(-qc / (2.0 * qb)) }
            }
            Surface::Plane(n, p) => { let na = dot(axis, n); if na.abs() > 1e-6 { at.push(dot(sub(p, o), n) / na) } }
        }
    }
    at
}

/// geometry.axial_pieces: the pieces of a group along its axis, in order: (from, to, faces by index). `ends`: the points of the edges by
/// face name. None for a face with nothing to measure.
fn axial_pieces(grp: &[Cyl], ends: &std::collections::HashMap<&str, Vec<V>>) -> Option<Vec<(f64, f64, Vec<usize>)>> {
    let (o, axis) = (grp[0].origin, unit(grp[0].axis));
    let mut spans = Vec::new();
    for (i, f) in grp.iter().enumerate() {
        let at = f.centroid.iter().chain(ends.get(f.name.as_str()).into_iter().flatten()).map(|p| dot(sub(*p, o), axis));
        let (lo, hi) = at.fold((f64::INFINITY, f64::NEG_INFINITY), |(a, b), t| (a.min(t), b.max(t)));
        if lo > hi { return None }
        spans.push((lo, hi, i));
    }
    spans.sort_by(|a, b| (a.0, a.1).partial_cmp(&(b.0, b.1)).unwrap_or(std::cmp::Ordering::Equal));
    let mut pieces: Vec<(f64, f64, Vec<usize>)> = Vec::new();
    for (lo, hi, i) in spans {
        match pieces.last_mut() {
            Some(last) if lo < last.1 + 1e-3 => { last.1 = last.1.max(hi); last.2.push(i) }
            _ => pieces.push((lo, hi, vec![i])),
        }
    }
    Some(pieces)
}

/// geometry._in_wider_bore: whether two pieces of a bore open into the same wider bore of a hole feature that crosses it: nothing but air
/// between them, no need to ask.
fn in_wider_bore(a: &[&Cyl], b: &[&Cyl], wide: &[Cyl], edges: &[Value]) -> bool {
    let c = a[0];
    wide.iter().any(|o| {
        if parallel(c.axis, o.axis, 1e-3) || dot(sub(o.origin, c.origin), unit(cross(c.axis, o.axis))).abs() + c.radius >= o.radius - 1e-3 { return false }
        let beside: Vec<&str> = edges.iter().map(|e| edge_base(e["name"].as_str().unwrap_or(""))).filter(|n| edge_touches(n, &o.name)).collect();
        [a, b].iter().all(|piece| beside.iter().any(|n| piece.iter().any(|x| edge_touches(n, &x.name))))
    })
}

/// geometry.split_at_material (#496): the groups cut where the material lies all around between two pieces: blind holes drilled towards
/// each other are two holes. When SolidCraft refuses to look, nothing is cut and the reason is returned.
fn split_at_material(body: &str, groups: Vec<Vec<Cyl>>, faces: &[Value], edges: &[Value]) -> (Vec<Vec<Cyl>>, Option<String>) {
    let many = |grp: &[Cyl]| grp.len() > 1 && !grp.iter().any(|f| is_blend(&f.name) || f.name.contains(":bend."));
    let mut ends: std::collections::HashMap<&str, Vec<V>> = groups.iter().filter(|g| many(g)).flatten().map(|f| (f.name.as_str(), Vec::new())).collect();
    if ends.is_empty() { return (groups, None) }
    for e in edges {
        for name in touched(edge_base(e["name"].as_str().unwrap_or(""))) {
            if let Some(at) = ends.get_mut(name) { at.extend(["start", "mid", "end"].iter().filter_map(|k| v(&e[*k]))) }
        }
    }
    let parts: Vec<Vec<(f64, f64, Vec<usize>)>> = groups.iter()
        .map(|grp| if many(grp) { axial_pieces(grp, &ends).unwrap_or_default() } else { Vec::new() }).collect();
    if parts.iter().all(|p| p.len() < 2) { return (groups, None) }
    let wide: Vec<Cyl> = faces.iter().filter(|f| f["name"].as_str().is_some_and(|n| n.contains(":bore:"))).filter_map(cyl_of).collect();
    let surfaces: Vec<Surface> = faces.iter().filter_map(surface_of).collect();
    let steps = if surfaces.len() == faces.len() { 1 } else { 8 }; // surfaces not solved here are searched in even steps
    let mut gaps: Vec<(usize, usize, [V; 4])> = Vec::new(); // group, piece before the gap, points just inside the wall
    for (gi, (grp, pieces)) in groups.iter().zip(&parts).enumerate() {
        let (o, axis, r) = (grp[0].origin, unit(grp[0].axis), 0.99 * grp[0].radius);
        let u = unit(cross(axis, if axis[0].abs() < 0.7 { [1.0, 0.0, 0.0] } else { [0.0, 1.0, 0.0] }));
        let ring = [scale(u, r), scale(cross(axis, u), r), scale(u, -r), scale(cross(axis, u), -r)];
        let mut everywhere: Option<Vec<f64>> = None;
        for (k, w) in pieces.windows(2).enumerate() {
            let [a, b] = [&w[0].2, &w[1].2].map(|p| p.iter().map(|i| &grp[*i]).collect::<Vec<_>>());
            if in_wider_bore(&a, &b, &wide, edges) { continue }
            let everywhere = everywhere.get_or_insert_with(|| std::iter::once([0.0; 3]).chain(ring).flat_map(|d| axis_stops(add(o, d), axis, &surfaces)).collect());
            let (lo, hi) = (w[0].1, w[1].0);
            let mut stops: Vec<f64> = (0..=steps).map(|i| lo + (hi - lo) * i as f64 / steps as f64).chain(everywhere.iter().copied().filter(|t| lo < *t && *t < hi)).collect();
            stops.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
            for s in stops.windows(2).filter(|s| s[1] - s[0] > 1e-6) {
                let c = add(o, scale(axis, (s[0] + s[1]) / 2.0));
                gaps.push((gi, k, ring.map(|d| add(c, d))));
            }
        }
    }
    if gaps.is_empty() { return (groups, None) }
    // first one point per place, the others only where that one is in the material: a run has a budget of them
    let first: Vec<V> = gaps.iter().map(|x| x.2[0]).collect();
    let asked = crate::hole_distances::classes(body, &first).and_then(|there| {
        let mut there = there.iter();
        gaps.retain(|_| there.next().is_some_and(|c| c == "inside"));
        let rest: Vec<V> = gaps.iter().flat_map(|x| x.2[1..].to_vec()).collect();
        crate::hole_distances::classes(body, &rest)
    });
    let rest = match asked { Ok(rest) => rest, Err(e) => return (groups, Some(reason(&e))) };
    let walls: Vec<(usize, usize)> = gaps.iter().zip(rest.chunks(3)).filter(|(_, c)| c.iter().all(|x| x == "inside")).map(|(x, _)| (x.0, x.1)).collect();
    let mut out = Vec::new();
    for (gi, (grp, pieces)) in groups.into_iter().zip(&parts).enumerate() {
        if !walls.iter().any(|w| w.0 == gi) { out.push(grp); continue }
        let mut split: Vec<Vec<usize>> = vec![Vec::new()];
        for (k, (_, _, faces)) in pieces.iter().enumerate() {
            if let Some(last) = split.last_mut() { last.extend(faces) }
            if walls.contains(&(gi, k)) { split.push(Vec::new()) }
        }
        for one in &mut split { one.sort_unstable() } // as SolidCraft lists the faces, not along the axis
        split.sort();
        out.extend(split.into_iter().map(|one| one.into_iter().map(|i| grp[i].clone()).collect()));
    }
    (out, None)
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

/// geometry._thread_in_group: whether an internal thread is cut into this cylinder. The outside of a shaft with a thread in its end
/// shares the axis (#476), so the drill radius and the stretch along the axis must be the cylinder's too.
fn thread_in_group(th: &Value, grp: &[Cyl], body: &str) -> bool {
    let c = &grp[0];
    let axis = unit(c.axis);
    if th["internal"].as_bool() != Some(true) || th["body"].as_str().is_some_and(|b| b != body) { return false }
    let Some(ap) = v(&th["axis_point"]) else { return false };
    let th_axis = v(&th["axis"]);
    if dist_to_line(ap, c.origin, axis) >= 0.05 || th_axis.is_some_and(|a| !parallel(a, axis, 1e-3))
        || (th["radius"].as_f64().unwrap_or(c.radius) - c.radius).abs() >= 0.05 { return false }
    let (Some(ta), Some(cen)) = (th_axis, group_centroid(grp)) else { return true };
    let at = |k: &str| dot(add(ap, scale(unit(ta), th[k].as_f64().unwrap_or(0.0))), axis);
    let (a, b, mid, half) = (at("start"), at("end"), dot(cen, axis), group_length(grp) / 2.0);
    a.max(b).min(mid + half) - a.min(b).max(mid - half) > -0.05
}

/// geometry.classify_hole_groups with keep_open=True and probe=False (see the header comment).
pub fn classify(body: &str, groups: &[Vec<Cyl>], timeline: &Map<String, Value>, threads: &[Value], bmin: V, bmax: V)
             -> (Vec<bool>, Option<String>) {
    let mut is_hole = vec![false; groups.len()];
    let mut guessed = None; // why SolidCraft could not say on which side the material is
    let mut ambiguous = Vec::new();
    let on_axis: Vec<(V, &Value)> = threads.iter().filter_map(|th| Some((v(&th["axis_point"])?, th))).collect();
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
        if on_axis.iter().any(|(p, th)| dist_to_line(*p, p0, axis) < 0.05 && thread_in_group(th, grp, body)) { is_hole[idx] = true; continue }
        if let (Some(n), Some(pt)) = (grp[0].normal, grp[0].point.or(grp[0].centroid)) {
            let p_axis = add(p0, scale(axis, dot(sub(pt, p0), axis)));
            let s = dot(n, sub(pt, p_axis));
            if s < -1e-4 { is_hole[idx] = true; continue }
            if s > 1e-4 { continue }
        }
        // a cut leaves holes and pins alike: the side of the material decides
        ambiguous.push((idx, op.to_string()));
    }
    // Probe: the points just outside and just inside the cylinder wall, close to it (a sleeve can be thin), in material or not. SolidCraft's point of the face can lie far inside a
    // long bore at an angle: only its direction counts (#566)
    let mut probes: Vec<(usize, V)> = Vec::new();
    for (idx, _) in &ambiguous {
        let c = &groups[*idx][0];
        let Some(pt) = c.point else { continue };
        let (axis, p0) = (unit(c.axis), c.origin);
        let p_axis = add(p0, scale(axis, dot(sub(pt, p0), axis)));
        let rad = sub(pt, p_axis);
        let d_rad = norm(rad);
        if d_rad < 1e-4 { continue }
        let delta = (0.01 * c.radius).min(0.02);
        for r in [c.radius + delta, c.radius - delta] { probes.push((*idx, add(p_axis, scale(rad, r / d_rad)))) }
    }
    let mut handled = vec![false; groups.len()];
    for chunk in probes.chunks(256) {
        let pts: Vec<V> = chunk.iter().map(|(_, p)| *p).collect();
        let res = match run("inspect.classify_points", json!({"body": body, "points": pts})) {
            Ok(res) => res,
            Err(e) => { guessed.get_or_insert(reason(&e)); continue }
        };
        let results = res["results"].as_array().cloned().unwrap_or_default();
        for (pair, r) in chunk.chunks(2).zip(results.chunks(2)) {
            let class = |k: usize| r.get(k).and_then(|x| x["class"].as_str());
            // no material on either side says nothing
            match (class(0), class(1)) {
                (Some("inside"), _) => { is_hole[pair[0].0] = true; handled[pair[0].0] = true }
                (Some("outside"), Some("inside" | "on")) => { is_hole[pair[0].0] = false; handled[pair[0].0] = true }
                _ => { guessed.get_or_insert("no material found on either side of a round face".to_string()); }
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
    /// external cylinders and open rounds: `group_arcs`
    pub arcs: Option<Vec<(V, f64)>>,
    /// the timeline entry of the feature that made it (`{}` when unknown)
    pub feature: Value,
    /// `_extract_holes` "is_blind": the feature left an end cap face (the floor of a counterbore or countersink does not count)
    pub is_blind: bool,
    /// the internal thread (`model.threads` entry) matched to the hole
    pub thread: Option<Value>,
    /// the pick points of its faces
    pub points: Vec<V>,
    /// a narrower hole on the same axis goes on from its end (#476)
    pub stepped: bool,
    /// a step with the diameters of a bolt's clearance hole and its head recess: counts like a counterbore (#476)
    pub head_recess: bool,
    /// only the countersink is left of the hole: the diameter at the cone's narrow end (#476)
    pub narrow: Option<f64>,
    /// the bore's own diameter could not be read (an expression): that of the narrow end, at least as wide, stands in for it
    pub unread: bool,
    /// only the countersink is left of the hole: height of the tip along the axis, radius per mm from there, lowest and highest height (#488)
    pub cone: Option<[f64; 4]>,
    /// the countersinks this hole is the bore of, as holes that are all countersink: only the wall beside them counts, for the bore (#510)
    pub csink: Vec<Hole>,
}

impl Hole {
    pub fn diameter(&self) -> f64 { 2.0 * self.radius }
    /// geometry.radius_at: radius at the height t (point times axis).
    pub fn radius_at(&self, t: f64) -> f64 { self.cone.map_or(self.radius, |[tip, per_mm, _, _]| (t - tip).abs() * per_mm) }
    /// geometry.widest_radius: the largest radius between two heights, within the hole.
    pub fn widest(&self, lo: f64, hi: f64) -> f64 {
        self.cone.map_or(self.radius, |[_, _, a, b]| self.radius_at(lo.max(a).min(b)).max(self.radius_at(hi.max(a).min(b))))
    }
    /// A counterbore is a recess for the bolt head, not a hole of its own.
    pub fn has_cbore(&self) -> bool { self.head_recess || self.faces.iter().any(|f| f.contains(":cbore:")) }
}

/// An internal thread of `model.threads` as a stretch of its axis, read once: every hole is compared with all of them.
pub struct ThreadLine { pub index: usize, pub point: V, pub axis: Option<V>, pub start: f64, pub end: f64 }

pub fn thread_lines(threads: &[Value]) -> Vec<ThreadLine> {
    threads.iter().enumerate().filter(|(_, th)| th["internal"].as_bool() == Some(true)).filter_map(|(index, th)| Some(ThreadLine {
        index, point: v(&th["axis_point"])?, axis: v(&th["axis"]), start: th["start"].as_f64().unwrap_or(0.0), end: th["end"].as_f64().unwrap_or(0.0),
    })).collect()
}

/// The thread match of `_extract_holes`: internal threads on the hole's axis with an axial overlap; each thread goes to at most
/// one hole, the highest overlap first (then the thread nearest the hole's centre).
fn match_threads(holes: &mut [Hole], threads: &[Value]) {
    let mut cands: Vec<(f64, f64, usize, usize)> = Vec::new();
    let lines = thread_lines(threads);
    for (hi, h) in holes.iter().enumerate() {
        let c_proj = dot(h.center, h.axis);
        let (h_min, h_max) = (c_proj - h.length / 2.0, c_proj + h.length / 2.0);
        for &ThreadLine { index: ti, point: ap, axis: th_axis, start, end } in &lines {
            if dist_to_line(ap, h.center, h.axis) >= 0.05 || th_axis.is_some_and(|a| !parallel(a, h.axis, 1e-3)) { continue }
            let t_axis = th_axis.map(unit).unwrap_or(h.axis);
            let at = |t: f64| add(ap, scale(t_axis, t));
            let (a, b) = (dot(at(start), h.axis), dot(at(end), h.axis));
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

/// A face that is no cylinder and so can be the floor of a hole, read once for all holes.
#[derive(Clone, Copy)]
struct Floor<'a> { name: &'a str, point: Option<V>, cone: bool }

/// The blind-hole test of `_extract_holes`: a hole feature with a `depth` (and no `to`) is blind when it has an end cap face
/// (not the floor of a counterbore or countersink); any other feature is blind when it has a non-cylindrical face.
/// Sheet metal bends (`:bend.inner:`) are no holes, see geometry.is_bend_face; a profile hole of a plate is no blind hole, see geometry.has_floor (#391).
fn blind_hole(floors: &[Floor], fid: Option<i64>, feature: &Value, center: V, axis: V, radius: f64, length: f64) -> bool {
    let prefix = fid.map(|id| format!("F{id}:"));
    let own = |f: &Floor| prefix.as_ref().is_some_and(|p| f.name.starts_with(p));
    if feature["type"].as_str() == Some("HoleFeature") {
        let defn = &feature["definition"];
        if defn.get("depth").is_some() && defn.get("to").is_none() {
            return floors.iter().any(|f| own(f) && !f.name.contains(":cbore:") && !f.name.contains(":csink:"));
        }
        false
    } else {
        floors.iter().any(|f| {
            // on the face; the centroid of a plate around a central hole lies in the hole
            let Some(p) = f.point else { return false };
            let v = sub(p, center);
            let t = dot(v, axis);
            let radial = sub(v, scale(axis, t));
            dot(radial, radial).sqrt() < radius - 1e-3 && (t.abs() <= length / 2.0 + 0.05 || own(f))
        })
    }
}

/// design_rules._mark_steps: steps of a hole made of separate cuts or read from a STEP file (#476). A thread, an insert, a dowel or a
/// bearing seat above a narrower bore is no head recess.
fn mark_steps(holes: &mut [Hole]) {
    for i in 0..holes.len() {
        for k in 0..holes.len() {
            let (h, o) = (&holes[i], &holes[k]);
            if o.radius >= h.radius - 0.05 || dist_to_line(o.center, h.center, h.axis) >= 0.05 || !parallel(h.axis, o.axis, 1e-3)
                || (dot(sub(o.center, h.center), h.axis).abs() - (h.length + o.length) / 2.0).abs() >= 0.05 { continue }
            let recess = h.thread.is_none() && !truthy(&h.feature["definition"]["thread"]) && o.thread.is_none()
                && !crate::heat_set_insert::name_marks_insert(h.feature["name"].as_str().unwrap_or(""))
                && crate::thread_depth::is_head_recess(o.diameter(), h.diameter(), h.length);
            holes[i].stepped = true;
            holes[i].head_recess |= recess;
        }
    }
}

/// design_rules._bare_countersinks: hole features whose countersink is as deep as the material or deeper (#476), as holes of the
/// diameter their feature names (one that `eval_length` cannot read: that of the cone's narrow end, marked `unread`).
/// A countersink whose bore is there goes to the bore as `csink` (#510).
fn bare_countersinks(faces: &[Value], floors: &[Floor], ends_of: &dyn Fn(&str) -> Vec<V>, holes: &mut [Hole], timeline: &Map<String, Value>) -> Vec<Hole> {
    let mut out: Vec<Hole> = Vec::new();
    let others: Vec<Floor> = floors.iter().filter(|x| !x.cone).copied().collect();
    for f in faces {
        let (cone, name) = (&f["cone"], f["name"].as_str().unwrap_or_default());
        let (Some(axis), Some(apex), Some(angle)) = (v(&cone["axis"]).map(unit), v(&cone["apex"]), cone["half_angle_deg"].as_f64()) else { continue };
        let fid = feature_id(name);
        let Some(feature) = fid.and_then(|id| timeline.get(&id.to_string())) else { continue };
        if !name.contains(":csink:side") || feature["type"] != "HoleFeature" { continue }
        let ts: Vec<f64> = ends_of(name).iter().map(|p| dot(*p, axis)).collect();
        if ts.is_empty() { continue }
        let (lo, hi) = (ts.iter().copied().fold(f64::INFINITY, f64::min), ts.iter().copied().fold(f64::NEG_INFINITY, f64::max));
        let tip = dot(apex, axis);
        let end = if (lo - tip).abs() < (hi - tip).abs() { lo } else { hi }; // the narrow end
        let narrow = 2.0 * (end - tip).abs() * angle.to_radians().tan();
        // its bore is there (or the cone's other piece); a wider hole is a pocket the cone ends in
        let bore_of = |h: &Hole| h.diameter() <= narrow + 0.05 && dist_to_line(h.center, apex, axis) < 0.05 && parallel(h.axis, axis, 1e-3)
            && (dot(h.center, axis) - end).abs() <= h.length / 2.0 + 0.05;
        if let Some(bore) = holes.iter_mut().find(|h| bore_of(h)) {
            let (slope, middle) = (angle.to_radians().tan(), |lo: f64, hi: f64| add(apex, scale(axis, (lo + hi) / 2.0 - tip)));
            if let Some((k, [_, _, a, b])) = bore.csink.iter_mut().find_map(|k| k.cone.filter(|c| (c[0] - tip).abs() < 1e-3).map(|c| (k, c))) { // the cone's other piece
                let (lo, hi) = (lo.min(a), hi.max(b));
                k.faces.push(name.to_string());
                (k.center, k.length, k.cone) = (middle(lo, hi), hi - lo, Some([tip, slope, lo, hi]));
            } else {
                let k = Hole {
                    faces: vec![name.to_string()], point: bore.point.clone(), radius: bore.radius, axis, origin: apex, center: middle(lo, hi), length: hi - lo,
                    closed_side: None, arcs: None, feature: bore.feature.clone(), is_blind: bore.is_blind, thread: None, points: Vec::new(), stepped: false,
                    head_recess: false, narrow: None, unread: bore.unread, cone: Some([tip, slope, lo, hi]), csink: Vec::new(),
                };
                bore.csink.push(k);
            }
            continue
        }
        if out.iter().any(bore_of) { continue }
        let read = Some(eval_length(&feature["definition"]["diameter"], 0.0)).filter(|d| *d != 0.0);
        let d = read.unwrap_or(narrow);
        let center = add(apex, scale(axis, (lo + hi) / 2.0 - tip));
        out.push(Hole {
            faces: vec![name.to_string()], point: v(&f["point"]).map_or(json!(center), |p| json!(p)), radius: d / 2.0, axis, origin: apex, center,
            length: hi - lo, closed_side: None, arcs: None, feature: feature.clone(),
            is_blind: blind_hole(&others, fid, &Value::Null, center, axis, d / 2.0, hi - lo),
            thread: None, points: Vec::new(), stepped: false, head_recess: false, narrow: Some(narrow), unread: read.is_none(),
            cone: Some([tip, angle.to_radians().tan(), lo, hi]), csink: Vec::new(),
        });
    }
    out
}

/// The points of an edge, read from its JSON once: every hole looks at many of them (mechvane/mechvane#11).
#[derive(Clone, Copy)]
pub struct Ends { pub start: Option<V>, pub mid: Option<V>, pub end: Option<V> }

impl Ends {
    fn of(e: &Value) -> Ends { Ends { start: v(&e["start"]), mid: v(&e["mid"]), end: v(&e["end"]) } }
    /// Start and end, where the edge has both.
    pub fn both(&self) -> Option<(V, V)> { self.start.zip(self.end) }
}

/// The faces of one name and the edges that border them, by index.
#[derive(Default)]
struct Touching { faces: Vec<usize>, edges: Vec<usize> }

/// An edge by index and, for each of the names it is made of, the `planes` of that name and those of the name without its number.
/// `middle`, `half`: a ball around the straight line between its ends, endless where it has none.
pub struct FlatEdge { pub edge: usize, pub names: Vec<[Vec<usize>; 2]>, pub middle: V, pub half: f64 }

/// What touches a side of the bounding box (`hole_distances::box_side_beside`): outer rounds and faces by index, and their ranges along each axis
/// asked for (None: asked for once, and the first ranges were enough).
pub struct BoxSide { pub rounds: Vec<usize>, pub faces: Vec<usize>, pub along: Vec<(V, Option<Vec<(f64, f64)>>)> }

pub struct Extracted {
    pub faces: Vec<Value>,
    pub edges: Vec<Value>,
    /// the points of `edges`, by the same index
    pub ends: Vec<Ends>,
    /// the largest coordinate of `ends`
    pub size: f64,
    /// by direction of the box (0 to 2) and whether it is its upper side
    pub box_sides: std::cell::RefCell<std::collections::HashMap<(usize, bool), BoxSide>>,
    /// face name -> its `edges` by index: looking them up by name per hole and face used up the run limit at 100 holes (#477)
    touching: std::collections::HashMap<String, Touching>,
    /// the faces each edge borders, by index
    pub beside: Vec<Vec<usize>>,
    /// the edges that border two flat faces, for `hole_distances::sharp_edges`
    sharp: std::cell::OnceCell<Vec<FlatEdge>>,
    /// the flat and the conical faces, by index
    leaning: std::cell::OnceCell<Vec<usize>>,
    /// a ball around the outline of each of `planes` (`hole_distances::outline`)
    outlines: std::cell::OnceCell<Vec<crate::hole_distances::Outline>>,
    /// the names of the holes' faces (without open rounds)
    hole_faces: std::cell::OnceCell<std::collections::HashSet<String>>,
    /// range of each face along x, y and z (`hole_distances::reach`), measured once
    pub spans: std::cell::OnceCell<Vec<[Option<(f64, f64)>; 3]>>,
    pub holes: Vec<Hole>,
    pub open_rounds: Vec<Hole>,
    pub ext: Vec<Hole>,
    pub debug: Vec<Value>,
    /// Set when `inspect.classify_points` failed: holes and pins were told apart by the geometry alone (#417).
    pub guessed: Option<String>,
    /// Set when it was refused to `split_at_material`: holes drilled towards each other may count as one (#496).
    pub unsplit: Option<String>,
    /// the lines of each face's edges (start to middle to end), read once
    lines: std::cell::OnceCell<Vec<Vec<(V, V)>>>,
    /// the flat faces: index, normal, point, read once
    planes: std::cell::OnceCell<Vec<(usize, V, V)>>,
    /// the conical faces, read once
    cones: std::cell::OnceCell<Vec<Option<crate::hole_distances::Cone>>>,
    /// `hole_distances::distances`, asked for once and read by two rules.
    pub dists: std::cell::OnceCell<(Vec<crate::hole_distances::Distances>, Option<String>)>,
    /// `min_wall_thickness::flat_to_cylinder_walls`, asked for once: the walls for the rule, the notes for `not_checked`.
    pub flat_walls: std::cell::OnceCell<Result<crate::min_wall_thickness::FlatWalls, String>>,
    /// `undercut::curved`, asked for once: findings and notes.
    pub curved_undercuts: std::cell::OnceCell<(Vec<Value>, Vec<Value>)>,
}

impl Extracted {
    pub fn lines(&self) -> &[Vec<(V, V)>] {
        self.lines.get_or_init(|| self.faces.iter().map(|f| {
            let mut out = Vec::new();
            for e in self.ends_of(f["name"].as_str().unwrap_or_default()) {
                let Some((a, b)) = e.both() else { continue };
                match e.mid { Some(m) => out.extend([(a, m), (m, b)]), None => out.push((a, b)) }
            }
            out
        }).collect())
    }
    pub fn planes(&self) -> &[(usize, V, V)] {
        self.planes.get_or_init(|| self.faces.iter().enumerate().filter_map(|(i, f)| Some((i, v(&f["plane_normal"])?, v(&f["point"])?))).collect())
    }
    pub fn cones(&self) -> &[Option<crate::hole_distances::Cone>] { 
        self.cones.get_or_init(|| self.faces.iter().zip(self.lines()).map(|(f, lines)| crate::hole_distances::cone_of(f).map(|mut k| {
            // its radius grows evenly along the axis: largest at one of its edges' points
            let reach = |p: &V| crate::hole_distances::cone_radius(&k, k.axis, dot(*p, k.axis));
            if !lines.is_empty() { k.widest = lines.iter().flat_map(|(a, b)| [a, b]).map(reach).fold(0.0, f64::max) }
            k
        })).collect())
    }
    /// The flat and the conical faces, by index: a side that leans is one of them.
    pub fn leaning(&self) -> &[usize] {
        self.leaning.get_or_init(|| {
            let mut out: Vec<usize> = self.planes().iter().map(|x| x.0).chain(self.cones().iter().enumerate().filter(|x| x.1.is_some()).map(|x| x.0)).collect();
            out.sort_unstable();
            out.dedup();
            out
        })
    }
    pub fn outlines(&self) -> &[crate::hole_distances::Outline] {
        self.outlines.get_or_init(|| self.planes().iter().map(|(i, n, p)| crate::hole_distances::outline(self, *i, *n, *p)).collect())
    }
    /// The edges that can have a flat face on both sides.
    pub fn flat_edges(&self) -> &[FlatEdge] {
        self.sharp.get_or_init(|| {
            let mut named: std::collections::HashMap<&str, Vec<usize>> = Default::default();
            for (k, (i, _, _)) in self.planes().iter().enumerate() {
                if let Some(n) = self.faces[*i]["name"].as_str() { named.entry(n).or_default().push(k) }
            }
            let of = |n: &str| named.get(n).cloned().unwrap_or_default();
            self.edges.iter().enumerate().filter_map(|(edge, e)| {
                let names: Vec<[Vec<usize>; 2]> = e["name"].as_str().unwrap_or("").split('|').map(|n| [of(n), of(edge_base(n))])
                    .filter(|x| x.iter().any(|k| !k.is_empty())).collect();
                let (middle, half) = self.ends[edge].both().map_or(([0.0; 3], f64::INFINITY), |(a, b)| (scale(add(a, b), 0.5), norm(sub(b, a)) / 2.0 + 1e-6));
                (names.len() > 1).then_some(FlatEdge { edge, names, middle, half })
            }).collect()
        })
    }
    /// Whether a face of this name belongs to a hole (an open round is none).
    pub fn is_hole_face(&self, name: &str) -> bool {
        self.hole_faces.get_or_init(|| self.holes.iter().flat_map(|h| h.faces.iter().cloned()).collect()).contains(name)
    }
    /// The edges of several faces by index, each once, in the order of `edges`.
    pub fn edge_ids(&self, faces: &[String]) -> Vec<usize> {
        let mut out: Vec<usize> = faces.iter().filter_map(|f| self.touching.get(f)).flat_map(|t| t.edges.iter().copied()).collect();
        out.sort_unstable();
        out.dedup();
        out
    }
    /// Holes, open rounds and the countersinks of the holes, in that order (#510).
    pub fn rounds(&self) -> impl Iterator<Item = &Hole> { self.holes.iter().chain(&self.open_rounds).chain(self.holes.iter().flat_map(|h| &h.csink)) }
    /// The edges of a face, in the order of `edges`.
    pub fn edges_of(&self, face: &str) -> impl Iterator<Item = &Value> {
        self.touching.get(face).into_iter().flat_map(|t| &t.edges).map(|i| &self.edges[*i])
    }
    /// The points of a face's edges, in the same order.
    pub fn ends_of(&self, face: &str) -> impl Iterator<Item = &Ends> {
        self.touching.get(face).into_iter().flat_map(|t| &t.edges).map(|i| &self.ends[*i])
    }
}

impl Extracted {
    /// The warning the rules that read every hole start with then: a hole taken for a pin is not measured, so they must not pass.
    pub fn guess_finding(&self, rule: &str, body: &Value) -> Option<Value> {
        self.guessed.as_ref().map(|why| json!({
            "rule": rule, "status": "warn", "location": {"body": body["name"]},
            "message": format!("Holes and pins could not be told apart for certain: {why}"), "value": null, "threshold": null,
        }))
    }

    /// The warning of the rules that compare a depth: two blind holes counted as one would be deep enough.
    pub fn unsplit_finding(&self, rule: &str, body: &Value) -> Option<Value> {
        self.unsplit.as_ref().map(|why| json!({
            "rule": rule, "status": "warn", "location": {"body": body["name"]},
            "message": format!("Holes drilled towards each other may count as one deep hole: {why}"), "value": null, "threshold": null,
        }))
    }
}

/// geometry.planar_face_normal (#518): unoriented unit plane normal and probe step for a face whose edges are all
/// straight and coplanar, or None when any edge is curved, degenerate, or out of plane (or the face's own point/centroid is).
fn planar_face_normal(face: &Value, edges: &[Value]) -> Option<(V, f64)> {
    let name = face["name"].as_str()?;
    let f_edges: Vec<&Value> = edges.iter().filter(|e| edge_touches(e["name"].as_str().unwrap_or(""), name)).collect();
    if f_edges.len() < 3 { return None }
    let mut dirs: Vec<(V, f64)> = Vec::with_capacity(f_edges.len());
    let mut pts: Vec<V> = Vec::with_capacity(f_edges.len() * 3 + 2);
    let mut min_chord = f64::INFINITY;
    for e in f_edges {
        let (Some(s), Some(t)) = (v(&e["start"]), v(&e["end"])) else { return None };
        let d = sub(t, s);
        let chord = norm(d);
        if chord < 1e-6 { return None }
        let tol = 1e-4_f64.max(1e-5 * chord);
        let length = e["length"].as_f64();
        let mid = v(&e["mid"]);
        if length.is_none() && mid.is_none() { return None }
        if let Some(len) = length {
            if len < 1e-6 || (len - chord).abs() > tol { return None }
        }
        if let Some(m) = mid {
            if dist_to_line(m, s, d) > tol { return None }
            let along = dot(sub(m, s), scale(d, 1.0 / chord));
            if along < -tol || along > chord + tol { return None }
            pts.push(m);
        }
        dirs.push((d, chord));
        pts.push(s);
        pts.push(t);
        min_chord = min_chord.min(chord);
    }
    let (mut best, mut best_norm) = (None, 0.0_f64);
    for i in 0..dirs.len() {
        let (di, li) = dirs[i];
        for &(dj, lj) in &dirs[i + 1..] {
            let c = cross(di, dj);
            let cn = norm(c);
            // nearly parallel pairs drop out before the choice: two long sides of a narrow chamfer would beat its short edge
            if cn > best_norm && cn / (li * lj) > 1e-3 {
                best_norm = cn;
                best = Some(c);
            }
        }
    }
    let best = best.filter(|_| best_norm > 1e-9)?;
    let n = unit(best);
    let p0 = v(&face["point"]).unwrap_or(pts[0]);
    for k in ["point", "centroid"] {
        if let Some(p) = v(&face[k]) { pts.push(p) }
    }
    if pts.iter().any(|&p| dot(sub(p, p0), n).abs() > 1e-3) { return None }
    let eps = (0.1 * min_chord).min(0.01).max(1e-4);
    Some((n, eps))
}

/// geometry.fill_plane_normals (#518): fill in `plane_normal` on planar `surface_type == "other"` faces where
/// SolidCraft (>= 0.72) leaves it null; outward sign verified via `inspect.classify_points` on offset points.
fn fill_plane_normals(body: &str, faces: &mut [Value], edges: &[Value]) {
    let mut cands: Vec<(usize, V, V, f64)> = Vec::new();
    for (idx, f) in faces.iter().enumerate() {
        if v(&f["plane_normal"]).is_some() || f["surface_type"].as_str() != Some("other")
            || truthy(&f["cylinder"]) || truthy(&f["cone"]) || truthy(&f["sphere"]) || truthy(&f["torus"]) {
            continue;
        }
        let Some(pt) = v(&f["point"]).or_else(|| v(&f["centroid"])) else { continue };
        if let Some((n, eps)) = planar_face_normal(f, edges) {
            cands.push((idx, pt, n, eps));
        }
    }
    if cands.is_empty() { return }
    let points: Vec<V> = cands.iter().flat_map(|&(_, pt, n, eps)| [add(pt, scale(n, eps)), sub(pt, scale(n, eps))]).collect();
    let Ok(cls) = crate::hole_distances::classes(body, &points) else { return };
    for (i, &(idx, _, n, _)) in cands.iter().enumerate() {
        let normal = match (cls[2 * i].as_str(), cls[2 * i + 1].as_str()) {
            ("outside", "inside") => Some(n),
            ("inside", "outside") => Some(scale(n, -1.0)),
            _ => None,
        };
        if let Some(n) = normal { faces[idx]["plane_normal"] = json!(n) }
    }
}

/// design_rules._extract_holes: group the cylindrical faces per feature, classify the groups, split them into holes,
/// open rounds and external cylinders.
fn extract_holes(body: &Value, mut faces: Vec<Value>, edges: Vec<Value>, timeline: &Map<String, Value>, threads: &[Value]) -> Extracted {
    let name = body["name"].as_str().unwrap_or_default();
    let (bmin, bmax) = (v(&body["bbox"]["min"]).unwrap_or_default(), v(&body["bbox"]["max"]).unwrap_or_default());
    fill_plane_normals(name, &mut faces, &edges);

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
    // a blind hole and its copy from the other side share the axis: two holes, not one twice as deep (#496)
    let (groups, unsplit) = split_at_material(name, groups, &faces, &edges);
    let (is_hole, guessed) = classify(name, &groups, timeline, threads, bmin, bmax);

    let floors: Vec<Floor> = faces.iter().filter(|f| !truthy(&f["cylinder"]))
        .map(|f| Floor { name: f["name"].as_str().unwrap_or(""), point: v(&f["point"]), cone: truthy(&f["cone"]) }).collect();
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
        let is_blind = hole && blind_hole(&floors, fid, &feature, center, axis, c.radius, group_length(grp));
        let round = Hole {
            faces: grp.iter().map(|f| f.name.clone()).collect(),
            point: if hole { rep(c.point) } else { rep(c.point.or(c.centroid)) },
            radius: c.radius,
            axis,
            origin: c.origin,
            center,
            length: group_length(grp),
            closed_side,
            arcs: if hole && closed_side.is_none() { None } else { group_arcs(grp) },
            feature,
            is_blind,
            thread: None,
            points: grp.iter().filter_map(|f| f.point).collect(),
            stepped: false,
            head_recess: false,
            narrow: None,
            unread: false,
            cone: None,
            csink: Vec::new(),
        };
        debug.push(json!({"faces": round.faces, "hole": hole, "closed_side": closed_side, "center": center}));
        if !hole { ext.push(round) } else if closed_side.is_some() { open_rounds.push(round) } else { holes.push(round) }
    }
    match_threads(&mut holes, threads);
    mark_steps(&mut holes);
    let mut touching: std::collections::HashMap<String, Touching> = Default::default();
    for (i, f) in faces.iter().enumerate() {
        if let Some(n) = f["name"].as_str() { touching.entry(n.to_string()).or_default().faces.push(i) }
    }
    let mut beside: Vec<Vec<usize>> = Vec::with_capacity(edges.len());
    for (i, e) in edges.iter().enumerate() {
        let mut two = Vec::new();
        for name in touched(e["name"].as_str().unwrap_or("")) {
            if let Some(of) = touching.get_mut(name) {
                of.edges.push(i);
                two.extend(&of.faces);
            }
        }
        two.sort_unstable();
        two.dedup();
        beside.push(two);
    }
    let ends: Vec<Ends> = edges.iter().map(Ends::of).collect();
    let ends_of = |name: &str| touching.get(name).into_iter().flat_map(|t| &t.edges).flat_map(|i| [ends[*i].start, ends[*i].end]).flatten().collect();
    let bare = bare_countersinks(&faces, &floors, &ends_of, &mut holes, timeline);
    holes.extend(bare);
    let size = ends.iter().flat_map(|e| [e.start, e.mid, e.end]).flatten().flatten().fold(0.0, |m: f64, x| m.max(x.abs()));
    Extracted { faces, edges, ends, size, beside, sharp: Default::default(), leaning: Default::default(), outlines: Default::default(), hole_faces: Default::default(), box_sides: Default::default(), touching, spans: Default::default(), holes, open_rounds, ext, debug, guessed, unsplit, dists: Default::default(), flat_walls: Default::default(), curved_undercuts: Default::default(),
                lines: Default::default(), planes: Default::default(), cones: Default::default() }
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
    let list = |cmd: &str, key: &str, body: &Value| Ok(match run(cmd, json!({"body": body["name"]}))?[key].take() { Value::Array(list) => list, _ => Vec::new() });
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

/// Rule -> the key of its threshold, for the rules a material can change (design_rules.MATERIAL_THRESHOLDS).
const MATERIAL_THRESHOLDS: [(&str, &str); 2] = [("hole_edge_distance", "hole_edge_distance_factor"), ("min_wall_thickness", "min_wall_thickness")];

impl Profile {
    /// design_rules._apply_material_rules: edge distance and wall thickness of the material (canonical name) where the profile has a
    /// value for it (#47), with its source; a gap leaves the profile's value.
    pub fn apply_material(&mut self, material: &str) {
        for (rule, key) in MATERIAL_THRESHOLDS {
            let m = self.cfg["material_rules"][material][rule].clone();
            if m.is_null() { continue }
            self.cfg[key] = m["value"].clone();
            if !m["other_value"].is_null() { self.cfg["other_edge_distance_factor"] = m["other_value"].clone() }
            self.cfg["material_basis"][rule] = json!(format!(" in {material}"));
            self.cfg["source_select"][rule] = json!({"entry": m["entry"], "url": m["url"]});
        }
    }

    /// What a message adds to a threshold that comes from the material (` in steel`), else nothing.
    pub fn basis(&self, rule: &str) -> &str { self.cfg["material_basis"][rule].as_str().unwrap_or("") }
}

/// Catalog entries a material's value comes from that are not the rule's own.
const MATERIAL_ENTRIES: [&str; 1] = [include_str!("../../../katalog/eintraege/cnc/mindestwandstaerke_fraesen_hubs.json")];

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
    let mut out = json!({"status": status});
    out["findings"] = Value::Array(findings); // in `json!` it would be a copy, megabytes with many holes
    out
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
    let sel = &profile.cfg["source_select"][rule];
    let entry = sel["entry"].as_str().and_then(|id| MATERIAL_ENTRIES.into_iter()
        .find(|e| serde_json::from_str::<Value>(e).is_ok_and(|e| e["id"] == id))).unwrap_or(entry);
    let src = rule_source(entry);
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
    if !room(SPARE) { return Value::Null }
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
    fn a_numbered_edge_borders_both_faces() {
        for (edge, faces) in [("F3:side:a1|F3:side:l1~12", ["F3:side:a1", "F3:side:l1"]), ("F2:blend(F1:+x|F1:+z~2)|F3:top~1", ["F2:blend(F1:+x|F1:+z~2)", "F3:top"]),
                              ("F1:-y|F2:blend:F1:+x|F1:+z~2", ["F1:-y", "F2:blend:F1:+x|F1:+z~2"])] {
            for face in faces { assert!(edge_touches(edge, face), "{edge} {face}") }
        }
        assert!(!edge_touches("F3:side:a1|F3:side:l12", "F3:side:l1") && !edge_touches("F3:side:a1|F3:side:l1~1", "F3:side:l"));
    }

    #[test]
    fn a_guessed_hole_is_a_warning() {
        let status = |refused| {
            let out = crate::edge_distance::check(&load(refused).unwrap(), None, &load_profile("fdm_0.4", None).unwrap(), false).unwrap();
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

    #[test]
    fn planar_other_face_gets_normal_curved_does_not() {
        let edge = |name: &str, s: V, m: V, t: V, len: f64| json!({"name": name, "start": s, "mid": m, "end": t, "length": len});
        let flat = json!({"name": "F2:blend(F1:a|F1:b)", "surface_type": "other", "plane_normal": null, "point": [0.5, 0.5, 5.0], "centroid": [0.5, 0.5, 5.0]});
        let flat_edges = vec![
            edge("F1:a|F2:blend(F1:a|F1:b)", [0.0, 1.0, 0.0], [0.0, 1.0, 5.0], [0.0, 1.0, 10.0], 10.0),
            edge("F1:b|F2:blend(F1:a|F1:b)", [1.0, 0.0, 0.0], [1.0, 0.0, 5.0], [1.0, 0.0, 10.0], 10.0),
            edge("F1:top|F2:blend(F1:a|F1:b)", [0.0, 1.0, 10.0], [0.5, 0.5, 10.0], [1.0, 0.0, 10.0], 2.0_f64.sqrt()),
            edge("F1:bot|F2:blend(F1:a|F1:b)", [0.0, 1.0, 0.0], [0.5, 0.5, 0.0], [1.0, 0.0, 0.0], 2.0_f64.sqrt()),
        ];
        let (n, _) = planar_face_normal(&flat, &flat_edges).expect("planar chamfer gets normal");
        assert!(parallel(n, [1.0, 1.0, 0.0], 1e-6), "normal: {n:?}");

        // 2000 mm long, 1 mm wide, tapering by 0.5 mm: the long sides are nearly parallel, the short edge gives the plane
        let long = json!({"name": "F2:blend(F1:a|F1:b)", "surface_type": "other", "plane_normal": null, "point": [1000.0, 0.4, 0.0]});
        let long_edges = vec![
            edge("F1:a|F2:blend(F1:a|F1:b)", [0.0, 0.0, 0.0], [1000.0, 0.0, 0.0], [2000.0, 0.0, 0.0], 2000.0),
            edge("F1:b|F2:blend(F1:a|F1:b)", [0.0, 1.0, 0.0], [1000.0, 0.75, 0.0], [2000.0, 0.5, 0.0], norm([2000.0, -0.5, 0.0])),
            edge("F1:top|F2:blend(F1:a|F1:b)", [0.0, 0.0, 0.0], [0.0, 0.5, 0.0], [0.0, 1.0, 0.0], 1.0),
        ];
        assert!(parallel(planar_face_normal(&long, &long_edges).expect("long narrow chamfer gets a normal").0, [0.0, 0.0, 1.0], 1e-6));

        let mut curved_edges = flat_edges.clone();
        curved_edges[2] = edge("F1:top|F2:blend(F1:a|F1:b)", [0.0, 1.0, 10.0], [0.6, 0.6, 10.0], [1.0, 0.0, 10.0], 1.5);
        assert!(planar_face_normal(&flat, &curved_edges).is_none());

        let twisted = vec![
            edge("F1:a|F2:blend(F1:a|F1:b)", [0.0, 1.0, 0.0], [0.0, 1.0, 5.0], [0.0, 1.0, 10.0], 10.0),
            edge("F1:b|F2:blend(F1:a|F1:b)", [1.0, 0.0, 0.0], [1.2, 0.0, 5.0], [1.4, 0.0, 10.0], norm([0.4, 0.0, 10.0])),
            edge("F1:top|F2:blend(F1:a|F1:b)", [0.0, 1.0, 10.0], [0.7, 0.5, 10.0], [1.4, 0.0, 10.0], norm([1.4, -1.0, 0.0])),
            edge("F1:bot|F2:blend(F1:a|F1:b)", [0.0, 1.0, 0.0], [0.5, 0.5, 0.0], [1.0, 0.0, 0.0], 2.0_f64.sqrt()),
        ];
        assert!(planar_face_normal(&flat, &twisted).is_none());

        let pillowed = json!({"name": "F2:blend(F1:a|F1:b)", "surface_type": "other", "plane_normal": null, "point": [0.7, 0.7, 5.0], "centroid": [0.7, 0.7, 5.0]});
        assert!(planar_face_normal(&pillowed, &flat_edges).is_none());
    }
}

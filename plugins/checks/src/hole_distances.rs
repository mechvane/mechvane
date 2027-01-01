// The distances every hole has to the part's walls: the shared part of design_rules.py `_check_body` rule 1 (hole edge
// distance) and the wall thickness to the edge that follows it in the same loop (rule `min_wall_thickness`).

use crate::common::*;
use crate::craft::plugin::types::PluginError;
use crate::invalid;
use serde_json::{Value, json};

/// Axial range along `axis` of the edges bordering `faces`, else centre ± length/2.
pub fn axial_range(ex: &Extracted, faces: &[String], axis: V, center: V, length: f64) -> (f64, f64) {
    let mut lo = f64::INFINITY;
    let mut hi = f64::NEG_INFINITY;
    for e in faces.iter().flat_map(|f| ex.ends_of(f)) {
        for p in [e.start, e.end].into_iter().flatten() {
            let t = dot(p, axis);
            lo = lo.min(t);
            hi = hi.max(t);
        }
    }
    if lo.is_finite() { (lo, hi) } else { let c = dot(center, axis); (c - length / 2.0, c + length / 2.0) }
}

/// design_rules._longest_run: how much of a hole one lug holds where it crosses separate lugs, None if it is in one piece. Pieces
/// with material beside the gap on two opposite sides (a channel crossing the hole, not the web of a fork) belong together, without
/// the gap. `standing`: where the hole's wall still stands (`standing_wall`), of each piece that counts. An error when SolidCraft refuses to look into the gaps: the pieces alone would be too short (#422).
pub fn longest_run(body: &Value, h: &Hole, ex: &Extracted, span: Option<(f64, f64)>, standing: Option<&[(f64, f64)]>) -> Result<Option<f64>, PluginError> {
    let axis = h.axis;
    let mut ranges: Vec<(f64, f64)> = Vec::new();
    for f in &h.faces {
        let ts: Vec<f64> = points_of(ex, f).iter().map(|p| dot(*p, axis)).collect();
        if ts.is_empty() { return Ok(None) }
        ranges.push((ts.iter().copied().fold(f64::INFINITY, f64::min), ts.iter().copied().fold(f64::NEG_INFINITY, f64::max)));
    }
    ranges.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let mut runs: Vec<(f64, f64)> = Vec::new();
    for (lo, hi) in ranges {
        match runs.last_mut() {
            Some(last) if lo <= last.1 + 0.05 => last.1 = last.1.max(hi),
            _ => runs.push((lo, hi)),
        }
    }
    if runs.len() < 2 { return Ok(None) }
    let u = unit(cross(axis, if axis[0].abs() < 0.9 { [1.0, 0.0, 0.0] } else { [0.0, 1.0, 0.0] }));
    let w = cross(axis, u);
    let base = sub(h.center, scale(axis, dot(h.center, axis)));
    // in the middle of each gap, eight points around the hole at one, two and three diameters off its axis
    let probes: Vec<V> = runs.windows(2).flat_map(|p| {
        let mid = add(base, scale(axis, (p[0].1 + p[1].0) / 2.0));
        (0..24).map(move |k| {
            let (off, a) = ((k / 8 + 1) as f64 * h.diameter(), (k % 8) as f64 * std::f64::consts::FRAC_PI_4);
            add(mid, add(scale(u, off * a.cos()), scale(w, off * a.sin())))
        })
    }).collect();
    let inside: Vec<bool> = run("inspect.classify_points", json!({"body": body["name"], "points": probes}))?["results"].as_array()
        .map(|a| a.iter().map(|x| x["class"] == "inside").collect()).unwrap_or_default();
    let length = |&(lo, hi): &(f64, f64)| {
        let (lo, hi) = span.map_or((lo, hi), |(a, b)| (lo.max(a.min(b)), hi.min(a.max(b))));
        standing.map_or((hi - lo).max(0.0), |s| s.iter().map(|(a, b)| (hi.min(*b) - lo.max(*a)).max(0.0)).sum())
    };
    let mut held = vec![length(&runs[0])];
    for (i, r) in runs[1..].iter().enumerate() {
        let at = |k: usize| inside.get(24 * i + k).copied().unwrap_or(false);
        if (0..3).any(|m| (0..4).any(|k| at(8 * m + k) && at(8 * m + k + 4))) {
            if let Some(last) = held.last_mut() { *last += length(r) }
        } else { held.push(length(r)) }
    }
    Ok(Some(held.into_iter().fold(0.0, f64::max)))
}

/// design_rules._standing_wall: the stretches of `span` along a hole's axis where its wall still stands, when the hole was cut after
/// tapping (#509). A rim that goes all the way round counts where the hole's axis meets the flat or round face it lies on. Where only such
/// rims end the wall, nothing is asked (a run has a budget of calls). Else it is asked at 24 places round the wall, at most every
/// millimetre: more than half of them must be material.
pub fn standing_wall(body: &Value, h: &Hole, span: (f64, f64), ex: &Extracted) -> Result<Vec<(f64, f64)>, PluginError> {
    use std::f64::consts::PI;
    let (axis, c, d) = (h.axis, h.center, h.diameter());
    let base = dot(c, axis);
    let mut heights: Vec<f64> = Vec::new();
    let mut rims: Vec<Vec<f64>> = vec![Vec::new(); h.faces.len()];
    let mut whole = true;
    for i in ex.edge_ids(&h.faces) {
        let (e, name) = (&ex.ends[i], ex.edges[i]["name"].as_str().unwrap_or(""));
        let mine: Vec<usize> = (0..h.faces.len()).filter(|k| edge_touches(name, &h.faces[*k])).collect();
        if h.faces.iter().any(|f| f == name) { continue } // not its edge, or the seam of a wall that goes all the way round
        let Some((a, b)) = e.both() else { continue };
        let pts = [a, e.mid.unwrap_or(a), b];
        let at = pts.map(|p| dot(p, axis));
        let off = |k: usize| sub(sub(pts[k], c), scale(axis, at[k] - base));
        let round_it = norm(sub(a, b)) < 1e-6 && dot(off(0), off(1)) < 0.0;
        let other = ex.beside[i].iter().map(|f| &ex.faces[*f]).find(|f| (v(&f["plane_normal"]).is_some() || !f["cylinder"].is_null()) && !h.faces.iter().any(|x| f["name"] == x.as_str()));
        let mut meets: Vec<f64> = Vec::new(); // where the axis goes through the face behind the edge
        if let Some(f) = other {
            if let Some(n) = v(&f["plane_normal"]) {
                if let Some(p) = v(&f["point"]).filter(|_| dot(n, axis).abs() > 0.1) { // not the side of a slot or a step
                    meets.push(base + dot(sub(p, c), n) / dot(n, axis));
                }
            } else if let Some(cyl) = cyl_of(f).filter(|x| !parallel(axis, x.axis, 1e-3)) {
                let (way, to) = (unit(cyl.axis), sub(cyl.origin, c));
                let (u, w) = (sub(axis, scale(way, dot(axis, way))), sub(to, scale(way, dot(to, way))));
                let mid = dot(u, w) / dot(u, u);
                let left = sub(w, scale(u, mid));
                let rest = cyl.radius.powi(2) - dot(left, left);
                if rest > 0.0 { meets.extend([-1.0, 1.0].map(|s| base + mid + s * (rest / dot(u, u)).sqrt())) }
            }
        }
        if round_it {
            let t = meets.iter().copied().reduce(|x, y| if (y - at[0]).abs() < (x - at[0]).abs() { y } else { x }).unwrap_or((at[0] + at[1]) / 2.0);
            heights.push(t);
            for k in mine { rims[k].push(t) }
        } else {
            whole = false;
            heights.extend(at);
            heights.extend(meets);
        }
    }
    if heights.is_empty() { return Err(invalid("model.edges", "no edge tells where the hole ends")) }
    let by = |a: &f64, b: &f64| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal);
    let mut pieces: Vec<(f64, f64, bool)> = Vec::new();
    if whole && rims.iter().all(|r| r.len() == 2) {
        pieces.extend(rims.iter().map(|r| (r[0].min(r[1]).max(span.0), r[0].max(r[1]).min(span.1), true)));
        pieces.sort_by(|a, b| by(&a.0, &b.0));
    } else {
        heights.sort_by(by);
        let (lo, hi) = (heights[0].max(span.0), heights[heights.len() - 1].min(span.1));
        let mut cuts = vec![lo];
        for t in heights.into_iter().chain([hi]) {
            let last = cuts[cuts.len() - 1];
            if last + 0.02 < t && t <= hi {
                let steps = (t - last - 1e-6).ceil();
                cuts.extend((0..steps as usize).map(|k| last + (t - last) * (k as f64 + 1.0) / steps));
            }
        }
        let u = unit(cross(axis, if axis[0].abs() < 0.9 { [1.0, 0.0, 0.0] } else { [0.0, 1.0, 0.0] }));
        let w = cross(axis, u);
        let points: Vec<V> = cuts.windows(2).flat_map(|s| {
            let mid = add(c, scale(axis, (s[0] + s[1]) / 2.0 - base));
            (0..24).map(move |k| { let a = (k as f64 + 0.5) * PI / 12.0; add(mid, add(scale(u, 0.55 * d * a.cos()), scale(w, 0.55 * d * a.sin()))) })
        }).collect();
        let there = classes(body["name"].as_str().unwrap_or(""), &points)?;
        pieces.extend(cuts.windows(2).zip(there.chunks(24)).map(|(s, at)| (s[0], s[1], at.iter().filter(|x| *x == "inside").count() > 12)));
    }
    let mut out: Vec<(f64, f64)> = Vec::new();
    for (a, b, _) in pieces.into_iter().filter(|p| p.2 && p.1 > p.0) {
        match out.last_mut() {
            Some(last) if a <= last.1 + 0.05 => last.1 = last.1.max(b),
            _ => out.push((a, b)),
        }
    }
    Ok(out)
}

/// The ends of a face's edges.
fn points_of(ex: &Extracted, face: &str) -> Vec<V> { ex.ends_of(face).flat_map(|e| [e.start, e.end]).flatten().collect() }

/// design_rules._reach: range of a face's edges along the direction w. A circle all round has one point as its start and end and its
/// middle opposite.
pub fn reach(f: &Value, ex: &Extracted, w: V) -> Option<(f64, f64)> { reach_until(f, ex, w, |_, _| false) }

/// `reach`, but only as far as `enough` says: each edge can only make the range wider.
fn reach_until(f: &Value, ex: &Extracted, w: V, enough: impl Fn(f64, f64) -> bool) -> Option<(f64, f64)> {
    let n = v(&f["plane_normal"]).or_else(|| cyl_of(f).map(|c| c.axis)).or_else(|| cone_of(f).map(|c| c.axis));
    let name = f["name"].as_str().unwrap_or_default();
    let mut out: Option<(f64, f64)> = None;
    for e in ex.ends_of(name) {
        if out.is_some_and(|(lo, hi)| enough(lo, hi)) { break }
        let Some((a, b)) = e.both() else { continue };
        let m = e.mid.unwrap_or(a);
        let mut take = |t: f64| out = Some(out.map_or((t, t), |(lo, hi): (f64, f64)| (lo.min(t), hi.max(t))));
        for p in [a, m, b] { take(dot(p, w)) }
        if let Some(n) = n.filter(|_| norm(sub(a, b)) < 1e-6) {
            let half = norm(sub(m, a)) / 2.0 * (1.0 - dot(unit(n), w).powi(2)).max(0.0).sqrt();
            let mid = (dot(a, w) + dot(m, w)) / 2.0;
            take(mid - half);
            take(mid + half);
        }
    }
    out
}

/// What the loop finds for one hole or open round.
pub struct Distances {
    /// axial range of the hole along its axis (`h["t_range"]`)
    pub t_range: (f64, f64),
    /// None: an open round with no wall in reach of the check (Python `continue`s the hole)
    pub dist: Option<Dist>,
}

pub struct Dist {
    pub nearest: String,
    /// infinite in a tube or bush without a flat face beside the hole: only its wall counts
    pub edge_dist: f64,
    /// wall thickness to the edge: the distance minus the radius, narrowed by hollow cylinders (domes)
    pub w_edge: f64,
    /// that wall is beside the hole's countersink (#510)
    pub at_csink: bool,
    #[allow(dead_code)] pub w_face: String,
    /// the bounding box in the directions the hole is tilted against, where it is no side
    pub box_unused: f64,
}

pub fn classes(body: &str, points: &[V]) -> Result<Vec<String>, PluginError> {
    // Python has no such limit; here the measurement gives up with a warning before the run is stopped
    if calls() + points.len().div_ceil(256) > MAX_CALLS - PANEL_CALLS { return Err(PluginError::LimitExceeded("the part has too many holes or bodies for one plugin run".into())) }
    if !room(points.len() * (size_of::<String>() + 16) + SPARE) { enough_memory()? }
    let mut out = Vec::with_capacity(points.len());
    for part in points.chunks(256) { // the most one call takes
        let res = run("inspect.classify_points", json!({"body": body, "points": part}))?;
        out.extend(res["results"].as_array().into_iter().flatten().map(|r| r["class"].as_str().unwrap_or("").to_string()));
    }
    if out.len() == points.len() { Ok(out) } else { Err(invalid("inspect.classify_points", "answers are missing")) }
}

/// The warning when SolidCraft refused to tell which edges a hole with its own round could break out to: all of them count then.
pub fn edges_unasked(rule: &str, body: &Value, why: &str) -> Value {
    json!({"rule": rule, "status": "warn", "location": {"body": body["name"]},
           "message": format!("Edges beside bosses and lugs were not checked for material, all of them count: {why}"), "value": null, "threshold": null})
}

/// Heights of an edge's stretch where the material beside it is asked for.
const HEIGHTS: [f64; 3] = [0.25, 0.5, 0.75];
/// Degrees off the way from a hole to an edge, where the material may end there (design_rules BESIDE_RAY, #551).
const BESIDE_RAY: [f64; 7] = [0.0, 12.0, -12.0, 35.0, -35.0, 65.0, -65.0];
/// Degrees off the edge's own face, to its open side: a notch narrower than the steps above (design_rules BESIDE_FLANK).
const BESIDE_FLANK: f64 = 10.0;

/// An edge beside a hole with its own round, with the points that tell whether the hole could break out to it.
/// With fewer than three heights (a lying round has two) the points are fewer.
/// `broken`: the countersink reaches the edge at that height (`broken_out`).
/// `cut`: where a flat cuts a round off, asked on both sides of the flat: first away from the round's widest place, then towards it.
/// `around`: asked on every way on from the edge (`BESIDE_RAY`), not only straight behind it: a radial or undercut flank leaves material there (#551).
/// `gaps`: material just before the edge is enough, a keyway may lie between.
/// `over`: that flat lies beyond the round's widest place, seen from the hole (#514).
struct Corner { dist: f64, name: String, wall: f64, own: [bool; 3], broken: [bool; 3], cut: bool, over: bool, around: bool, gaps: bool, points: Vec<V> }

impl Corner {
    /// The material reaches from the hole to the edge and ends there, and that end is not the round itself.
    fn free(&self, there: &[String]) -> bool {
        let each = if self.around { 5 + BESIDE_RAY.len() } else { 5 };
        let ends = |m: usize| { let c = &there[each * m..each * (m + 1)]; c[if self.gaps { 3 } else { 0 }..4].iter().all(|x| x == "inside") && c[4..].iter().any(|x| x == "outside") };
        // where the round goes on towards its widest place, the flat does not cut it off here
        if self.over { return ends(1) }
        if self.cut { return self.broken[0] || ends(0) && !ends(1) }
        (0..there.len() / each).any(|m| !self.own[m] && (self.broken[m] || ends(m)))
    }
}

/// The loop over `holes + open_rounds`, in that order, one entry per hole. Edges beside a hole that has its own round (a boss, a lug,
/// a plate's round corner) count only where the hole could break out to them (design_rules `_free_edges`, #407); one question for all
/// holes of the body, and the reason when it was refused.
pub fn distances<'a>(body: &Value, ex: &'a Extracted) -> &'a (Vec<Distances>, Option<String>) {
    ex.dists.get_or_init(|| measure(body, ex))
}

fn measure(body: &Value, ex: &Extracted) -> (Vec<Distances>, Option<String>) {
    let mut unasked = None;
    let mut found = walls(body, ex, &mut unasked);
    let points: Vec<V> = found.iter().flat_map(|w| w.asked.iter().chain(&w.leaning).flat_map(|c| c.points.iter().copied())).collect();
    let (there, refused) = match classes(body["name"].as_str().unwrap_or(""), &points) {
        Ok(there) => (Some(there), None),
        Err(e) => (None, Some(reason(&e))),
    };
    let mut at = 0;
    for (w, h) in found.iter_mut().zip(ex.rounds()) {
        for c in std::mem::take(&mut w.asked) {
            if there.as_ref().is_none_or(|t| c.free(&t[at..at + c.points.len()])) { w.dist_faces.push((c.dist, c.name, c.wall)) }
            at += c.points.len();
        }
        // a leaning side counts only when it is nearer than all the others, as in design_rules
        let nearest = nearest_of(h, &w.dist_faces);
        for c in std::mem::take(&mut w.leaning) {
            let counts = c.points.is_empty() || there.as_ref().is_none_or(|t| c.free(&t[at..at + c.points.len()]));
            if counts && c.dist < nearest - 1e-3 { w.dist_faces.push((c.dist, c.name, c.wall)) }
            at += c.points.len();
        }
    }
    let mut out: Vec<Distances> = ex.rounds().zip(found).map(|(h, w)| closest(ex, h, w)).collect();
    // a bore takes over the wall beside its countersinks (#510)
    let mut k = ex.holes.len() + ex.open_rounds.len();
    for i in 0..ex.holes.len() {
        for _ in &ex.holes[i].csink {
            let sunk = out[k].dist.as_ref().map(|d| d.w_edge);
            k += 1;
            if let (Some(w), Some(d)) = (sunk, out[i].dist.as_mut()) { if w < d.w_edge - 1e-4 { (d.w_edge, d.at_csink) = (w, true) } }
        }
    }
    (out, unasked.or(refused))
}

/// design_rules._broken_out: whether a countersink that is all of its hole reaches a wall at this height, or all but reaches it (#488): there
/// is nothing left between them to ask about. A face it merely passes above or below does not adjoin it, one behind the hole's axis (`dist` below 0)
/// is another side's.
pub fn broken_out(h: &Hole, dist: f64, height: f64, names: &[String], ex: &Extracted) -> bool {
    let r = h.radius_at(height);
    h.cone.is_some() && dist > 0.0 && dist <= r + 0.02 && (dist > r || names.iter().any(|n| ex.edges_of(n).any(|e| {
        let en = e["name"].as_str().unwrap_or("");
        h.faces.iter().any(|x| edge_touches(en, x))
    })))
}

/// Distance, face and wall thickness.
type Side = (f64, String, f64);

/// The nearest distance so far: sides further away need not be looked at, but beside a countersink one can have the thinner wall (#488).
fn nearest_of(h: &Hole, sides: &[Side]) -> f64 {
    if h.cone.is_some() { f64::INFINITY } else { sides.iter().fold(f64::INFINITY, |m, x| m.min(x.0)) }
}

/// A ball around everything `reach` can find of a face: the ends and middles of its edges, a whole circle around its middle. Endless without edges.
fn ball(ex: &Extracted, face: &str) -> (V, f64) {
    let (mut lo, mut hi) = ([f64::INFINITY; 3], [f64::NEG_INFINITY; 3]);
    for p in ex.ends_of(face).flat_map(|e| [e.start, e.mid, e.end]).flatten() {
        for k in 0..3 { (lo[k], hi[k]) = (lo[k].min(p[k]), hi[k].max(p[k])) }
    }
    if lo[0].is_infinite() || points_of(ex, face).is_empty() { return ([0.0; 3], f64::INFINITY) }
    let middle = scale(add(lo, hi), 0.5);
    let far = |p: V| norm(sub(p, middle));
    let size = ex.ends_of(face).map(|e| match (e.both(), e.mid) {
        (Some((a, b)), Some(m)) if norm(sub(a, b)) < 1e-6 => far(scale(add(a, m), 0.5)) + norm(sub(m, a)) / 2.0,
        _ => [e.start, e.mid, e.end].into_iter().flatten().map(far).fold(0.0, f64::max),
    }).fold(0.0, f64::max);
    (middle, size + 1e-3)
}

/// A ball around the edges of a flat face. `simple`: they lie in its plane and hang together, so at every height between its lowest and its highest
/// point `leaning_sides` measures to a place in the ball.
pub struct Outline { middle: V, size: f64, simple: bool }

pub fn outline(ex: &Extracted, face: usize, n: V, p: V) -> Outline {
    let name = ex.faces[face]["name"].as_str().unwrap_or_default();
    let (middle, size) = ball(ex, name);
    let edges: Vec<&Ends> = ex.ends_of(name).take(13).collect(); // one with more is rare, and looked at as before
    let flat = edges.iter().all(|e| e.both().is_some() && [e.start, e.mid, e.end].into_iter().flatten().all(|q| dot(sub(q, p), n).abs() < 1e-3));
    let mut simple = size.is_finite() && flat && edges.len() < 13;
    if simple {
        let meet = |a: &Ends, b: &Ends| [a.start, a.end].into_iter().flatten().any(|p| [b.start, b.end].into_iter().flatten().any(|q| norm(sub(p, q)) < 1e-6));
        let (mut joined, mut rest) = (vec![edges[0]], edges[1..].to_vec());
        while let Some(k) = rest.iter().position(|e| joined.iter().any(|o| meet(e, o))) { joined.push(rest.swap_remove(k)) }
        simple = rest.is_empty();
    }
    Outline { middle, size, simple }
}

/// Whether a side at least this far away changes nothing for the hole: one of `sides` is nearer, and one has the thinner wall.
fn outdone(h: &Hole, sides: &[Side], dist: f64) -> bool {
    sides.iter().any(|x| x.0 < dist) && { let wall = dist - h.widest(f64::NEG_INFINITY, f64::INFINITY); sides.iter().any(|x| x.2 < wall) }
}

/// What one hole has beside it: axial range, every wall, the edges still to be asked about, the leaning sides (no points where one counts without asking), the widest round.
/// `d_box`: the bounding box beside the hole, infinite where it says nothing; `box_edge`: the bounding box beside the hole, without the sides that touch its own round (the round is no edge, #443).
struct Walls { t_range: (f64, f64), dist_faces: Vec<Side>, asked: Vec<Corner>, leaning: Vec<Corner>, around: f64, d_box: f64, box_edge: f64, box_unused: f64 }

/// design_rules._own_side: whether a flat face is the straight side of the cut-out an open round belongs to (a circle segment, a half
/// round), not a wall behind the round (#476): the round begins and ends in the face's plane, the face adjoins it there, the round lies in
/// front of the face, and behind the round, at the heights they share, is material. A face it meets with one end only (a step in the
/// plate's outline) is a wall. When SolidCraft refuses to look, the face counts.
fn own_side(body: &Value, h: &Hole, ex: &Extracted, face: &str, at: V, n: V, span: (f64, f64), unasked: &mut Option<String>) -> bool {
    let (c, axis) = (h.center, h.axis);
    let mut adjoins = false;
    for i in ex.edge_ids(&h.faces) {
        let Some((a, b)) = ex.ends[i].both() else { continue };
        let along = sub(b, a);
        if norm(along) <= 1e-3 || norm(cross(along, axis)) >= 1e-3 { continue } // an end of the round runs along its axis
        if [a, b].iter().any(|q| dot(sub(*q, at), n).abs() > 1e-3) { return false }
        adjoins |= edge_touches(ex.edges[i]["name"].as_str().unwrap_or(""), face);
    }
    if !adjoins { return false }
    let signed = dot(sub(at, c), n);
    let ways = h.points.iter().map(|p| { let to = sub(*p, c); sub(to, scale(axis, dot(to, axis))) });
    let Some(way) = ways.reduce(|a, b| if dot(b, n) > dot(a, n) { b } else { a }) else { return false };
    if dot(way, n) - signed < 1e-3 { return false }
    let foot = add(c, scale(unit(way), h.radius + 1e-2));
    let points = HEIGHTS.map(|part| add(foot, scale(axis, span.0 + part * (span.1 - span.0) - dot(c, axis))));
    match classes(body["name"].as_str().unwrap_or(""), &points) {
        Ok(there) => there.iter().all(|x| x == "inside"),
        Err(e) => { unasked.get_or_insert(reason(&e)); false }
    }
}

fn walls(body: &Value, ex: &Extracted, unasked: &mut Option<String>) -> Vec<Walls> {
    let (bmin, bmax) = (v(&body["bbox"]["min"]).unwrap_or_default(), v(&body["bbox"]["max"]).unwrap_or_default());
    let Extracted { faces, ext, .. } = ex;
    // face, normal, point, name, a ball around its edges
    let side_faces: Vec<(&Value, V, Option<V>, &str, (V, f64))> = faces.iter().filter(|f| f["cylinder"].is_null())
        .filter_map(|f| Some((f, v(&f["plane_normal"])?, v(&f["point"]), f["name"].as_str().unwrap_or_default())))
        .map(|(f, n, p, name)| (f, n, p, name, ball(ex, name))).collect();
    let blend_rounds: Vec<bool> = ext.iter().map(|ec| ec.faces.iter().any(|f| is_blend(f))).collect();
    // the faces of an outer round may be 0.05 mm apart in axis and radius, and its axis may lean by 1e-3 against the hole's
    let slack = 0.2 + 2e-3 * norm(sub(bmax, bmin));
    let mut out = Vec::new();
    for h in ex.rounds() {
        let (c, r, axis) = (h.center, h.radius, h.axis);
        let closed = h.closed_side;
        let towards_wall = |dir: V| closed.is_none_or(|cs| dot(dir, cs) > 0.1);
        let (th_min, th_max) = axial_range(ex, &h.faces, axis, c, h.length);
        let h_reach = { let base = dot(c, axis); (th_max - base).max(base - th_min) + 1e-2 };

        let mut dist_faces: Vec<Side> = Vec::new();
        // edges beside the hole: vector from the hole across its axis, face, stretch along it
        let mut corners: Vec<(V, String, (f64, f64))> = Vec::new();
        // fillets beside the hole: distance, face, distance of the face's nearest point, stretch along the axis, reported face
        let mut blends: Vec<(f64, String, f64, (f64, f64), String)> = Vec::new();
        // planar chamfers ending beside the hole: vector from the hole across its axis, face, stretch along it, whether close
        let mut flat_blends: Vec<(V, String, (f64, f64), bool)> = Vec::new();
        // like corners, but at most a radius beside the hole's centre: the face stands before the hole, so its edge counts unasked
        let mut close: Vec<(V, String, (f64, f64))> = Vec::new();
        let mut ends: Vec<(V, String, (f64, f64))> = Vec::new(); // flat faces seen beside the hole only by their round outline (the end of a shaft)
        let (way, reach_of_hole) = (unit(axis), h.widest(f64::NEG_INFINITY, f64::INFINITY));
        for &(sf, n, p, sname, (middle, size)) in &side_faces {
            if dot(n, axis).abs() > 1e-3 { continue } // leaning ones: `leaning_sides`
            let Some(p) = p else { continue };
            let signed = dot(sub(p, c), n);
            // the face must look away from the hole, not into it as an inner step or pocket does
            if signed < -1e-4 || !towards_wall(n) { continue }
            // above or below the hole, whatever the edges say
            let to = sub(middle, c);
            if dot(to, axis).abs() > size + h_reach { continue }
            // no part of it is nearer than its plane, nor than the ball around its edges
            let apart = off_line(to, way) - size - slack;
            let least = if apart > reach_of_hole { apart.max(signed - 1e-3) } else { signed - 1e-3 };
            if outdone(h, &dist_faces, least) && !is_blend(sname) { continue }
            let sp = points_of(ex, sname);
            let mut stretch = (f64::NEG_INFINITY, f64::INFINITY);
            if !sp.is_empty() {
                let ts_min = sp.iter().map(|p| dot(*p, axis)).fold(f64::INFINITY, f64::min);
                let ts_max = sp.iter().map(|p| dot(*p, axis)).fold(f64::NEG_INFINITY, f64::max);
                stretch = (ts_min, ts_max);
                if ts_max.min(th_max) - ts_min.max(th_min) < 1e-3 { // no overlap along the axis
                    let u = unit(cross(axis, n));
                    let (lo, hi) = reach(sf, ex, axis).unwrap_or_default();
                    let (left, right) = reach(sf, ex, u).unwrap_or_default();
                    if hi.min(th_max) - lo.max(th_min) >= 1e-3 && left < dot(c, u) && dot(c, u) < right && signed > r + 1e-3 {
                        ends.push((scale(n, signed), sname.to_string(), (lo, hi)));
                    }
                    continue
                }
                if closed.is_some() && own_side(body, h, ex, sname, p, n, (ts_min.max(th_min), ts_max.min(th_max)), unasked) { continue }
                let u = unit(cross(axis, n));
                let uh = dot(c, u);
                let (us_min, us_max) = reach(sf, ex, u).unwrap_or((uh, uh));
                if uh < us_min - 1e-4 || uh > us_max + 1e-4 { // beside the hole: the face's nearest edge counts (#397, #526)
                    let aside = if uh < us_min { us_min - uh } else { us_max - uh };
                    let p_near = add(scale(n, signed), scale(u, aside));
                    // where the hole broke through the face its plane distance counts: the face then ends on the bore, or on the cone of a
                    // countersink (#488) with no upright edge of its own left there
                    let at_edge = |q: V| { let to = sub(q, c); norm(sub(sub(to, scale(axis, dot(to, axis))), p_near)) < 1e-2 };
                    let upright = || ex.ends_of(sname).filter_map(|e| e.both())
                        .any(|(a, b)| dot(sub(b, a), axis).abs() > 1e-3 && at_edge(a) && at_edge(b));
                    if norm(p_near) > r + 1e-3 && (norm(p_near) > h.widest(ts_min, ts_max) + 1e-3 || upright()) {
                        let is_close = aside.abs() <= r + 1e-4;
                        if is_blend(sname) { flat_blends.push((p_near, sname.to_string(), (ts_min, ts_max), is_close)); }
                        else { (if is_close { &mut close } else { &mut corners }).push((p_near, sname.to_string(), (ts_min, ts_max))); }
                        continue
                    }
                }
            }
            dist_faces.push((signed.abs(), sname.to_string(), signed.abs() - h.widest(stretch.0, stretch.1)));
        }

        let mut around: f64 = 0.0; // the widest outer cylinder on the same axis: a tube, a bush, a boss
        // such rounds, also where they do not go all the way round (a boss in a corner, a lug, a plate's corner)
        let mut own_rounds = Vec::new();
        // non-coaxial external cylinder walls (bosses, fillet and shell rounds)
        for (ec, blend) in ext.iter().zip(&blend_rounds) {
            if !parallel(axis, ec.axis, 1e-3) { continue }
            let d_axes = dist_to_line(c, ec.origin, ec.axis);
            if d_axes < 0.05 { // coaxial: a wall thickness matter, not an edge distance
                let (te_min, te_max) = axial_range(ex, &ec.faces, axis, ec.center, ec.length);
                // not a pin standing in the hole
                if ec.radius > r + 1e-4 && te_max.min(th_max) - te_min.max(th_min) >= 1e-3 {
                    own_rounds.push((ec, te_min, te_max));
                    if ec.arcs.is_none() { around = around.max(ec.radius) }
                }
                continue;
            }
            if !blend && outdone(h, &dist_faces, d_axes - ec.radius - slack) { continue }
            let facing = arcs_face(&ec.arcs, c, ec.origin, ec.axis);
            let to = sub(ec.center, c);
            if facing && !towards_wall(unit(sub(to, scale(axis, dot(to, axis))))) { continue }
            let (te_min, te_max) = axial_range(ex, &ec.faces, axis, ec.center, ec.length);
            if te_max.min(th_max) - te_min.max(th_min) < 1e-3 { continue }
            if !facing { // the round looks away from the hole: its ends count
                for p in ec.faces.iter().flat_map(|f| points_of(ex, f)) {
                    let to = sub(p, c);
                    corners.push((sub(to, scale(axis, dot(to, axis))), ec.faces[0].clone(), (te_min, te_max)));
                }
                continue
            }
            if d_axes + r <= ec.radius + 1e-4 { dist_faces.push((ec.radius - d_axes, ec.faces[0].clone(), ec.radius - d_axes - h.widest(te_min, te_max))) }
            else { // the round lies beside the hole; each piece on its own: a step or a fork can leave gaps between them
                for f in &ec.faces {
                    let ts: Vec<f64> = points_of(ex, f).iter().map(|p| dot(*p, axis)).collect();
                    let (lo, hi) = if ts.is_empty() { (te_min, te_max) }
                        else { (ts.iter().copied().fold(f64::INFINITY, f64::min), ts.iter().copied().fold(f64::NEG_INFINITY, f64::max)) };
                    if hi.min(th_max) - lo.max(th_min) >= 1e-3 {
                        blends.push((d_axes - ec.radius, f.clone(), d_axes - ec.radius, (lo, hi), ec.faces[0].clone()));
                    }
                }
            }
        }

        // a fillet or chamfer that begins on the hole's own round and leads away from it to a rib or an arm is no edge a screw could
        // break out to, nor is the rib's side that begins there (#443)
        let joint = |a: &str, b: &str| -> Vec<(V, V)> {
            ex.edges_of(a).filter(|e| edge_touches(e["name"].as_str().unwrap_or(""), b))
                .filter_map(|e| Some((v(&e["start"])?, v(&e["end"])?))).collect()
        };
        // only as high as the two meet: below, the edge of a plate can end in the same fillet
        let mut seams: Vec<(String, (f64, f64))> = Vec::new();
        for (dist, name, reach, (t_min, t_max), label) in blends {
            let met: Vec<(V, V)> = if !is_blend(&name) { Vec::new() } else {
                own_rounds.iter().filter(|(ec, _, _)| (reach - ec.radius).abs() < 1e-2)
                    .flat_map(|(ec, _, _)| ec.faces.iter().flat_map(|f| joint(&name, f))).collect()
            };
            if met.is_empty() { dist_faces.push((dist, label, dist - h.widest(t_min, t_max))) }
            for (p, q) in met {
                let (a, b) = (dot(p, axis), dot(q, axis));
                seams.push((name.clone(), (a.min(b), a.max(b))));
            }
        }
        for (p, name, span, is_close) in flat_blends {
            let reach = norm(p);
            let met: Vec<(V, V)> = own_rounds.iter().filter(|(ec, _, _)| (reach - ec.radius).abs() < 1e-2)
                .flat_map(|(ec, _, _)| ec.faces.iter().flat_map(|f| joint(&name, f))).collect();
            if met.is_empty() { (if is_close { &mut close } else { &mut corners }).push((p, name, span)); }
            else {
                for (a, b) in met {
                    let (ta, tb) = (dot(a, axis), dot(b, axis));
                    seams.push((name.clone(), (ta.min(tb), ta.max(tb))));
                }
            }
        }
        let at_seam = |p: &V, name: &str, lo: f64, hi: f64| seams.iter().any(|(seam, (s_lo, s_hi))| {
            s_lo - 1e-3 <= lo.max(th_min) && hi.min(th_max) <= s_hi + 1e-3
                && joint(name, seam).iter().flat_map(|(a, b)| [a, b]).any(|q| { let to = sub(*q, c); norm(sub(sub(to, scale(axis, dot(to, axis))), *p)) < 1e-2 })
        });
        // as for the edges asked about at three heights (a foot rounding shortens the round): on its surface at all of them (true), in it at some (false)
        let on_own_round = |p: &V, lo: f64, hi: f64| -> Option<bool> {
            let (lo, hi) = (lo.max(th_min), hi.min(th_max));
            let there = HEIGHTS.map(|part| {
                let t = lo + part * (hi - lo);
                own_rounds.iter().filter(|(ec, a, b)| a - 1e-3 <= t && t <= b + 1e-3 && arcs_face(&ec.arcs, add(c, *p), ec.origin, ec.axis))
                    .map(|(ec, _, _)| ec.radius - norm(*p)).collect::<Vec<f64>>()
            });
            there.iter().all(|at| at.iter().any(|x| *x > -1e-2)).then(|| there.iter().all(|at| at.iter().any(|x| x.abs() < 1e-2)))
        };
        let mut buried: Vec<(V, String, (f64, f64))> = Vec::new();
        for (p, name, (lo, hi)) in close {
            if at_seam(&p, &name, lo, hi) { continue }
            match on_own_round(&p, lo, hi) {
                Some(true) => {}
                // an arm that lies buried in a stepped or rounded hub, or a cut into it: the material tells (#551)
                Some(false) => buried.push((p, name, (lo, hi))),
                None => dist_faces.push((norm(p), name, norm(p) - h.widest(lo, hi))),
            }
        }
        corners.retain(|(p, name, (lo, hi))| !at_seam(p, name, *lo, *hi));
        let (mut d_box, mut box_edge, mut box_unused) = (f64::INFINITY, f64::INFINITY, f64::INFINITY);
        for i in 0..3 {
            if axis[i].abs() >= 0.5 { continue }
            for (sign, lim) in [(-1.0, bmin[i]), (1.0, bmax[i])] {
                let mut way = [0.0; 3];
                way[i] = sign;
                let side = (c[i] - lim).abs();
                if !towards_wall(way) { continue }
                if axis[i].abs() >= 1e-4 { box_unused = box_unused.min(side); continue }
                if !box_side_beside(i, sign, lim, axis, (th_min, th_max), ex) { continue }
                d_box = d_box.min(side);
                // its own round on that side at every height, the widest one touches the box (a stepped or chamfered hub, #551)
                let here: Vec<_> = own_rounds.iter().filter(|(ec, _, _)| arcs_face(&ec.arcs, add(c, way), ec.origin, ec.axis)).collect();
                if !(here.iter().any(|(ec, _, _)| (side - ec.radius).abs() < 1e-3)
                    && HEIGHTS.iter().all(|part| { let t = th_min + part * (th_max - th_min); here.iter().any(|(_, a, b)| a - 1e-3 <= t && t <= b + 1e-3) })) {
                    box_edge = box_edge.min(side);
                }
            }
        }

        if d_box.is_infinite() { // the box says nothing: the hole's own round bounds it, also one cut by a keyway or a flat
            around = own_rounds.iter().fold(around, |m, (ec, _, _)| m.max(ec.radius));
        }

        corners.retain(|(p, _, _)| norm(*p) > r + 1e-3 && towards_wall(unit(*p)));
        let mut asked = lying_rounds(h, ex, (th_min, th_max), nearest_of(h, &dist_faces), &towards_wall);
        asked.extend(sharp_edges(h, ex, (th_min, th_max), nearest_of(h, &dist_faces)));
        let own = |dist: f64, heights: [f64; 3]| heights.map(|t| own_rounds.iter().any(|(ec, a, b)| (dist - ec.radius).abs() < 1e-2 && a - 1e-3 <= t && t <= b + 1e-3));
        // four points between the hole and the edge, the last just before it, and some just behind it
        let rays = |p: V, name: &str, heights: [f64; 3]| -> Vec<V> {
            let (way, turn) = (unit(p), cross(axis, unit(p)));
            let mut behind = BESIDE_RAY.map(|a| add(scale(way, a.to_radians().cos()), scale(turn, a.to_radians().sin()))).to_vec();
            let flank = ex.planes().iter().rfind(|f| faces[f.0]["name"] == name).and_then(|(_, n, _)| {
                let (along, turned) = (cross(axis, *n), BESIDE_FLANK.to_radians());
                let aside = dot(p, along);
                (aside.abs() > 1e-3).then(|| add(scale(along, turned.cos().copysign(aside)), scale(*n, turned.sin())))
            });
            behind.push(flank.unwrap_or(way));
            heights.iter().flat_map(|t| {
                let at = add(c, scale(axis, t - dot(c, axis)));
                let behind: Vec<V> = behind.iter().map(|x| add(at, add(p, scale(*x, 1e-2)))).collect();
                along_way(h.radius_at(*t), norm(p)).into_iter().take(4).map(move |x| add(at, scale(way, x))).chain(behind)
            }).collect()
        };
        let ends: Vec<Corner> = ends.into_iter().map(|(p, name, (lo, hi))| {
            let (lo, hi) = (lo.max(th_min), hi.min(th_max));
            let heights = HEIGHTS.map(|part| lo + part * (hi - lo));
            let broken = heights.map(|t| broken_out(h, norm(p), t, std::slice::from_ref(&name), ex));
            { let points = rays(p, &name, heights); Corner { dist: norm(p), name, wall: norm(p) - h.widest(lo, hi), own: [false; 3], broken, cut: false, over: false, around: true, gaps: false, points } }
        }).collect();
        if own_rounds.is_empty() {
            dist_faces.extend(corners.into_iter().map(|(p, name, (lo, hi))| (norm(p), name, norm(p) - h.widest(lo, hi))));
        } else {
            let nearest = nearest_of(h, &dist_faces);
            let mut seen: Vec<(V, f64, f64, bool)> = Vec::new();
            for (gaps, (p, name, (lo, hi))) in buried.into_iter().map(|x| (true, x)).chain(corners.into_iter().map(|x| (false, x))) {
                let (dist, lo, hi) = (norm(p), lo.max(th_min), hi.min(th_max));
                if dist >= nearest || seen.iter().any(|s| s.3 == gaps && norm(sub(s.0, p)) < 1e-3 && (s.1 - lo).abs() < 1e-3 && (s.2 - hi).abs() < 1e-3) { continue }
                seen.push((p, lo, hi, gaps));
                let heights = HEIGHTS.map(|part| lo + part * (hi - lo));
                let broken = heights.map(|t| broken_out(h, dist, t, std::slice::from_ref(&name), ex));
                let points = rays(p, &name, heights);
                asked.push(Corner { dist, name, wall: dist - h.widest(lo, hi), own: own(dist, heights), broken, cut: false, over: false, around: true, gaps, points });
            }
        }
        if own_rounds.is_empty() { asked.extend(ends) } // with its own round: the end of a round arm on a boss, no edge
        // measured against what is certain so far; the nearest of all counts in the end
        let nearest = nearest_of(h, &dist_faces);
        let leaning = leaning_sides(h, ex, &own_rounds, nearest, &towards_wall);
        out.push(Walls { t_range: (th_min, th_max), dist_faces, asked, leaning, around, d_box, box_edge, box_unused });
    }
    out
}

/// Outer rounds that lie across the hole (design_rules `_lying_rounds`, #452): asked about where the round is widest, or where
/// a flat cuts it off before (a flat cut from a bar, #501), for holes that reach that height. A fillet along an edge touches the flat side it belongs to, which is measured already.
fn lying_rounds(h: &Hole, ex: &Extracted, span: (f64, f64), nearer_than: f64, towards_wall: &dyn Fn(V) -> bool) -> Vec<Corner> {
    let (c, axis) = (h.center, h.axis);
    // at the widest place of the round; beside a countersink the thinnest at any height the round has (#488). `dist` for a bore: where a flat cuts
    // the round off before its widest place, the round's end further away from there (#510)
    let wall = |ec: &Hole, off: f64, t: f64, sine: f64, dist: f64, high: f64| -> f64 {
        if h.cone.is_none() { return dist - h.radius }
        let half = ec.radius / sine;
        let ends = ex.faces.iter().filter(|f| ec.faces.iter().any(|n| f["name"] == n.as_str())).filter_map(|f| reach(f, ex, axis))
            .reduce(|a, b| (a.0.min(b.0), a.1.max(b.1))).unwrap_or((f64::NEG_INFINITY, f64::INFINITY));
        let (mut lo, mut hi) = (span.0.max(t - half).max(ends.0), span.1.min(t + half).min(ends.1));
        if high > t { lo = lo.max(high) } else if high < t { hi = hi.min(high) }
        // a cut that leans across the bar can meet the round above or below the whole hole: its nearest end counts
        if lo > hi { return dist - h.radius_at(if high > t { hi } else { lo }) }
        (0..17).map(|k| lo + k as f64 * (hi - lo) / 16.0)
            .map(|x| off + (ec.radius.powi(2) - ((x - t) * sine).powi(2)).max(0.0).sqrt() - h.radius_at(x)).fold(f64::INFINITY, f64::min)
    };
    let base = dot(c, axis);
    let flats: std::cell::LazyCell<Vec<(&str, V, V)>, _> = std::cell::LazyCell::new(|| ex.planes().iter().filter(|f| dot(f.1, axis).abs() > 0.1)
        .filter_map(|(i, n, p)| Some((ex.faces[*i]["name"].as_str()?, *n, *p))).collect());
    let mut out = Vec::new();
    for ec in &ex.ext {
        if parallel(axis, ec.axis, 1e-3) { continue }
        let (u, along) = (cross(axis, ec.axis), dot(axis, ec.axis));
        let sine = norm(u);
        let (u, to) = (scale(u, 1.0 / sine), sub(ec.origin, c));
        // height at which the two axes pass each other: there the round is widest
        let t = base + (dot(to, axis) - along * dot(to, ec.axis)) / sine.powi(2);
        let up = scale(sub(axis, scale(ec.axis, along)), 1.0 / sine); // the hole's direction, across the round's axis
        for way in [1.0, -1.0] {
            let (side, off) = (scale(u, way), way * dot(to, u));
            // the round lies between `off` and a radius more from the bore: all of it too far away, or all of it within the bore
            if h.cone.is_none() && (off >= nearer_than - 1e-3 || off + ec.radius <= h.radius + 1e-3) { continue }
            let round = |x: f64| off + (ec.radius.powi(2) - ((x - t) * sine).powi(2)).max(0.0).sqrt();
            let whole = span.0 - 1e-2 <= t && t <= span.1 + 1e-2;
            if !whole && h.cone.is_some() && towards_wall(side) { // a countersink that ends before the widest place is thinnest at its rim (#510)
                let up_there = span.0 + span.1 > 2.0 * t;
                let high = if up_there { span.1.min(t + ec.radius / sine) } else { span.0.max(t - ec.radius / sine) };
                let (dist, r, more) = (round(high), h.radius_at(high), if up_there { -1e-2 } else { 1e-2 });
                let foot = add(ec.origin, add(scale(side, dist - off), scale(up, (high - t) * sine)));
                let broken = broken_out(h, dist, high, &ec.faces, ex) && arcs_face(&ec.arcs, foot, ec.origin, ec.axis);
                // on a round bar the rim is sharp and lies on the round itself: only one that begins in a flat has a wall there
                let flat_rim = flats.iter().any(|f| h.faces.iter().any(|n| ex.edges_of(n).any(|e| edge_touches(e["name"].as_str().unwrap_or(""), f.0))));
                if flat_rim && span.0 - 1e-6 <= high && high <= span.1 + 1e-6 && (dist > r + 1e-3 || broken) {
                    let points = along_way(h.radius_at(high + more), round(high + more)).map(|x| add(c, add(scale(side, x), scale(axis, high + more - base)))).to_vec();
                    out.push(Corner { dist: round(t), name: ec.faces[0].clone(), wall: dist - r, own: [false; 3], broken: [broken; 3], cut: false, over: false, around: false, gaps: false, points });
                }
            }
            // `level`: the height at a distance from the hole's axis
            // `thin`: how near the round comes to a bore's axis at its other end; `over`: the flat cuts the round off beyond its widest place,
            // seen from the hole, so that place counts (#514)
            let mut ask = |high: f64, level: &dyn Fn(f64) -> f64, cut: bool, last: bool, thin: f64, over: bool| {
                let (dist, r) = (round(if over { t } else { high }), h.radius_at(high));
                let foot = add(ec.origin, add(scale(side, dist - off), scale(up, (high - t) * sine)));
                let broken = last && !over && broken_out(h, dist, high, &ec.faces, ex) && arcs_face(&ec.arcs, foot, ec.origin, ec.axis);
                // the flat of a cut bar can be nearer than a side that is nearer than the bar's widest place (mechvane/mechvane#7)
                let beside = if over { dist.min(thin) } else { dist };
                if !broken && (beside <= r + 1e-3 || beside >= nearer_than - 1e-3) || !towards_wall(side) { return }
                let away = if high >= t { 1e-2 } else { -1e-2 }; // the body can end at that very height; first away from the widest place
                let points = [away, -away].into_iter().flat_map(|more| {
                    let (mut r, far) = (h.radius_at(high + more), round(high + more));
                    if cut && h.cone.is_some() { // where a countersink ends along a cut that leans across the bar
                        let (mut near, mut end) = (0.0, far);
                        for _ in 0..30 {
                            r = (near + end) / 2.0;
                            if r < h.radius_at(level(r) + more) { near = r } else { end = r }
                        }
                    }
                    along_way(r, far).map(|x| add(c, add(scale(side, x), scale(axis, level(x) + more - base))))
                }).collect();
                out.push(Corner { dist, name: ec.faces[0].clone(), wall: wall(ec, off, t, sine, dist.min(thin), if over { t } else { high }), own: [false; 3], broken: [broken; 3], cut, over, around: false, gaps: false, points });
            };
            if whole { ask(t, &|_| t, false, true, f64::INFINITY, false) }
            let mut cuts = Vec::new();
            if ec.faces.iter().any(|n| is_blend(n)) { continue }
            for (name, n, p) in flats.iter() { // cut off before it gets that wide
                let level = move |x: f64| base + dot(sub(*p, add(c, scale(side, x))), *n) / dot(axis, *n);
                // the flat meets the round at x from its axis: x^2 + (sine * (rise + slope * x))^2 = radius^2
                let (slope, rise) = (level(1.0) - level(0.0), level(off) - t);
                let k = 1.0 + (sine * slope).powi(2);
                let root = k * ec.radius.powi(2) - (sine * rise).powi(2);
                if root < 0.0 { continue }
                for sign in [1.0, -1.0] {
                    let x = (-sine.powi(2) * rise * slope + sign * root.sqrt()) / k;
                    let high = level(off + x);
                    let near = (high - level(0.0)).abs() + 1e-2; // `span` comes from the ends of the hole's rims: on a leaning flat anywhere on it
                    let here = x > 0.0 && (high - t).abs() > 1e-6 && (high - t).abs() < ec.radius / sine && span.0 - near <= high && high <= span.1 + near;
                    if here && ec.faces.iter().any(|f| ex.edges_of(f).any(|e| edge_touches(e["name"].as_str().unwrap_or(""), name))) { cuts.push((high, level, *name)) }
                }
            }
            let nearest = cuts.iter().map(|x| (x.0 - t).abs()).fold(f64::INFINITY, f64::min);
            let middle = (span.0 + span.1) / 2.0;
            for (high, level, _) in &cuts {
                if !whole && (high - t) * (middle - t) < 0.0 { ask(*high, level, true, true, f64::INFINITY, true) }
            }
            let entered = |flat: &str| h.faces.iter().any(|f| ex.edges_of(f).any(|e| edge_touches(e["name"].as_str().unwrap_or(""), flat)));
            // a bore past the widest place, through a flat square to it: the wall is thinnest at the flat. No more than 0.5 mm thinner per mm along
            // the bore, as in `thin_radial_walls`: beyond that the rim is as sharp as on any round bar (mechvane/mechvane#7)
            for (high, level, name) in cuts.iter().filter(|_| whole && h.cone.is_none()) {
                let gentle = sine.powi(2) * (high - t).abs() <= 0.5 * (round(*high) - off);
                if gentle && round(*high) > h.radius + 1e-3 && flats.iter().any(|f| f.0 == *name && dot(f.1, axis).abs() > 0.999) && entered(name) {
                    ask(*high, level, true, true, round(*high), true)
                }
            }
            // the ends of what is left of the round on this side, at the flats the bore goes through and where it does not break out through the round.
            // Not where the bar has its widest place beside the bore: the loop above has the flats that count there
            let left = if whole { f64::INFINITY } else {
                cuts.iter().filter(|x| (x.0 - t) * (middle - t) > 0.0 && entered(x.2)).map(|x| round(x.0)).filter(|x| *x > h.radius + 1e-3).fold(f64::INFINITY, f64::min)
            };
            for (high, level, _) in &cuts { // a countersink broken out at the far flat of a bar says nothing about its widest place
                ask(*high, level, true, !whole && (high - t).abs() <= nearest + 1e-6, left, false);
            }
        }
    }
    out
}

/// design_rules._land: the land a bore at an angle leaves on a flat face (normal `n`, point `at`) up to an edge of it: distance of the bore's
/// middle and of its rim to the edge, the point of the rim and the one of the edge (#566). The rim is an ellipse: the bore can run askew to the edge.
fn land_beside(h: &Hole, n: V, at: V, start: V, end: V) -> (f64, f64, V, V) {
    let axis = h.axis;
    let lean = dot(axis, n);
    let mid = add(h.center, scale(axis, dot(sub(at, h.center), n) / lean));
    let (r, along) = (h.radius_at(dot(mid, axis)), unit(sub(end, start)));
    let flat = sub(axis, scale(n, lean)); // the axis as seen on the face
    let foot = add(start, scale(along, dot(sub(mid, start), along)));
    let across = norm(sub(foot, mid));
    if across < 1e-6 { return (0.0, 0.0, mid, mid) }
    let to = unit(sub(foot, mid));
    let reach = r * (1.0 + (dot(to, axis) / lean).powi(2)).sqrt();
    let rim = add(mid, scale(add(to, scale(flat, dot(to, axis) / lean.powi(2))), r * r / reach));
    let foot = add(rim, scale(to, across - reach));
    let (t, length) = (dot(sub(foot, start), along), norm(sub(end, start)));
    if (-1e-6..=length + 1e-6).contains(&t) { return (across, across - reach, rim, foot) }
    // the edge ends before: up to its end
    let foot = if t < 0.0 { start } else { end };
    let (to, across) = (unit(sub(foot, mid)), norm(sub(foot, mid)));
    let reach = r / (1.0 - dot(to, axis).powi(2)).sqrt();
    (across, across - reach, add(mid, scale(to, reach)), foot)
}

/// design_rules._before_ridge: what is left between the end of a blind hole and the ridge before it: the wall, the point of the rim and the way from
/// there, square to the face `far` it does not go through; to the edge where that way would end beyond it (#566). None: no wall.
fn before_ridge(end: V, axis: V, r: f64, edge: V, far: V, entry: V) -> Option<(f64, V, V)> {
    let rim_at = |out: V, reach: f64| {
        let rim = add(end, scale(out, reach));
        let (above, steep) = (dot(sub(rim, edge), entry), dot(out, entry));
        // where the hole is open up to the face it goes through: from that face on
        if above > -1e-3 && steep > 1e-3 { sub(rim, scale(out, (above + 1e-3) / steep)) } else { rim }
    };
    let flat = sub(far, scale(axis, dot(far, axis)));
    if norm(flat) > 1e-9 {
        let rim = rim_at(unit(flat), r);
        let wall = dot(sub(edge, rim), far);
        if wall <= 1e-3 { return None }
        if dot(sub(add(rim, scale(far, wall)), edge), entry) <= 0.0 { return Some((wall, rim, far)) }
    }
    let to = sub(edge, end);
    let side = sub(to, scale(axis, dot(to, axis)));
    let rim = rim_at(unit(side), r.min(norm(side)));
    let way = sub(edge, rim);
    // asked just below the surface: the way can run along the face the hole goes through
    Some((norm(way), sub(rim, scale(unit(add(entry, far)), 1e-3)), unit(way)))
}

/// design_rules._sharp_edges: edges beside the hole where a top and a floor meet that lean too much to be sides of it: the material ends in a
/// wedge there (#514); asked about half way between the two faces. Also on the open side of an open round: a leaning floor can open a bore half
/// way down that is closed all round at its top. A steeper face is no side either where the hole goes through it: a wedge of up to 84 degrees
/// counts there when the hole reaches the height of its edge (mechvane/mechvane#7), and an edge of any angle when the hole goes through both of
/// its faces (#563). At an edge of 90 degrees and more one face is enough where the hole leans about as much against both (`CORNER_LEAN_DEG`): a
/// bore at an angle that leaves the floor beside the edge, a blind hole or a step that ends below a ridge (#566). Where such a bore runs
/// towards the edge, both faces lie at its end: the land between its rim and the edge counts, measured on the face it leaves through.
fn sharp_edges(h: &Hole, ex: &Extracted, span: (f64, f64), nearer_than: f64) -> Vec<Corner> {
    let (c, axis) = (h.center, h.axis);
    let base = dot(c, axis);
    let (lean_max, wedge_min, corner_lean) = (LEAN_MAX_DEG.to_radians().sin(), WEDGE_MIN_DEG.to_radians().sin(), CORNER_LEAN_DEG.to_radians().sin());
    let planes = ex.planes();
    // lean, and whether the hole goes through it
    let mut leans: Vec<(f64, bool)> = planes.iter().map(|x| (dot(x.1, axis), false)).collect();
    if !leans.iter().any(|x| (LAND_LEAN..=1.0 - 1e-6).contains(&x.0.abs())) { return Vec::new() } // nothing leans
    for i in ex.edge_ids(&h.faces).into_iter().flat_map(|e| &ex.beside[e]) {
        if let Ok(k) = planes.binary_search_by_key(i, |x| x.0) { leans[k].1 = leans[k].0.abs() > wedge_min }
    }
    // name, lean, normal, point, whether the hole goes through it
    let flat = |k: usize| -> (&str, f64, V, V, bool) {
        let (i, n, p) = planes[k];
        (ex.faces[i]["name"].as_str().unwrap_or(""), leans[k].0, n, p, leans[k].1)
    };
    let along = unit(axis);
    let mut out = Vec::new();
    for FlatEdge { edge, names, middle, half } in ex.flat_edges() {
        let e = &ex.ends[*edge];
        // "~2" at the end: one of the pieces of an edge that a notch cuts in two
        let mut of = names.iter().filter_map(|of| of.iter().flatten().copied().find(|k| leans[*k].0.abs() >= LAND_LEAN));
        let (Some(k0), Some(k1), None) = (of.next(), of.next(), of.next()) else { continue };
        // first what costs little: every hole looks at every edge (mechvane/mechvane#11)
        let ((lean0, gone0), (lean1, gone1)) = (leans[k0], leans[k1]);
        let (one, land) = (gone0 != gone1, lean0 * lean1 > 0.0);
        if !gone0 && !gone1 && (land || lean0.abs() < lean_max || lean1.abs() < lean_max) { continue } // both are beside the hole
        // All of the edge is further away than a side. The land up to it is no nearer: its rim lies on the bore. But what is left before a
        // ridge can be thinner than the way to the edge, so one that could be at an end of the hole is looked at
        if off_line(sub(*middle, c), along) - half >= nearer_than {
            let height = dot(*middle, axis);
            if !one || land || [span.0, span.1].iter().all(|end| (height - end).abs() > RIDGE_NEAR + half + 1e-3) { continue }
        }
        let two = [k0, k1].map(flat);
        let gone: Vec<_> = two.iter().filter(|f| f.4).collect();
        let corner = dot(two[0].2, two[1].2);
        let land = two[0].1 * two[1].1 > 0.0;
        // an edge blunter than that of a chamfer, or no bore at an angle
        if land && (gone.len() != 1 || corner > CHAMFER_MAX
            || gone[0].1.abs() > (if corner <= 0.45 { LAND_FACE_DEG } else { LAND_CHAMFER_DEG }).to_radians().cos()) { continue }
        let Some((start, end)) = e.both() else { continue };
        let (a, b) = (sub(start, c), sub(end, c));
        let (ta, tb) = (dot(a, axis), dot(b, axis));
        let (a, way) = (sub(a, scale(axis, ta)), sub(sub(b, a), scale(axis, tb - ta)));
        let part = if dot(way, way) > 1e-12 { (-dot(a, way) / dot(way, way)).clamp(0.0, 1.0) } else { 0.0 };
        let (to, height) = (add(a, scale(way, part)), base + ta + part * (tb - ta));
        let (mut dist, r) = (norm(to), h.radius_at(height));
        // a blind hole that ends about below a ridge, behind it or a little before it: what is left there is the way
        // from its end square to the face it does not go through, or to the edge
        let up = height > (span.0 + span.1) / 2.0;
        let short = (height - span.1).max(span.0 - height).max(0.0);
        let ends = gone.len() == 1 && !land && (gone[0].1 < 0.0) == up
            && (height - if up { span.1 } else { span.0 }).abs() <= if short > 0.0 { RIDGE_NEAR } else { r.max(RIDGE_NEAR) };
        let mut left = None;
        if ends && short > 0.0 && dist > 1e-3 {
            let end = add(c, scale(axis, if up { span.1 } else { span.0 } - base));
            let edge = add(add(c, to), scale(axis, height - base));
            left = before_ridge(end, axis, r, edge, two[usize::from(two[0].0 == gone[0].0)].2, gone[0].2);
            let Some((wall, ..)) = left else { continue };
            dist = r + wall;
        }
        let steep = |f: &(&str, f64, V, V, bool)| f.1.abs() < lean_max;
        let through = two.iter().any(|f| steep(f));
        if through && !land && !ends && gone.len() < 2 && (gone.is_empty()
            || if corner > -wedge_min { two[0].1.abs().min(two[1].1.abs()) < corner_lean } else { two.iter().any(|f| steep(f) && !f.4) }) {
            continue // a corner the hole passes, a chamfer or a drafted side beside it
        }
        if dist < 1e-3 || dist >= nearer_than - 1e-3 && !land { continue }
        let side = unit(to);
        let level = |x: f64, f: &(&str, f64, V, V, bool)| base + dot(sub(f.3, add(c, scale(side, x))), f.2) / f.1;
        if land {
            let face = gone[0];
            let (across, wall, rim, foot) = land_beside(h, face.2, face.3, start, end);
            if wall > 1e-3 && across.min(wall + r) < nearer_than - 1e-3 { // the rim reaches further than the radius: beside a nearer side the land can be thinner
                let (into, way) = (scale(axis, -3e-3 * face.1.signum()), unit(sub(foot, rim)));
                let points = along_way(0.0, wall).map(|x| add(rim, add(scale(way, x), into))).to_vec();
                out.push(Corner { dist: across, name: face.0.to_string(), wall, own: [false; 3], broken: [false; 3], cut: false, over: false, around: false, gaps: false, points });
            }
            continue
        }
        let near = if through { // the hole can leave a face before it is beside the edge: at its upper end a face that looks up, at its lower one a face that looks down
            let end = if height > span.1 { 1.0 } else { -1.0 };
            if gone.iter().any(|f| f.1 * end > 0.0) { f64::INFINITY } else if ends { r.max(RIDGE_NEAR) + 1e-2 } else { 1e-2 }
        } else { two.iter().map(|f| (level(r, f) - height).abs()).fold(if ends { RIDGE_NEAR } else { 0.0 }, f64::max) + 1e-2 };
        if !(span.0 - near <= height && height <= span.1 + near) { continue }
        let broken = broken_out(h, dist, height, &[two[0].0.to_string(), two[1].0.to_string()], ex);
        if dist <= r + 1e-3 && !broken { continue }
        let points = if let Some((wall, rim, way)) = left {
            along_way(0.0, wall).map(|x| add(rim, scale(way, x))).to_vec()
        } else { along_way(r, dist).map(|x| add(c, add(scale(side, x), scale(axis, (level(x, &two[0]) + level(x, &two[1])) / 2.0 - base)))).to_vec() };
        out.push(Corner { dist, name: two[0].0.to_string(), wall: dist - r, own: [false; 3], broken: [broken; 3], cut: false, over: false, around: false, gaps: false, points });
    }
    out
}

/// Sides leaning up to 45 degrees against a hole (design_rules LEAN_MAX); flatter ones are tops and floors.
const LEAN_MAX_DEG: f64 = 45.5;
/// A drafted wall leans up to 15 degrees, a chamfer more (design_rules DRAFT_MAX).
const DRAFT_MAX_DEG: f64 = 15.0;
/// A face the hole goes through is its top or floor from 6 degrees on: a wedge of up to 84 degrees (design_rules WEDGE_MIN).
const WEDGE_MIN_DEG: f64 = 5.99;
/// Both faces of an edge a hole passes at an angle: a side it leans against less is measured as a side (design_rules CORNER_LEAN, #566).
const CORNER_LEAN_DEG: f64 = 40.0;
/// A bore that leans by 3 degrees and more can leave a face nearer to its edge than it passes the side there (design_rules LAND_LEAN, LAND_FACE, #566).
const LAND_LEAN: f64 = 0.02;
const LAND_FACE_DEG: f64 = 3.0;
/// mm: a blind hole that ends this much before a ridge is still measured to it (design_rules RIDGE_NEAR, #566).
const RIDGE_NEAR: f64 = 3.0;
/// Cosine between the normals: the land up to a chamfer of 45 degrees counts too, for a bore that leans by 15 degrees and more
/// (design_rules CHAMFER_MAX, LAND_CHAMFER, #566).
const CHAMFER_MAX: f64 = 0.72;
const LAND_CHAMFER_DEG: f64 = 15.0;

/// design_rules._leaning_sides.is_chamfer: the edge between a side and the face above or below it, broken: at most 2 mm high or half
/// of the two. The hole or its countersink breaking out through the side is no such face (#488).
fn is_chamfer(h: &Hole, f: &Value, ex: &Extracted, axis: V, lean: f64, height: f64, end: f64) -> bool {
    if lean <= DRAFT_MAX_DEG.to_radians().sin() { return false }
    let name = f["name"].as_str().unwrap_or_default();
    let level = |p: &Option<V>| p.is_some_and(|p| (dot(p, axis) - end).abs() < 1e-3);
    // the edges of the face at that height, and what lies behind them
    let at_end = ex.edge_ids(&[name.to_string()]).into_iter().filter(|e| level(&ex.ends[*e].start) && level(&ex.ends[*e].end));
    at_end.flat_map(|e| ex.beside[e].iter().map(|o| &ex.faces[*o])).any(|o| {
        let on = o["name"].as_str().unwrap_or_default();
        let turned = cyl_of(o).map(|c| c.axis).or_else(|| cone_of(o).map(|c| c.axis));
        let side = match turned {
            Some(a) => parallel(axis, a, 1e-3),
            None => v(&o["plane_normal"]).is_some_and(|n| dot(n, axis).abs() < LEAN_MAX_DEG.to_radians().sin()),
        };
        on != name && side && !on.contains(":csink:") && !h.faces.iter().any(|x| x == on)
            && {
                let (lo, hi) = ex.ends_of(on).flat_map(|e| [e.start, e.mid, e.end]).flatten()
                    .fold((f64::INFINITY, f64::NEG_INFINITY), |m, p| (m.0.min(dot(p, axis)), m.1.max(dot(p, axis))));
                height <= (hi - lo).max(2.0) + 1e-3
            }
    })
}

/// A conical face as model.faces reports it.
/// `widest`: its largest radius, endless until `Extracted::cones` knows its edges.
pub struct Cone { pub apex: V, pub axis: V, half_deg: f64, pub widest: f64 }

pub fn cone_of(f: &Value) -> Option<Cone> {
    let c = &f["cone"];
    Some(Cone { apex: v(&c["apex"])?, axis: unit(v(&c["axis"])?), half_deg: c["half_angle_deg"].as_f64()?, widest: f64::INFINITY })
}

/// design_rules._cone_radius: radius at the height t (point times axis) along `axis`, a direction of its own axis.
pub fn cone_radius(c: &Cone, axis: V, t: f64) -> f64 { (t - dot(c.apex, axis)).abs() * c.half_deg.to_radians().tan() }

/// design_rules._leaning_sides: sides that lean against the hole (a drafted wall, a conical rim around it), measured across the
/// hole's axis (#477). One beside more than half of the hole (a quarter, up to 15 degrees) counts where it comes closest, a lower one and
/// a chamfer along the edge of a side at its outer end; one within 5.7 degrees always, like a side along the hole.  One without points counts without asking.
/// The wall is as thick as there; beside a hole that is all countersink (#488) its thinnest at any height counts, both sides lean.
fn leaning_sides(h: &Hole, ex: &Extracted, own_rounds: &[(&Hole, f64, f64)], nearer_than: f64,
                 towards_wall: &dyn Fn(V) -> bool) -> Vec<Corner> {
    let Extracted { faces, .. } = ex;
    let (c, axis) = (h.center, h.axis);
    let on_axis = |t: f64| add(c, scale(axis, t - dot(c, axis)));
    let rims: Vec<(&Value, &Ends)> = h.faces.iter().flat_map(|n| ex.edges_of(n).zip(ex.ends_of(n))).collect();
    // the middles too: a rim all round has one point as its start and end
    let span = rims.iter().flat_map(|(_, e)| [e.start, e.mid, e.end]).flatten()
        .fold((f64::INFINITY, f64::NEG_INFINITY), |m, p| (m.0.min(dot(p, axis)), m.1.max(dot(p, axis))));
    let along = unit(axis);
    let own_cones: Vec<&Cone> = ex.leaning().iter().filter_map(|i| Some((&faces[*i], ex.cones()[*i].as_ref()?)))
        .filter(|(f, k)| off_line(sub(c, k.apex), along) < 0.05 && parallel(axis, k.axis, 1e-3) && (h.cone.is_none() || !f["name"].as_str().unwrap_or("").contains(":csink:side")))
        .map(|x| x.1).collect();
    let mut planes = ex.planes().iter().zip(ex.outlines()).peekable();
    let mut asked = Vec::new();
    for &i in ex.leaning() {
        let f = &faces[i];
        // first what costs little: a body with 200 countersinks has a thousand faces for each of its holes
        let (plane, outline) = planes.next_if(|x| x.0.0 == i).map(|(x, o)| ((x.1, x.2), o)).unzip();
        let cone = ex.cones()[i].as_ref();
        if plane.map_or(cone.is_none(), |(n, _)| { let lean = dot(n, axis).abs(); lean <= 1e-3 || lean >= LEAN_MAX_DEG.to_radians().sin() }) { continue }
        if let Some(o) = outline {
            let to = sub(o.middle, c);
            let height = dot(o.middle, axis);
            if height - o.size > span.1 || height + o.size < span.0 { continue } // above or below
            if o.simple && off_line(to, along) - o.size >= nearer_than + 1e-2 { continue } // all of it is further away than another side
        }
        let lines = &ex.lines()[i];
        if let Some(k) = cone.filter(|_| plane.is_none()) { // a cone the hole's axis lies outside of at every height looks away from it: another hole's countersink
            if off_line(sub(c, k.apex), along) > k.widest + 0.05 || !parallel(axis, k.axis, 1e-3) { continue }
        }
        if truthy(&f["cylinder"]) { continue }
        let name = f["name"].as_str().unwrap_or_default();
        let beside: Vec<&Ends> = rims.iter().filter(|(e, _)| edge_touches(e["name"].as_str().unwrap_or(""), name)).map(|x| x.1).collect();
        let whole = |e: &Ends| e.both().is_some_and(|(a, b)| norm(sub(a, b)) < 1e-6);
        if lines.is_empty() || beside.iter().any(|e| whole(e)) { continue } // a whole rim on the face: the hole enters there
        let lean_of: f64; // sine of the angle to the axis
        let mut flat_along: Option<V> = None;
        // from the axis to the nearest point of the face at a height, and whether the hole is on the material's side of it there
        let side: Box<dyn Fn(f64) -> (V, bool)> = if let Some((n, p)) = plane {
            let lean = dot(n, axis);
            let flat = (1.0 - lean * lean).sqrt();
            let across = scale(sub(n, scale(axis, lean)), 1.0 / flat);
            let along = cross(axis, across);
            (lean_of, flat_along) = (lean.abs(), Some(along));
            Box::new(move |t| {
                let off = dot(n, sub(p, on_axis(t)));
                let mut cut = (f64::INFINITY, f64::NEG_INFINITY);
                for (a, b) in lines {
                    let (ta, tb) = (dot(*a, axis), dot(*b, axis));
                    if (tb - ta).abs() > 1e-6 && ta.min(tb) - 1e-6 <= t && t <= ta.max(tb) + 1e-6 {
                        let u = dot(sub(add(*a, scale(sub(*b, *a), (t - ta) / (tb - ta))), c), along);
                        cut = (cut.0.min(u), cut.1.max(u));
                    }
                }
                let aside = if cut.0.is_finite() { cut.0.max(cut.1.min(0.0)) } else { 0.0 };
                (add(scale(across, off / flat), scale(along, aside)), off >= -1e-4)
            })
        } else if let Some(k) = cone.filter(|k| k.half_deg < LEAN_MAX_DEG && parallel(axis, k.axis, 1e-3)) {
            let off = sub(c, k.apex);
            let off = sub(off, scale(axis, dot(off, axis)));
            if norm(off) < 0.05 { continue } // around the hole itself: a wall, no edge
            lean_of = k.half_deg.to_radians().sin();
            Box::new(move |t| {
                let radius = cone_radius(k, axis, t);
                (scale(unit(off), radius - norm(off)), radius >= norm(off) - 1e-4)
            })
        } else { continue };
        let (lo, hi) = lines.iter().flat_map(|(a, b)| [a, b]).fold((f64::INFINITY, f64::NEG_INFINITY), |m, p| (m.0.min(dot(*p, axis)), m.1.max(dot(*p, axis))));
        let whole = (lo, hi);
        let (lo, hi) = (lo.max(span.0), hi.min(span.1));
        if hi - lo < 1e-3 || !side(lo).1 || !side(hi).1 { continue } // above or below, or the hole enters through it
        let (near, far) = if norm(side(hi).0) < norm(side(lo).0) { (hi, lo) } else { (lo, hi) };
        let end = if far == hi { whole.1 } else { whole.0 };
        // wherever it is measured, it is further away than another side
        if [near, far, end].iter().all(|t| norm(side(*t).0) >= nearer_than - 1e-3) { continue }
        let share = if lean_of <= DRAFT_MAX_DEG.to_radians().sin() { 0.25 } else { 0.5 };
        let at = if is_chamfer(h, f, ex, axis, lean_of, whole.1 - whole.0, end) { end }
            else if hi - lo > share * (span.1 - span.0) + 1e-3 { near } else { far };
        let way = side(at).0;
        let dist = norm(way);
        if dist >= nearer_than - 1e-3 || dist == 0.0 || !towards_wall(unit(way)) { continue }
        let r = h.radius_at(at);
        let wall = if h.cone.is_none() { dist - r } else {
            (0..9).map(|k| lo + k as f64 * (hi - lo) / 8.0).map(|t| norm(side(t).0) - h.radius_at(t)).fold(f64::INFINITY, f64::min)
        };
        if dist <= r + if h.cone.is_some() { 0.05 } else { 0.02 } {
            if !beside.is_empty() || h.cone.is_some() && dist > r { asked.push(Corner { dist, name: name.to_string(), wall, own: [false; 3], broken: [false; 3], cut: false, over: false, around: false, gaps: false, points: Vec::new() }) }
            continue
        }
        let inner = at + ((hi - lo) / 2.0).min(0.02).copysign(lo + hi - 2.0 * at); // just inside the face, not on its rim
        let to = side(inner).0;
        let reach = norm(to);
        // it begins on the hole's own round: a rib, no edge
        if own_rounds.iter().any(|(ec, a, b)| (reach - ec.radius).abs() < 0.02 && a - 1e-3 <= inner && inner <= b + 1e-3)
            || own_cones.iter().any(|k| (reach - cone_radius(k, axis, inner)).abs() < 0.02) { continue }
        if lean_of < 0.1 && flat_along.is_some_and(|along| own_rounds.is_empty() || dot(to, along).abs() <= 1e-3) {
            asked.push(Corner { dist, name: name.to_string(), wall, own: [false; 3], broken: [false; 3], cut: false, over: false, around: false, gaps: false, points: Vec::new() });
            continue
        }
        asked.push(Corner { dist, name: name.to_string(), wall, own: [false; 3], broken: [false; 3], cut: false, over: false, around: false, gaps: false,
                            points: along_way(h.radius_at(inner), reach).map(|x| add(on_axis(inner), scale(unit(to), x))).to_vec() });
    }
    asked
}

/// Distances from the axis: four between the hole and an edge at `dist`, the last just before it, and one just behind it.
pub fn along_way(r: f64, dist: f64) -> [f64; 5] {
    [r + 0.25 * (dist - r), r + 0.5 * (dist - r), r + 0.75 * (dist - r), dist - 1e-2, dist + 1e-2]
}

/// The copies of a pattern have axes that differ in the last digits, by up to this much in each coordinate.
const SAME_WAY: f64 = 1e-13;

/// design_rules._box_side_beside: whether the body reaches this side of its bounding box beside the hole, not only above or below it
/// (a shoulder further down a shaft, #477). True when nothing known touches the side. What touches it is measured once per axis, not for
/// every hole: the top of a plate with all its rims took most of the run (mechvane/mechvane#11).
fn box_side_beside(i: usize, sign: f64, lim: f64, axis: V, span: (f64, f64), ex: &Extracted) -> bool {
    let mut sides = ex.box_sides.borrow_mut();
    let side = sides.entry((i, sign > 0.0)).or_insert_with(|| touching_side(i, sign, lim, ex));
    if side.rounds.iter().any(|k| !parallel(axis, ex.ext[*k].axis, 1e-3)) || side.rounds.is_empty() && side.faces.is_empty() { return true }
    let shared = |known: &[(f64, f64)]| known.iter().fold(f64::NEG_INFINITY, |m, (lo, hi)| m.max(hi.min(span.1) - lo.max(span.0)));
    let close = |x: &V| (0..3).all(|k| (x[k] - axis[k]).abs() <= SAME_WAY);
    let measured = || side.along.iter().filter_map(|(way, known)| Some((way, known.as_ref()?)));
    if let Some((way, known)) = measured().find(|x| *x.0 == axis).or_else(|| measured().find(|x| close(x.0))) {
        // `reach` along the two differs by less than this: a point's height by 3e-13 of its distance from the origin, a whole circle's half
        // height by its radius times the root of twice the change of the cosine. Closer calls are measured
        let unsure = if *way == axis { 0.0 } else { 2e-6 * ex.size };
        let most = shared(known);
        if unsure == 0.0 || (most - 1e-3).abs() > unsure { return most >= 1e-3 }
    }
    // the first hole along this axis: one range that is wide enough says it, so holes that all lean in ways of their own do not measure everything
    if !side.along.iter().any(|x| close(&x.0)) {
        let enough = |lo: f64, hi: f64| hi.min(span.1) - lo.max(span.0) >= 1e-3;
        if side.faces.iter().any(|f| reach_until(&ex.faces[*f], ex, axis, enough).is_some_and(|(lo, hi)| enough(lo, hi))) {
            side.along.push((axis, None));
            return true
        }
    }
    let mut known: Vec<(f64, f64)> = side.rounds.iter().map(|k| { let ec = &ex.ext[*k]; axial_range(ex, &ec.faces, axis, ec.center, ec.length) })
        .chain(side.faces.iter().filter_map(|f| reach(&ex.faces[*f], ex, axis))).collect();
    known.sort_by(|a, b| a.0.total_cmp(&b.0).then(a.1.total_cmp(&b.1)));
    known.dedup();
    let most = shared(&known);
    side.along.push((axis, Some(known)));
    most >= 1e-3
}

/// The outer rounds and the faces that touch this side of the bounding box.
fn touching_side(i: usize, sign: f64, lim: f64, ex: &Extracted) -> BoxSide {
    let mut way = [0.0; 3];
    way[i] = sign;
    let rounds = ex.ext.iter().enumerate().filter(|(_, ec)| ec.axis[i].abs() < 1e-3 && (ec.origin[i] + sign * ec.radius - lim).abs() < 1e-3
        && arcs_face(&ec.arcs, add(ec.origin, way), ec.origin, ec.axis)).map(|x| x.0).collect();
    let spans = ex.spans.get_or_init(|| ex.faces.iter().map(|f| [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]].map(|w| reach(f, ex, w))).collect());
    let faces = spans.iter().enumerate().filter(|(_, s)| s[i].is_some_and(|(lo, hi)| ((if sign > 0.0 { hi } else { lo }) - lim).abs() < 1e-3)).map(|x| x.0).collect();
    BoxSide { rounds, faces, along: Vec::new() }
}

/// The nearest wall of one hole and the wall thickness to it.
fn closest(ex: &Extracted, h: &Hole, found: Walls) -> Distances {
    let Walls { t_range: (th_min, th_max), dist_faces, around, mut d_box, box_edge, box_unused, .. } = found;
    let Extracted { ext, .. } = ex;
    let (c, r, axis, closed) = (h.center, h.radius, h.axis, h.closed_side);
    let towards_wall = |dir: V| closed.is_none_or(|cs| dot(dir, cs) > 0.1);
    // a tube, bush or boss: the bounding box touches the round itself or, across a tilted axis, means nothing. The round is no
    // edge a screw could break out to, only its wall counts; flat faces count as ever
    let tilted = axis.iter().fold(0.0_f64, |m, x| m.max(x.abs())) < 0.9999;
    let tube = around > 0.0 && (d_box <= around + 1e-3 || d_box.is_infinite() || tilted);
    if tube { d_box = around }
    let face_dist = dist_faces.iter().fold(f64::INFINITY, |m, x| m.min(x.0));

    // Python's min() keeps the first of equal distances
    let (min_dist, nearest) = match dist_faces.iter().fold(None::<&Side>, |best, x| match best {
        Some(b) if b.0 <= x.0 => Some(b),
        _ => Some(x),
    }) {
        Some((dist, f, _)) => (dist.min(d_box), f.clone()),
        None => (d_box, "bbox".to_string()),
    };
    if min_dist.is_infinite() { return Distances { t_range: (th_min, th_max), dist: None } }

    // wall thickness to the edge, narrowed by hollow cylinders (a dome: outer radius minus the hole radius)
    // a wall can be thinner than where its distance counts (#510)
    let mut w_edge = dist_faces.iter().fold(min_dist - r, |m, x| m.min(x.2)).max(0.0);
    if h.cone.is_some() { // its own round is measured below; the box is never nearer than the side at the widest place
        let to_box = if tube { f64::INFINITY } else { d_box - h.widest(f64::NEG_INFINITY, f64::INFINITY) };
        w_edge = dist_faces.iter().fold(to_box, |m, x| m.min(x.2)).max(0.0);
    }
    let mut w_face = nearest.clone();
    for ec in ext.iter() {
        if !parallel(axis, ec.axis, 1e-3) { continue }
        let d_axes = dist_to_line(c, ec.origin, ec.axis);
        if d_axes - ec.radius - h.widest(f64::NEG_INFINITY, f64::INFINITY) >= w_edge { continue } // no thinner wall, at any height
        let (te_min, te_max) = axial_range(ex, &ec.faces, axis, ec.center, ec.length);
        if te_max.min(th_max) - te_min.max(th_min) < 1e-3 { continue }
        if d_axes >= 0.05 {
            if !arcs_face(&ec.arcs, c, ec.origin, ec.axis) { continue }
            let to = sub(ec.center, c);
            if !towards_wall(unit(sub(to, scale(axis, dot(to, axis))))) { continue }
        }
        if d_axes < 0.05 && ec.radius <= r + 1e-4 { continue } // a pin standing in the hole
        let widest = h.widest(te_min, te_max);
        let w_cyl = if d_axes < 0.05 { (ec.radius - widest).max(0.0) }
            else if d_axes + r <= ec.radius + 1e-4 { (ec.radius - d_axes - widest).max(0.0) }
            else { (d_axes - ec.radius - widest).max(0.0) };
        if w_cyl < w_edge { w_edge = w_cyl; w_face = ec.faces[0].clone(); }
    }
    let edge_dist = if tube { face_dist } else { face_dist.min(box_edge) };
    let nearest = if edge_dist < face_dist - 1e-3 { "bbox".to_string() } else { nearest };
    Distances { t_range: (th_min, th_max), dist: Some(Dist { edge_dist, nearest, w_edge, at_csink: false, w_face, box_unused }) }
}

// Rule `min_wall_thickness` (design_rules.py `_check_body` rule 1, second half, and the two blocks that follow it): the wall
// between a hole and the part's edge (or a hollow cylinder), the wall between neighbouring holes, and the smallest body
// dimension. The distances to the edge come from `hole_distances`, shared with `hole_edge_distance`.

use crate::common::*;
use crate::hole_distances::{Distances, along_way, broken_out, classes, distances, edges_unasked};
use crate::craft::plugin::types::PluginError;
use serde_json::{Value, json};

const CATALOG_ENTRY: &str = include_str!("../../../katalog/eintraege/fertigung/mindestwandstaerke_fdm_cnc.json");
pub const RULE: &str = "min_wall_thickness";

/// geometry._nearest_between_axes: where the axes of two holes that are not parallel come closest, within both lengths.
fn nearest_between_axes(a: &Hole, b: &Hole) -> Option<(f64, V)> {
    let d = dot(a.axis, b.axis);
    let den = 1.0 - d * d;
    if den < 1e-6 { return None }
    let ab = sub(b.center, a.center);
    let s = (dot(ab, a.axis) - d * dot(ab, b.axis)) / den;
    let t = (d * dot(ab, a.axis) - dot(ab, b.axis)) / den;
    let way = sub(add(ab, scale(b.axis, t)), scale(a.axis, s));
    if s.abs() > a.length / 2.0 || t.abs() > b.length / 2.0 || norm(way) < 1e-6 { return None }
    Some((s, unit(way)))
}

type Ray = (usize, V, V); // hole, start on the axis, direction

/// A box around each face, for sure large enough: endless where the edges do not bound the face (a sphere, a torus, a free surface).
fn face_boxes(ex: &Extracted) -> Vec<(V, V)> {
    let endless = ([f64::NEG_INFINITY; 3], [f64::INFINITY; 3]);
    ex.faces.iter().map(|f| {
        if v(&f["plane_normal"]).is_none() && !truthy(&f["cylinder"]) && !truthy(&f["cone"]) { return endless }
        let mut out = ([f64::INFINITY; 3], [f64::NEG_INFINITY; 3]);
        let flat = v(&f["plane_normal"]);
        let Some(turned) = flat.or_else(|| cyl_of(f).map(|c| c.axis)).or_else(|| crate::hole_distances::cone_of(f).map(|c| c.axis)).map(unit) else { return endless };
        for e in ex.edges_of(f["name"].as_str().unwrap_or_default()) {
            let (Some(a), Some(b), Some(length)) = (v(&e["start"]), v(&e["end"]), e["length"].as_f64()) else { return endless };
            let m = v(&e["mid"]).unwrap_or(a);
            let (first, second) = (norm(sub(m, a)), norm(sub(b, m)));
            // a whole circle; else each half of a curve lies in the ellipse with its ends as foci that its length allows
            let round = norm(sub(a, b)) < 1e-6 && (length - std::f64::consts::PI * first).abs() < 1e-3 * first;
            let rest = (length - first - second).max(0.0);
            // a curve of a flat face lies in its plane, a circle on a cylinder or cone across its axis
            let across = |i: usize| if round || flat.is_some() { (1.0 - turned[i] * turned[i]).max(0.0).sqrt() } else { 1.0 };
            for (p, q, chord) in [(a, m, first), (m, b, second)] {
                let (p, q) = if round { let mid = scale(add(a, m), 0.5); (mid, mid) } else { (p, q) };
                let (long, short) = ((rest + chord) / 2.0, chord / 2.0);
                let more = if round { 1.002 * short } else if rest < 1e-6 { 0.0 } else { ((long - short).powi(2) + long.powi(2) - short.powi(2)).sqrt() };
                for i in 0..3 {
                    out.0[i] = out.0[i].min(p[i].min(q[i]) - more * across(i) - 1e-3);
                    out.1[i] = out.1[i].max(p[i].max(q[i]) + more * across(i) + 1e-3);
                }
            }
        }
        if out.0[0].is_finite() { out } else { endless }
    }).collect()
}

/// geometry.thin_radial_walls: for each hole the thinnest wall under its limit around it and the point on the hole's surface.
fn thin_radial_walls(body: &str, ex: &Extracted, holes: &[&Hole], limits: &[f64]) -> Result<Vec<Option<(f64, V)>>, PluginError> {
    use std::f64::consts::PI;
    const SKIN: f64 = 0.01;
    let mut rays: Vec<Ray> = Vec::new();
    let boxes = face_boxes(ex);
    for (j, h) in holes.iter().enumerate() {
        if limits[j] <= 2.0 * SKIN { continue }
        let n = (4 * (PI * h.widest(f64::NEG_INFINITY, f64::INFINITY) / 2.0).ceil() as usize).clamp(24, 240);
        // the list doubles when it is full
        if rays.len() + 3 * n > rays.capacity() && !room(2 * rays.capacity() * size_of::<Ray>() + SPARE) { enough_memory()? }
        let u = unit(cross(h.axis, if h.axis[0].abs() < 0.9 { [1.0, 0.0, 0.0] } else { [0.0, 1.0, 0.0] }));
        let w = cross(h.axis, u);
        for (k, o) in holes.iter().enumerate() {
            if k == j { continue }
            if let Some((s, way)) = nearest_between_axes(h, o) { rays.push((j, add(h.center, scale(h.axis, s)), way)) }
        }
        // a wall ends at a face: with none near there is nothing to ask about
        let far = h.widest(f64::NEG_INFINITY, f64::INFINITY) + limits[j] + 0.02;
        let half = [0, 1, 2].map(|i| h.axis[i].abs() * h.length / 4.0 + far * (1.0 - h.axis[i] * h.axis[i]).max(0.0).sqrt());
        if !ex.faces.iter().zip(&boxes).any(|(f, (lo, hi))| (0..3).all(|i| lo[i] <= h.center[i] + half[i] && hi[i] >= h.center[i] - half[i])
            && !h.faces.iter().any(|n| f["name"] == n.as_str())) { continue }
        for k in [-0.25, 0.0, 0.25] {
            let c = add(h.center, scale(h.axis, k * h.length));
            for i in 0..n {
                let a = 2.0 * PI * i as f64 / n as f64;
                rays.push((j, c, add(scale(u, a.cos()), scale(w, a.sin()))));
            }
        }
    }
    // where an open round (a circle segment) has no surface, there is no wall beside it (#476)
    rays.retain(|(j, start, way)| arcs_face(&holes[*j].arcs, add(*start, *way), *start, holes[*j].axis));
    let at = |ray: &Ray, depth: f64| add(ray.1, scale(ray.2, holes[ray.0].radius_at(dot(ray.1, holes[ray.0].axis)) + depth));
    // half way too: behind a thin wall may be a gap that ends before the limit
    let part_of = |part: f64| classes(body, &rays.iter().map(|r| at(r, part * (limits[r.0] - 1e-3))).collect::<Vec<_>>());
    let (full, half) = (part_of(1.0)?, part_of(0.5)?);
    let reach: Vec<(Ray, f64)> = rays.iter().zip(full.iter().zip(&half)).filter(|(_, (a, b))| *a == "outside" || *b == "outside")
        .map(|(r, (_, b))| (*r, if b == "outside" { 0.5 } else { 1.0 })).collect();
    let open = classes(body, &reach.iter().map(|(r, _)| at(r, SKIN)).collect::<Vec<_>>())?;
    let reach: Vec<(Ray, f64)> = reach.into_iter().zip(open).filter(|(_, c)| c == "inside").map(|(x, _)| x).collect();
    let rays: Vec<Ray> = reach.iter().map(|(r, _)| *r).collect();
    let mut lo = vec![SKIN; rays.len()];
    let mut hi: Vec<f64> = reach.iter().map(|(r, part)| part * limits[r.0]).collect();
    let halve = |which: &[usize], lo: &mut [f64], hi: &mut [f64]| -> Result<(), PluginError> {
        let mid: Vec<f64> = which.iter().map(|&i| (lo[i] + hi[i]) / 2.0).collect();
        let pts: Vec<V> = which.iter().zip(&mid).map(|(&i, &m)| at(&rays[i], m)).collect();
        for ((&i, m), c) in which.iter().zip(&mid).zip(classes(body, &pts)?) {
            if c == "inside" { lo[i] = *m } else { hi[i] = *m }
        }
        Ok(())
    };
    let every: Vec<usize> = (0..rays.len()).collect();
    for _ in 0..7 { halve(&every, &mut lo, &mut hi)? }
    // half the thickness further along and around the hole, three quarters of it must still be there: else a sharp rim, no wall
    let mut beside: Vec<V> = Vec::new();
    for (i, &(j, c, way)) in rays.iter().enumerate() {
        let (axis, step) = (holes[j].axis, hi[i] / 2.0);
        let a = (step / holes[j].radius_at(dot(c, axis))).min(PI / 4.0);
        let across = cross(axis, way);
        for moved in [(j, add(c, scale(axis, step)), way), (j, add(c, scale(axis, -step)), way),
                      (j, c, add(scale(way, a.cos()), scale(across, a.sin()))),
                      (j, c, add(scale(way, a.cos()), scale(across, -a.sin())))] {
            beside.push(at(&moved, 0.75 * hi[i]));
        }
    }
    let there = classes(body, &beside)?;
    let mut best: Vec<Option<usize>> = vec![None; holes.len()];
    for (i, ray) in rays.iter().enumerate() {
        // the first of equals (to 0.01 mm), the same in Python
        if there[4 * i..4 * i + 4].iter().all(|c| c != "outside") && best[ray.0].is_none_or(|b| hi[i] < hi[b] - 0.011) {
            best[ray.0] = Some(i);
        }
    }
    let bests: Vec<usize> = best.iter().flatten().copied().collect();
    for _ in 0..5 { halve(&bests, &mut lo, &mut hi)? }
    Ok(best.iter().map(|b| b.map(|i| (hi[i], at(&rays[i], 0.0)))).collect())
}

/// design_rules._sunk_at_rounds: thin walls between a countersink and the end of a slot beside it (mechvane/mechvane#7): (wall, countersink, slot end, hole).
/// Measured where the countersink is widest beside the round, most often at the top face: the rays of `thin_radial_walls` start below that. It
/// counts where the material reaches from one to the other, or where the countersink breaks out into the round. When the host refuses to look, all count.
fn sunk_at_rounds<'a>(body: &str, ex: &'a Extracted, dists: &[Distances], min_wall: f64) -> Vec<(f64, &'a Hole, &'a Hole, &'a Hole)> {
    let (mut asked, mut points) = (Vec::new(), Vec::new());
    let mut next = ex.holes.len() + ex.open_rounds.len(); // the countersinks follow the open rounds
    for (i, h) in ex.holes.iter().enumerate() {
        let first = next;
        next += h.csink.len();
        for (k, t1) in std::iter::once((h, dists[i].t_range)).chain(h.csink.iter().zip(&dists[first..]).map(|(k, d)| (k, d.t_range))) {
            if k.cone.is_none() { continue }
            for (o, d) in ex.open_rounds.iter().zip(&dists[ex.holes.len()..]) {
                if !parallel(k.axis, o.axis, 1e-3) { continue }
                let (axis, sign) = (k.axis, if dot(k.axis, o.axis) > 0.0 { 1.0 } else { -1.0 });
                let to = sub(o.center, k.center);
                let to = sub(to, scale(axis, dot(to, axis)));
                let dist = norm(to) - o.radius;
                // the hole lies in the round, too far away or beside the slot, whose straight side is measured
                if dist <= 0.0 || dist >= k.widest(f64::NEG_INFINITY, f64::INFINITY) + min_wall || !arcs_face(&o.arcs, k.center, o.center, o.axis) { continue }
                let (a, b) = (sign * d.t_range.0, sign * d.t_range.1);
                let (lo, hi) = (t1.0.max(a.min(b)), t1.1.min(a.max(b)));
                if hi - lo < 1e-3 { continue }
                let t = if k.radius_at(lo) > k.radius_at(hi) { lo } else { hi };
                let wall = dist - k.radius_at(t);
                let broken = broken_out(k, dist, t, &o.faces, ex);
                if wall >= min_wall - 1e-4 || wall <= 0.0 && !broken { continue }
                asked.push((wall.max(0.0), k, o, h, broken));
                let inner = t + ((hi - lo) / 2.0).min(1e-2).copysign(lo + hi - 2.0 * t); // just below the face
                let at = add(k.center, scale(axis, inner - dot(k.center, axis)));
                points.extend(along_way(k.radius_at(inner), dist).map(|x| add(at, scale(unit(to), x))));
            }
        }
    }
    let there = if points.is_empty() { None } else { classes(body, &points).ok() }; // refused: the walls around the holes ask the same way and say why
    let mut out: Vec<(f64, &Hole, &Hole, &Hole)> = Vec::new();
    for (i, (wall, k, o, h, broken)) in asked.into_iter().enumerate() {
        let reaches = there.as_ref().is_none_or(|c| c[5 * i..5 * i + 4].iter().all(|x| x == "inside") && c[5 * i + 4] == "outside");
        if !broken && !reaches { continue }
        match out.iter_mut().find(|x| x.3.faces[0] == h.faces[0] && x.2.faces[0] == o.faces[0]) {
            Some(x) => if wall < x.0 - 1e-4 { *x = (wall, k, o, h) },
            None => out.push((wall, k, o, h)),
        }
    }
    out
}

/// design_rules._far_on_arc: points of a circular edge of a flat face, evenly from the direction across the axis; empty for other edges.
fn far_on_arc(e: &Value, n: V, ax: V, steps: usize) -> Vec<V> {
    let (Some(a), Some(m), Some(b)) = (v(&e["start"]), v(&e["mid"]), v(&e["end"])) else { return Vec::new() };
    let closed = norm(sub(a, b)) < 1e-6;
    let cen = if closed { scale(add(a, m), 0.5) } else {
        let (u, w) = (sub(m, a), sub(b, a));
        let c = cross(u, w);
        let c2 = dot(c, c);
        if c2 < 1e-12 { return Vec::new() }
        add(a, scale(cross(sub(scale(w, dot(u, u)), scale(u, dot(w, w))), c), 0.5 / c2))
    };
    let out = sub(m, cen);
    let r = norm(out);
    if r < 1e-6 { return Vec::new() }
    let cos_half = if closed { -1.0 } else { (dot(sub(a, cen), out) / (r * r)).clamp(-1.0, 1.0) };
    if (e["length"].as_f64().unwrap_or(0.0) - 2.0 * r * cos_half.acos()).abs() > 1e-3 * r { return Vec::new() } // no circle
    let q = unit(cross(n, ax));
    let s = cross(n, q);
    (0..steps).map(|k| { let t = 2.0 * std::f64::consts::PI * k as f64 / steps as f64; add(scale(q, t.cos()), scale(s, t.sin())) })
        .filter(|d| dot(*d, out) >= r * cos_half - 1e-9).map(|d| add(cen, scale(d, r))).collect()
}

/// A flat face, an outer cylinder and the spots between them that may be thin: (wall, point, direction, wall at the point).
type Group = (String, String, Vec<(f64, V, V, f64)>);
/// A face that runs out through the cylinder: depth, face, cylinder, point, places behind it at its deepest and where it runs out.
type RunOut = (f64, String, String, V, Vec<V>);
/// A face with an edge that is neither straight nor a circle: face, cylinder, point, spots that could be thin.
type Curved = (String, String, V, Vec<(V, V, f64)>);
#[derive(Default)]
pub struct FlatWalls { walls: Vec<(f64, String, String, V)>, run_out: Vec<RunOut>, curved: Vec<Curved> }

/// design_rules._round_curve: points around everything a curved edge of a flat face can reach that is no circle: of such an edge only start, mid,
/// end and length are known. Each half lies in the ellipse with its ends as foci that its length allows. Empty for a straight one.
fn round_curve(e: &Value, n: V) -> Vec<V> {
    let (Some(a), Some(m), Some(b)) = (v(&e["start"]), v(&e["mid"]), v(&e["end"])) else { return Vec::new() };
    let length = e["length"].as_f64().unwrap_or(0.0);
    let (first, second) = (norm(sub(m, a)), norm(sub(b, m)));
    if length <= first + second + 1e-4 { return Vec::new() }
    let mut out = Vec::new();
    for (p, q, rest) in [(a, m, second), (m, b, first)] {
        let (chord, half) = (sub(q, p), (length - rest) / 2.0);
        if norm(chord) < 1e-6 { continue }
        let (way, cen) = (unit(chord), scale(add(p, q), 0.5));
        let (side, wide) = (cross(n, way), (half * half - dot(chord, chord) / 4.0).max(0.0).sqrt());
        out.extend((0..24).map(|k| { let t = k as f64 * std::f64::consts::PI / 12.0; add(cen, add(scale(way, half * t.cos()), scale(side, wide * t.sin()))) }));
    }
    out
}

/// The part of design_rules._flat_to_cylinder_walls that asks the host nothing: the spots to probe, and the faces that run out through
/// the cylinder, and those whose outline is not known.
fn flat_to_cylinder_spots(ex: &Extracted, min_wall: f64) -> (Vec<Group>, Vec<RunOut>, Vec<Curved>) {
    let mut flat_data: Vec<(&str, V, Vec<&Value>, Vec<V>, V, V, Vec<(&Value, Vec<V>, V, V)>)> = Vec::new();
    for sf in &ex.faces {
        let Some(n) = v(&sf["plane_normal"]) else { continue };
        if truthy(&sf["cylinder"]) { continue }
        let sname = sf["name"].as_str().unwrap_or_default();
        let f_edges: Vec<&Value> = ex.edges_of(sname).collect();
        if f_edges.is_empty() { continue }
        let mut pts: Vec<V> = Vec::with_capacity(f_edges.len() * 3);
        let (mut smin, mut smax) = ([f64::INFINITY; 3], [f64::NEG_INFINITY; 3]);
        for e in &f_edges {
            let (Some(start), Some(end)) = (v(&e["start"]), v(&e["end"])) else { continue };
            let mid = v(&e["mid"]).unwrap_or(start);
            for p in [start, mid, end] {
                pts.push(p);
                for k in 0..3 {
                    smin[k] = smin[k].min(p[k]);
                    smax[k] = smax[k].max(p[k]);
                }
            }
        }
        if pts.is_empty() { continue }
        let mut rings = Vec::new(); // curves that are no circles, with the points around them and the box these fill
        let across = unit(cross(n, if n[0].abs() < 0.9 { [1.0, 0.0, 0.0] } else { [0.0, 1.0, 0.0] }));
        for e in &f_edges {
            if !far_on_arc(e, n, across, 24).is_empty() { continue }
            let mut ring = round_curve(e, n);
            if ring.is_empty() { continue }
            for i in (0..ring.len()).step_by(24) { // smaller ones too: a long curve's bounds can lie above and below the body
                let cen = scale(add(ring[i], ring[i + 12]), 0.5);
                for part in [0.75, 0.5] { for k in i..i + 24 { ring.push(add(cen, scale(sub(ring[k], cen), part))) } }
            }
            let lo = [0, 1, 2].map(|k| ring.iter().map(|p| p[k]).fold(f64::INFINITY, f64::min));
            let hi = [0, 1, 2].map(|k| ring.iter().map(|p| p[k]).fold(f64::NEG_INFINITY, f64::max));
            rings.push((*e, ring, lo, hi));
        }
        flat_data.push((sname, n, f_edges, pts, smin, smax, rings));
    }

    let mut groups: Vec<Group> = Vec::new();
    let mut run_out: Vec<RunOut> = Vec::new();
    let mut curved: Vec<Curved> = Vec::new();
    let mut along: Vec<(V, f64, f64)> = Vec::new(); // from where to where the body reaches, by axis
    for ec in &ex.ext {
        let (radius, ax, orig) = (ec.radius, ec.axis, ec.origin);
        let mut ec_spans: Vec<(f64, f64)> = Vec::new();
        for fn_name in &ec.faces {
            let (mut lo, mut hi) = (f64::INFINITY, f64::NEG_INFINITY);
            for e in ex.ends_of(fn_name) {
                for p in [e.start, e.end].into_iter().flatten() {
                    let t = dot(p, ax);
                    lo = lo.min(t);
                    hi = hi.max(t);
                }
            }
            if lo.is_finite() { ec_spans.push((lo, hi)); }
        }
        if ec_spans.is_empty() {
            let mid = dot(ec.center, ax);
            ec_spans.push((mid - ec.length / 2.0, mid + ec.length / 2.0));
        }
        // start and end do not show how far a cylinder with a slanted or notched end reaches: along the axis the whole body counts
        let (mut ec_t_lo, mut ec_t_hi) = (f64::INFINITY, f64::NEG_INFINITY);
        match along.iter().find(|x| x.0 == ax) {
            Some(x) => (ec_t_lo, ec_t_hi) = (x.1, x.2),
            None => {
                for p in ex.ends.iter().flat_map(|e| [e.start, e.end]).flatten() {
                    ec_t_lo = ec_t_lo.min(dot(p, ax));
                    ec_t_hi = ec_t_hi.max(dot(p, ax));
                }
                along.push((ax, ec_t_lo, ec_t_hi));
            }
        }
        let orig_t = dot(orig, ax);
        let p_lo = add(orig, scale(ax, ec_t_lo - orig_t));
        let p_hi = add(orig, scale(ax, ec_t_hi - orig_t));
        let ec_min = [0, 1, 2].map(|k| p_lo[k].min(p_hi[k]) - radius - 1e-3);
        let ec_max = [0, 1, 2].map(|k| p_lo[k].max(p_hi[k]) + radius + 1e-3);

        for (sname, n, f_edges, pts, smin, smax, rings) in &flat_data {
            let na = dot(*n, ax);
            if na * na > 0.75 { continue } // more than 60 degrees: nowhere does the face look back at the axis
            for (e, ring, rmin, rmax) in rings {
                let on_it = |f: &String| edge_touches(e["name"].as_str().unwrap_or(""), f);
                if (0..3).any(|k| rmax[k] < ec_min[k] || rmin[k] > ec_max[k]) || ec.faces.iter().any(on_it) { continue } // out of reach, or it lies on the cylinder
                let side = unit(cross(ax, *n));
                // it ends on the cylinder: the face runs out there, as one with a straight edge does; that says nothing about its other places
                let exits: Vec<V> = [&e["start"], &e["end"]].into_iter().filter_map(v).filter(|p| (dist_to_line(*p, orig, ax) - radius).abs() < 1e-2).collect();
                let mut near: Vec<(V, V, f64)> = Vec::new(); // places on this curve's bounds with a thin wall behind them
                for (k, p) in ring.iter().enumerate() {
                    let to = sub(ring[if k % 24 < 23 { k + 1 } else { k - 23 }], *p);
                    let steps = (4.0 * norm(to) / min_wall).ceil().min(32.0) as usize;
                    for q in (0..steps).map(|m| add(*p, scale(to, m as f64 / steps as f64))) {
                        let rad = sub(sub(q, orig), scale(ax, dot(sub(q, orig), ax)));
                        let w = radius - norm(rad);
                        if w > 1e-3 && w < min_wall - 1e-4 && dot(unit(rad), *n) < -0.5 && ec_t_lo <= dot(q, ax) && dot(q, ax) <= ec_t_hi && arcs_face(&ec.arcs, q, orig, ax)
                            && !exits.iter().any(|p| dot(rad, side) * dot(sub(*p, orig), side) > 0.0 && dot(sub(q, *p), ax).abs() <= 5.0 * min_wall) {
                            near.push((q, unit(rad), w));
                        }
                    }
                }
                if !near.is_empty() {
                    let some = near.len().min(12);
                    curved.push(((*sname).to_string(), ec.faces[0].clone(), v(&e["start"]).unwrap_or(near[0].0), (0..some).map(|m| near[m * near.len() / some]).collect()));
                }
            }
            if (0..3).any(|k| smax[k] < ec_min[k] || smin[k] > ec_max[k]) { continue }
            // Vector lying in the plane with dot(v_ax, ax) == 1 so axial clamping stays on tilted faces
            let n_perp = sub(*n, scale(ax, na));
            let np2 = dot(n_perp, n_perp);
            let v_ax = if np2 > 1e-12 { sub(ax, scale(n_perp, na / np2)) } else { ax };
            let (mut ts_min, mut ts_max) = (f64::INFINITY, f64::NEG_INFINITY);
            // start, mid and end of a round edge may lie side by side across the axis (a circle from a sketch)
            for p in pts.iter().copied().chain(f_edges.iter().flat_map(|e| far_on_arc(e, *n, ax, 24))) {
                let t = dot(p, ax);
                ts_min = ts_min.min(t);
                ts_max = ts_max.max(t);
            }
            let mut spots: Vec<(f64, V, V, f64)> = Vec::new();
            let (mut met, mut deep): (Vec<(f64, V)>, Option<(f64, V)>) = (Vec::new(), None);
            // the whole face last: a slanted end hides part of the cylinder from its spans; the probes find where the wall ends
            for (k, &(te_min, te_max)) in ec_spans.iter().chain(std::iter::once(&(ts_min, ts_max))).enumerate() {
                let (lo, hi) = (ts_min.max(te_min), ts_max.min(te_max));
                if hi - lo < 1e-3 { continue }
                let mut clipped: Vec<V> = Vec::new();
                for e in f_edges {
                    let (Some(start), Some(end)) = (v(&e["start"]), v(&e["end"])) else { continue };
                    let (segs, seg_count) = match v(&e["mid"]) {
                        Some(mid) => ([(start, mid), (mid, end)], 2),
                        None => ([(start, end), (start, end)], 1),
                    };
                    for &(a, b) in &segs[..seg_count] {
                        let (ta, tb) = (dot(a, ax), dot(b, ax));
                        if ta.max(tb) < lo - 1e-6 || ta.min(tb) > hi + 1e-6 { continue }
                        let (pa, pb) = if (tb - ta).abs() > 1e-6 {
                            let ab = sub(b, a);
                            let pa = if ta < lo { add(a, scale(ab, (lo - ta) / (tb - ta))) }
                                else if ta > hi { add(a, scale(ab, (hi - ta) / (tb - ta))) }
                                else { a };
                            let pb = if tb < lo { add(a, scale(ab, (lo - ta) / (tb - ta))) }
                                else if tb > hi { add(a, scale(ab, (hi - ta) / (tb - ta))) }
                                else { b };
                            (pa, pb)
                        } else { (a, b) };
                        clipped.push(pa);
                        clipped.push(pb);
                        let dab = sub(pb, pa);
                        let dab_perp = sub(dab, scale(ax, dot(dab, ax)));
                        let denom = dot(dab_perp, dab_perp);
                        if denom > 1e-9 {
                            let va = sub(pa, orig);
                            let va_perp = sub(va, scale(ax, dot(va, ax)));
                            let s_foot = -dot(va_perp, dab_perp) / denom;
                            if s_foot > 1e-6 && s_foot < 1.0 - 1e-6 {
                                clipped.push(add(pa, scale(dab, s_foot)));
                            }
                        }
                    }
                }
                for e in f_edges {
                    clipped.extend(far_on_arc(e, *n, ax, if na.abs() < 1e-3 { 2 } else { 24 }).into_iter()
                        .filter(|p| lo <= dot(*p, ax) && dot(*p, ax) <= hi));
                }
                let eps_t = 0.02_f64.min((hi - lo) / 4.0);
                for p in clipped {
                    let tp = dot(sub(p, orig), ax);
                    let rad = sub(p, add(orig, scale(ax, tp)));
                    let rp = norm(rad);
                    if rp <= 1e-3 { continue }
                    let w = radius - rp;
                    let u = scale(rad, 1.0 / rp);
                    if w < -1e-3 || (w >= 3.0 * min_wall && k == ec_spans.len()) || dot(u, *n) >= -0.5 || !arcs_face(&ec.arcs, p, orig, ax) { continue }
                    if k < ec_spans.len() {
                        if w <= 1e-3 { met.push((w, p)) }
                        if deep.is_none_or(|d| w > d.0 + 1e-6) { deep = Some((w, p)); }
                    }
                    if !(w > 1e-3 && w < min_wall - 1e-4) { continue }
                    let tp_abs = dot(p, ax);
                    let t_probe = tp_abs.max(lo + eps_t).min(hi - eps_t);
                    let (p_probe, w_probe, u_probe) = if (t_probe - tp_abs).abs() > 1e-9 {
                        let pp = add(p, scale(v_ax, t_probe - tp_abs));
                        if na.abs() > 1e-6 {
                            let tp2 = dot(sub(pp, orig), ax);
                            let rad2 = sub(pp, add(orig, scale(ax, tp2)));
                            let rp2 = norm(rad2);
                            if rp2 <= 1e-3 { continue }
                            let wp = radius - rp2;
                            if wp <= 1e-3 { continue }
                            (pp, wp, scale(rad2, 1.0 / rp2))
                        } else {
                            (pp, w, u)
                        }
                    } else {
                        (p, w, u)
                    };
                    if !spots.iter().any(|q| norm(sub(p_probe, q.1)) < 1e-2) {
                        spots.push((w, p_probe, u_probe, w_probe));
                    }
                }
            }
            let mut is_chamfer = false;
            spots.sort_by(|a, b| round4(a.0).total_cmp(&round4(b.0)));
            if na.abs() > 0.48 && !spots.is_empty() && deep.is_some_and(|d| d.0 >= min_wall) {
                // a chamfer (about 30 degrees and more) at the cylinder's end: thin only there, for less than `min_wall` along the axis,
                // is an edge and no wall, as at a chamfered round hole
                let t0 = dot(spots[0].1, ax);
                if (min_wall - spots[0].0) * (1.0 - na * na).sqrt() / na.abs() < min_wall
                    && ec_spans.iter().any(|s| (t0 - s.0).abs() < 0.03 || (t0 - s.1).abs() < 0.03) {
                    spots.clear();
                    is_chamfer = true;
                }
            }
            if let Some((depth, p)) = deep.filter(|d| !met.is_empty() && !is_chamfer && d.0 > 1e-3 && d.0 < 3.0 * min_wall - 1e-4) {
                let behind = [(depth, p)].iter().chain(&met).map(|(w, p)| {
                    let rad = sub(*p, orig);
                    add(*p, scale(unit(sub(rad, scale(ax, dot(rad, ax)))), w + 1e-2))
                }).collect();
                run_out.push((depth, (*sname).to_string(), ec.faces[0].clone(), p, behind));
            }
            if !spots.is_empty() {
                groups.push(((*sname).to_string(), ec.faces[0].clone(), spots));
            }
        }
    }
    (groups, run_out, curved)
}

/// The notes on flat faces whose wall to an outer cylinder has no one thickness or is not known, for `not_checked` (one of each per body).
pub fn flat_wall_notes(body: &Value, ex: &Extracted, min_wall: f64) -> Vec<Value> {
    let Ok(FlatWalls { run_out, curved, .. }) = flat_to_cylinder_walls(body["name"].as_str().unwrap_or(""), ex, min_wall) else { return Vec::new() };
    let more = |n: usize| if n > 1 { format!(" and {} more like it", n - 1) } else { String::new() };
    let mut out = Vec::new();
    if let Some((face, cylinder, point, _)) = curved.first() {
        out.push(json!({
            "rule": RULE, "location": {"point": point, "body": body["name"]},
            "message": format!("Wall between flat face {face} and outer cylinder {cylinder}{} was not checked: the face has a curved edge \
                                that is no circle and may come closer than {min_wall:.2} mm to the cylinder", more(curved.len())),
        }));
    }
    if let Some((depth, face, cylinder, point, _)) = run_out.iter().min_by(|a, b| round4(a.0).total_cmp(&round4(b.0))) {
        out.push(json!({
            "rule": RULE, "location": {"point": point, "body": body["name"]},
            "message": format!("Wall between flat face {face} and outer cylinder {cylinder}{} was not checked: the face runs out through \
                                the cylinder, the wall is {depth:.2} mm at its thickest and thins to nothing there", more(run_out.len())),
        }));
    }
    out
}

/// design_rules._flat_to_cylinder_walls: thin walls between a planar face (at any tilt up to 60 degrees to the axis, including faces
/// intersecting the cylinder) and an outer cylinder behind it (e.g. a hub keyway floor to the hub outside, #525).
/// At most one (thinnest) verified wall per (flat face, cylinder) pair, and what stays unmeasured. Asked for once per body.
fn flat_to_cylinder_walls<'a>(body: &str, ex: &'a Extracted, min_wall: f64) -> &'a Result<FlatWalls, String> {
    ex.flat_walls.get_or_init(|| {
        let (groups, mut run_out, mut curved) = flat_to_cylinder_spots(ex, min_wall);
        let mut probes: Vec<V> = Vec::new();
        for &(_, p_probe, u_probe, w_probe) in groups.iter().flat_map(|g| &g.2) {
            let near_end = (0.9 * w_probe).max(w_probe - 1e-2);
            for x in [0.25 * w_probe, 0.5 * w_probe, 0.75 * w_probe, near_end, w_probe + 1e-2] {
                probes.push(add(p_probe, scale(u_probe, x)));
            }
        }
        probes.extend(run_out.iter().flat_map(|x| x.4.iter().copied()));
        probes.extend(curved.iter().flat_map(|x| &x.3).flat_map(|(p, way, w)| [0.5 * w, w + 1e-2].map(|d| add(*p, scale(*way, d)))));
        let cls = if probes.is_empty() { Vec::new() } else { classes(body, &probes).map_err(|e| reason(&e))? };
        let mut out: Vec<(f64, String, String, V)> = Vec::new();
        let mut at = 0;
        for (sname, ec_name, spots) in groups {
            let mut hit = None;
            for (w, p_probe, _, _) in spots {
                let here = &cls[at..at + 5];
                if hit.is_none() && here[..4].iter().all(|c| c == "inside") && here[4] == "outside" {
                    hit = Some((w, sname.clone(), ec_name.clone(), p_probe));
                }
                at += 5;
            }
            if let Some(found) = hit { out.push(found); }
        }
        let hit = |face: &str, cylinder: &str| out.iter().any(|x| x.1 == face && x.2 == cylinder);
        run_out.retain(|x| { // with a rib behind all of it there is no wall
            let there = &cls[at..at + x.4.len()];
            at += there.len();
            there.iter().any(|c| c != "inside") && !hit(&x.1, &x.2)
        });
        let mut seen: Vec<(String, String)> = Vec::new();
        curved.retain(|x| { // only where the material goes on to the cylinder and ends there
            let there = &cls[at..at + 2 * x.3.len()];
            at += there.len();
            let pair = (x.0.clone(), x.1.clone());
            let counts = there.chunks(2).any(|c| c[0] == "inside" && c[1] == "outside") && !hit(&x.0, &x.1)
                && !run_out.iter().any(|y| y.1 == x.0 && y.2 == x.1) && !seen.contains(&pair);
            if counts { seen.push(pair) }
            counts
        });
        // two faces that meet in an inner corner see the same wall there: the thinner one counts
        let mut order: Vec<usize> = (0..out.len()).collect();
        order.sort_by(|a, b| round4(out[*a].0).total_cmp(&round4(out[*b].0)));
        let mut alone: Vec<usize> = Vec::new();
        for k in order {
            if !alone.iter().any(|y| out[k].2 == out[*y].2 && norm(sub(out[k].3, out[*y].3)) < 0.05) { alone.push(k) }
        }
        alone.sort();
        Ok(FlatWalls { walls: alone.into_iter().map(|k| out[k].clone()).collect(), run_out, curved })
    })
}

pub fn check(design: &Design, profile: &Profile) -> Value {
    let src = profile_source(CATALOG_ENTRY, RULE, profile);
    let min_wall = profile.cfg["min_wall_thickness"].as_f64().unwrap_or(0.0);
    let basis = profile.basis(RULE);
    let mut findings = Vec::new();
    let mut thin = Vec::new(); // per body
    // all bodies in one command (#422); one that cannot be measured is asked for by itself below, so that the finding names it
    let names: Vec<&Value> = design.bodies.iter().map(|(b, _)| &b["name"]).collect();
    let together: Vec<Option<Value>> = names.chunks(64).map(|part| { // the command takes 64 bodies
        if part.len() < 2 { return None }
        run("inspect.machinability", json!({"bodies": part, "min_wall_mm": min_wall})).ok()
            .filter(|r| r["thin_walls_checked"].as_bool().unwrap_or(true) && r["bodies_checked"].as_array().is_some_and(|b| b.len() == part.len()))
    }).collect();
    for (nr, (body, ex)) in design.bodies.iter().enumerate() {
        let (dists, unasked) = distances(body, ex);
        let mut thin_holes: Vec<(&str, f64)> = Vec::new(); // walls reported already
        findings.extend(ex.guess_finding(RULE, body).or(unasked.as_ref().map(|why| edges_unasked(RULE, body, why))).map(|f| finding(f, &src)));
        // surfaces enclose no material: nothing to measure is no pass (#419)
        if body["closed"] == false {
            let name = body["name"].as_str().unwrap_or("");
            findings.push(finding(json!({
                "rule": RULE, "status": "warn", "location": {"body": body["name"]},
                "message": format!("{name} is a surface or an open mesh, not a solid: the rules cannot judge it, thicken it or stitch it closed"),
                "value": null, "threshold": null,
            }), &src));
        }
        // wall to the edge, per hole and open round
        for (h, dd) in ex.holes.iter().chain(ex.open_rounds.iter()).zip(dists) {
            let Some(dist) = &dd.dist else { continue };
            let w = dist.w_edge;
            let beside = if dist.at_csink { " beside its countersink" } else { "" };
            let loc = json!({"point": h.point, "face": h.faces[0]});
            if w < min_wall - 1e-4 {
                thin_holes.push((&h.faces[0], w));
                let what = if h.closed_side.is_some() { "slot end" } else { "hole" };
                findings.push(finding(json!({
                    "rule": RULE, "status": "fail", "location": loc,
                    "message": format!("Wall thickness to edge is {w:.2} mm < {min_wall:.2} mm{basis} for {what} Ø {:.1} mm{beside}", h.diameter()),
                    "value": round4(w), "threshold": round4(min_wall),
                }), &src));
            } else {
                findings.push(finding(json!({
                    "rule": RULE, "status": "ok", "location": loc,
                    "message": format!("Wall thickness to edge is {w:.2} mm >= {min_wall:.2} mm{basis}{beside}"),
                    "value": round4(w), "threshold": round4(min_wall),
                }), &src));
            }
        }
        // wall between neighbouring holes (holes only, no open rounds)
        let holes = &ex.holes;
        let first: Vec<usize> = holes.iter().scan(holes.len() + ex.open_rounds.len(), |at, h| { let k = *at; *at += h.csink.len(); Some(k) }).collect();
        let with_csinks = |i: usize| std::iter::once((&holes[i], dists[i].t_range)).chain(holes[i].csink.iter().zip(&dists[first[i]..]).map(|(k, d)| (k, d.t_range)));
        let widest: Vec<f64> = holes.iter().map(|h| h.csink.iter().chain([h]).map(|k| k.widest(f64::NEG_INFINITY, f64::INFINITY)).fold(0.0, f64::max)).collect();
        for i in 0..holes.len() {
            for j in (i + 1)..holes.len() {
                let (one, two) = (&holes[i], &holes[j]);
                if dist_to_line(one.center, two.center, one.axis) > widest[i] + widest[j] + min_wall + 0.2 && parallel(one.axis, two.axis, 1e-3) { continue }
                // the thinnest of bore and countersink against bore and countersink (#510)
                let mut found: Option<(f64, &Hole, &Hole)> = None;
                for (h1, t1) in with_csinks(i) {
                    for (h2, t2) in with_csinks(j) {
                        if !parallel(h1.axis, h2.axis, 1e-3) { continue }
                        // coaxial holes (counterbore and bore of one stepped hole) are not adjacent holes
                        if dist_to_line(h1.center, h2.center, h1.axis) < 0.05 { continue }
                        // holes that do not overlap along their axis are separated by material along it
                        let sign = if dot(h1.axis, h2.axis) > 0.0 { 1.0 } else { -1.0 };
                        let mut r2 = [sign * t2.0, sign * t2.1];
                        r2.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
                        let shared = (t1.0.max(r2[0]), t1.1.min(r2[1]));
                        if shared.1 - shared.0 < 1e-3 { continue }
                        let delta = sub(h1.center, h2.center);
                        let proj = norm(sub(delta, scale(h1.axis, dot(delta, h1.axis))));
                        // both where they are widest together: beside a hole that is all countersink the wall gets thinner upwards (#488)
                        let both = |t: f64| h1.radius_at(t) + h2.radius_at(sign * t);
                        let w = (proj - both(shared.0).max(both(shared.1))).max(0.0);
                        if found.is_none_or(|f| w < f.0 - 1e-4) { found = Some((w, h1, h2)) }
                    }
                }
                if let Some((w, h1, h2)) = found.filter(|f| f.0 < min_wall - 1e-4) {
                    thin_holes.extend([(holes[i].faces[0].as_str(), w), (holes[j].faces[0].as_str(), w)]);
                    findings.push(finding(json!({
                        "rule": RULE, "status": "fail",
                        "location": {"point": h1.point, "face": h1.faces[0]},
                        "message": format!("Wall thickness between holes is {w:.2} mm < {min_wall:.2} mm{basis} ({} to {})", h1.faces[0], h2.faces[0]),
                        "value": round4(w), "threshold": round4(min_wall),
                    }), &src));
                }
            }
        }
        // wall between a countersink and the end of a slot
        for (w, k, o, h) in sunk_at_rounds(body["name"].as_str().unwrap_or(""), ex, dists, min_wall) {
            thin_holes.extend([(h.faces[0].as_str(), w), (o.faces[0].as_str(), w)]);
            findings.push(finding(json!({
                "rule": RULE, "status": "fail",
                "location": {"point": k.point, "face": k.faces[0]},
                "message": format!("Wall thickness between countersink and slot end is {w:.2} mm < {min_wall:.2} mm{basis} ({} to {})", k.faces[0], o.faces[0]),
                "value": round4(w), "threshold": round4(min_wall),
            }), &src));
        }
        if enough_memory().is_err() { return rule_result(Vec::new()) } // the run ends with the reason
        thin.push(thin_holes);
        // smallest body dimension
        let (lo, hi) = (v(&body["bbox"]["min"]).unwrap_or_default(), v(&body["bbox"]["max"]).unwrap_or_default());
        let min_dim = (0..3).map(|k| hi[k] - lo[k]).fold(f64::INFINITY, f64::min);
        if min_dim < min_wall - 1e-4 {
            let point = body.get("center_of_mass").cloned().unwrap_or_else(|| json!(lo));
            findings.push(finding(json!({
                "rule": RULE, "status": "fail",
                "location": {"point": point, "body": body["name"]},
                "message": format!("Body minimum dimension {min_dim:.2} mm < {min_wall:.2} mm{basis}"),
                "value": round4(min_dim), "threshold": round4(min_wall),
            }), &src));
        }
        // walls without a hole (shell, rib), measured by SolidCraft between opposite planar faces
        let own = || run("inspect.machinability", json!({"body": body["name"], "min_wall_mm": min_wall}));
        let report = match &together[nr / 64] {
            Some(r) => Ok(r.clone()),
            None => own(),
        };
        let unmeasured = match &report {
            Ok(r) if r["thin_walls_checked"].as_bool().unwrap_or(true) => None,
            Ok(_) => Some("the body has too many faces".to_string()),
            Err(e) => Some(reason(e)),
        };
        if let Some(why) = unmeasured {
            findings.push(finding(json!({
                "rule": RULE, "status": "warn", "location": {"body": body["name"]},
                "message": format!("Walls without a hole were not measured: {why}"),
                "value": null, "threshold": round4(min_wall),
            }), &src));
        }
        let report = report.unwrap_or(Value::Null);
        for issue in report["issues"].as_array().into_iter().flatten() {
            if issue["body"] != body["name"] { continue }
            let Some(w) = issue["measured_mm"].as_f64() else { continue };
            if issue["kind"] != "thin_wall" || w >= min_wall - 1e-4 || (w - min_dim).abs() < 1e-3 { continue }
            findings.push(finding(json!({
                "rule": RULE, "status": "fail",
                "location": {"point": issue["location"], "body": body["name"]},
                "message": format!("Wall between two flat faces is {w:.2} mm < {min_wall:.2} mm{basis}"),
                "value": round4(w), "threshold": round4(min_wall),
            }), &src));
        }
        // thin walls between interior planar faces and outer cylinders (e.g. hub keyway floor to hub OD, #525)
        match flat_to_cylinder_walls(body["name"].as_str().unwrap_or(""), ex, min_wall) {
            Err(e) => findings.push(finding(json!({
                "rule": RULE, "status": "warn", "location": {"body": body["name"]},
                "message": format!("Walls between flat faces and outer cylinders were not measured: {e}"),
                "value": null, "threshold": round4(min_wall),
            }), &src)),
            Ok(found) => for (w, sf_name, ec_name, point) in &found.walls {
                findings.push(finding(json!({
                    "rule": RULE, "status": "fail",
                    "location": {"point": point, "face": sf_name},
                    "message": format!("Wall between flat face {sf_name} and outer cylinder {ec_name} is {w:.2} mm < {min_wall:.2} mm{basis}"),
                    "value": round4(*w), "threshold": round4(min_wall),
                }), &src));
            },
        }
    }
    for ((body, ex), thin_holes) in design.bodies.iter().zip(&thin) {
        // walls the distances above do not see: to slanted and curved faces, slot ends and crossing holes (#407). Where a wall
        // is reported already, only a thinner one counts. Last of all, with the commands the rest left over.
        let rounds: Vec<&Hole> = ex.rounds().collect();
        // a countersink's walls are reported for its bore
        let named = ex.holes.iter().chain(&ex.open_rounds).map(|h| &h.faces[0]).chain(ex.holes.iter().flat_map(|h| h.csink.iter().map(|_| &h.faces[0])));
        let limits: Vec<f64> = named.map(|name| {
            thin_holes.iter().filter(|(f, _)| *f == name.as_str()).map(|(_, w)| w - 0.02).fold(min_wall, f64::min)
        }).collect();
        match thin_radial_walls(body["name"].as_str().unwrap_or(""), ex, &rounds, &limits) {
            Err(e) => findings.push(finding(json!({
                "rule": RULE, "status": "warn", "location": {"body": body["name"]},
                "message": format!("Walls from holes to slanted or curved faces were not measured: {}", reason(&e)),
                "value": null, "threshold": round4(min_wall),
            }), &src)),
            Ok(walls) => for (h, thin) in rounds.iter().zip(walls) {
                let Some((w, point)) = thin else { continue };
                let what = if h.closed_side.is_some() { "slot end" } else { "hole" };
                findings.push(finding(json!({
                    "rule": RULE, "status": "fail", "location": {"point": point, "face": h.faces[0]},
                    "message": format!("Wall beside {what} Ø {:.1} mm is {w:.2} mm < {min_wall:.2} mm{basis} at this point", h.diameter()),
                    "value": round4(w), "threshold": round4(min_wall),
                }), &src));
            },
        }
    }
    rule_result(findings)
}

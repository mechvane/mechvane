// What a rule would cover but does not measure on this part (`not_checked` beside the rules, #477): design_rules.py `_slot_sides`,
// `_tapering_walls` and the hole without a side. Notes only, no part of the verdict.

use crate::common::*;
use crate::hole_distances::{classes, cone_of, cone_radius, distances, reach};
use serde_json::{Value, json};

fn hole_without_side(ex: &Extracted, body: &Value, factor: Option<f64>, profile: &Profile) -> Vec<Value> {
    let (dists, _) = distances(body, ex);
    // neither flat nor a cylinder nor a fillet
    let curved: Vec<&Value> = ex.faces.iter()
        .filter(|f| v(&f["plane_normal"]).is_none() && !truthy(&f["cylinder"]) && !is_blend(f["name"].as_str().unwrap_or_default())).collect();
    ex.holes.iter().zip(dists).filter_map(|(h, d)| {
        let message = match &d.dist {
            None => format!("Edge distance of the hole Ø {:.1} mm was not checked: no side that can be measured was found beside it", h.diameter()),
            Some(x) => format!("Edge distance of the hole Ø {:.1} mm to the curved face {} was not checked: only flat, cylindrical and conical sides \
                                are measured", h.diameter(), curved_beside(ex, &curved, h, d.t_range, x.box_unused, x.edge_dist, crate::edge_distance::factor_of(h, factor, profile).0)?),
        };
        Some(json!({"rule": crate::edge_distance::RULE, "location": {"point": h.point, "face": h.faces[0]}, "message": message}))
    }).collect()
}

/// The box is no side in a direction the hole is tilted against: a curved face that nobody measured and that may be too close.
fn curved_beside<'a>(ex: &Extracted, curved: &[&'a Value], h: &Hole, span: (f64, f64), box_unused: f64, edge_dist: f64, factor: f64) -> Option<&'a str> {
    let need = factor * h.diameter() - 1e-4;
    if box_unused.is_infinite() || edge_dist < need { return None }
    curved.iter().find(|f| {
        let name = f["name"].as_str().unwrap_or_default();
        if cone_of(f).is_some_and(|k| parallel(h.axis, k.axis, 1e-3)) || h.faces.iter().any(|x| x == name) { return false }
        let (lo, hi) = reach(f, ex, h.axis).unwrap_or(span);
        if let (Some(s), Some(radius)) = (v(&f["sphere"]["center"]), f["sphere"]["radius"].as_f64()) {
            return radius - dist_to_line(s, h.center, h.axis) < need
        }
        hi.min(span.1) - lo.max(span.0) >= 1e-3 && (box_unused < need || ex.edges_of(name).any(|e| {
            let en = e["name"].as_str().unwrap_or("");
            !h.faces.iter().any(|x| edge_touches(en, x))
                && ["start", "mid", "end"].iter().filter_map(|k| v(&e[*k])).any(|p| dist_to_line(p, h.center, h.axis) < need)
        }))
    }).and_then(|f| f["name"].as_str())
}

/// Slots that lie lengthwise beside an edge, closer than a hole of their width may: judged at their ends only (#130).
fn slot_sides(ex: &Extracted, factor: f64) -> Vec<Value> {
    // from one end to the other: only at the same height, two flanges can have a slot each
    let length_to = |h: &Hole, o: &Hole| -> Option<f64> {
        let (c, axis, way) = (h.center, h.axis, scale(h.closed_side?, -1.0));
        let to = sub(o.center, c);
        let (length, height) = (dot(to, way), dot(to, axis));
        let other = length <= 0.0 || (h.radius - o.radius).abs() > 1e-3 || norm(sub(sub(to, scale(way, length)), scale(axis, height))) > 0.05
            || height.abs() > (h.length + o.length) / 2.0 - 1e-3 || dot(way, o.closed_side?) < 0.999 || !parallel(axis, o.axis, 1e-3);
        (!other).then_some(length)
    };
    let mut out = Vec::new();
    let flat: Vec<(&str, V, V)> = ex.planes().iter().filter(|(i, _, _)| !truthy(&ex.faces[*i]["cylinder"]))
        .filter_map(|(i, n, p)| Some((ex.faces[*i]["name"].as_str()?, *n, *p))).collect();
    for (i, h) in ex.open_rounds.iter().enumerate() {
        // the nearest one is the slot's other end, one further on belongs to the next slot in the same line
        let end = ex.open_rounds.iter().enumerate().filter_map(|(j, o)| Some((length_to(h, o)?, j)))
            .fold(None::<(f64, usize)>, |best, x| if best.is_none_or(|b| x.0 < b.0) { Some(x) } else { best });
        if let Some((length, _)) = end.filter(|(_, j)| *j > i) {
            let (c, axis, way) = (h.center, h.axis, scale(h.closed_side.unwrap_or_default(), -1.0));
            let mut near: Option<(f64, &str)> = None;
            for &(name, n, p) in &flat {
                if dot(n, axis).abs() >= 0.1 || dot(n, way).abs() >= 0.1 { continue }
                let dist = dot(n, sub(p, c));
                if dist <= h.radius || near.is_some_and(|x| dist >= x.0 - 1e-3) { continue }
                let pts: Vec<V> = ex.ends_of(name).flat_map(|e| [e.start, e.end]).flatten().map(|p| sub(p, c)).collect();
                let span = |w: V| pts.iter().fold((f64::INFINITY, f64::NEG_INFINITY), |m, p| (m.0.min(dot(*p, w)), m.1.max(dot(*p, w))));
                let (us, ts) = (span(way), span(axis));
                if !pts.is_empty() && us.1 > 0.0 && us.0 < length && ts.1 > -h.length / 2.0 + 1e-3 && ts.0 < h.length / 2.0 - 1e-3 { near = Some((dist, name)) }
            }
            let need = factor * h.diameter();
            let Some((dist, name)) = near.filter(|x| x.0 < need - 1e-4) else { continue };
            out.push(json!({
                "rule": crate::edge_distance::RULE, "location": {"point": h.point, "face": h.faces[0]},
                "message": format!("Slot of width {:.1} mm runs {dist:.2} mm (middle line) beside face {name}: the edge distance is checked at slot \
                                    ends only, not along a slot (a hole there would need {need:.2} mm)", h.diameter()),
            }));
        }
    }
    out
}

/// The thinnest wall no rule measures: between two flat faces at a small angle, two cones on one axis or a cone and a cylinder,
/// two spheres. Only an estimate up to three times the wall wanted.
fn tapering_walls(body: &Value, ex: &Extracted, min_wall: f64) -> Vec<Value> {
    let close = 3.0 * min_wall;
    let mut found: Vec<(f64, &str, &str, V)> = Vec::new();
    let corners = |f: &Value| -> Vec<V> {
        let name = f["name"].as_str().unwrap_or_default();
        ex.ends_of(name).flat_map(|e| [e.start, e.mid.or(e.start), e.end]).flatten().collect()
    };
    let flat: Vec<(&Value, V, V, V, std::cell::OnceCell<Vec<V>>)> = ex.faces.iter().filter(|f| !truthy(&f["cylinder"]))
        .filter_map(|f| Some((f, v(&f["plane_normal"])?, v(&f["point"])?, v(&f["centroid"])?, Default::default()))).collect();
    fn name_of(f: &Value) -> &str { f["name"].as_str().unwrap_or("") }
    for (i, a) in flat.iter().enumerate() {
        for b in &flat[i + 1..] {
            if dot(a.1, b.1) > -0.966 || norm(cross(a.1, b.1)) < 1e-3 { continue } // more than 15 degrees apart, or parallel: that one is measured
            let (na, nb) = (name_of(a.0), name_of(b.0));
            if ex.edges_of(na).any(|e| edge_touches(e["name"].as_str().unwrap_or(""), nb)) { continue } // a wedge
            for (one, two) in [(a, b), (b, a)] {
                let n = two.1;
                let (p1, p2) = (one.4.get_or_init(|| corners(one.0)), two.4.get_or_init(|| corners(two.0)));
                if p1.is_empty() || p2.is_empty() { continue }
                let u = unit(cross(n, if n[0].abs() < 0.9 { [1.0, 0.0, 0.0] } else { [0.0, 1.0, 0.0] }));
                let boxes = [u, cross(n, u)].map(|w| p2.iter().fold((f64::INFINITY, f64::NEG_INFINITY, w), |m, p| (m.0.min(dot(*p, w)), m.1.max(dot(*p, w)), w)));
                for p in p1 {
                    let depth = dot(n, sub(two.2, *p));
                    if depth <= 1e-3 || depth > close || !boxes.iter().all(|(lo, hi, w)| lo - 1e-3 <= dot(*p, *w) && dot(*p, *w) <= hi + 1e-3) { continue }
                    let q = add(*p, scale(sub(one.3, *p), 0.05));
                    found.push((depth, na, nb, add(q, scale(n, dot(n, sub(two.2, q)) / 2.0))));
                }
            }
        }
    }
    // conical and cylindrical faces, but no holes: the walls around those are measured. Radius over the height along an axis
    let round = |f: &Value, axis: V, t: f64| match cone_of(f) { Some(c) => cone_radius(&c, axis, t), None => f["cylinder"]["radius"].as_f64().unwrap_or(0.0) };
    let line = |f: &Value| cone_of(f).map(|c| (c.apex, c.axis)).or_else(|| cyl_of(f).map(|c| (c.origin, unit(c.axis))));
    let open: std::collections::HashSet<&str> = ex.open_rounds.iter().flat_map(|h| h.faces.iter().map(String::as_str)).collect();
    let turned: Vec<(&Value, V, V, Vec<V>, bool)> = ex.faces.iter()
        .filter(|f| !f["name"].as_str().is_some_and(|n| ex.is_hole_face(n) || open.contains(n)))
        .filter_map(|f| { let (origin, axis) = line(f)?; Some((f, origin, axis, corners(f), cone_of(f).is_some())) }).collect();
    for (i, a) in turned.iter().enumerate() {
        for b in &turned[i + 1..] {
            if !a.4 && !b.4 { continue }
            let axis = a.2;
            if dist_to_line(b.1, a.1, axis) > 0.05 || !parallel(axis, b.2, 1e-3) || a.3.is_empty() || b.3.is_empty() { continue }
            let span = |pts: &[V]| pts.iter().fold((f64::INFINITY, f64::NEG_INFINITY), |m, p| (m.0.min(dot(*p, axis)), m.1.max(dot(*p, axis))));
            let (sa, sb) = (span(&a.3), span(&b.3));
            let (lo, hi) = (sa.0.max(sb.0), sa.1.min(sb.1));
            if hi - lo < 1e-3 { continue }
            let lean = |f: &Value| ((round(f, axis, hi) - round(f, axis, lo)) / (hi - lo)).atan();
            let (la, lb) = (lean(a.0), lean(b.0));
            let gaps = [lo, hi].map(|t| (round(a.0, axis, t) - round(b.0, axis, t)) * ((la + lb) / 2.0).cos());
            let (thin, thick) = (gaps[0].abs().min(gaps[1].abs()), gaps[0].abs().max(gaps[1].abs()));
            if gaps[0] * gaps[1] <= 0.0 || thin <= 1e-3 || thin > close || (la - lb).abs() > 15f64.to_radians() || hi - lo < 2.0 * thick { continue }
            let t = (lo + hi) / 2.0;
            let foot = add(a.1, scale(axis, t - dot(a.1, axis)));
            let Some(p) = v(&a.0["point"]) else { continue };
            let out = sub(p, foot);
            let out = unit(sub(out, scale(axis, dot(out, axis))));
            found.push((thin, name_of(a.0), name_of(b.0), add(foot, scale(out, (round(a.0, axis, t) + round(b.0, axis, t)) / 2.0))));
        }
    }
    let balls: Vec<(&Value, V, f64)> = ex.faces.iter().filter_map(|f| Some((f, v(&f["sphere"]["center"])?, f["sphere"]["radius"].as_f64()?))).collect();
    for (i, a) in balls.iter().enumerate() {
        for b in &balls[i + 1..] {
            let thin = (a.2 - b.2).abs() - norm(sub(a.1, b.1));
            let Some(p) = v(&a.0["point"]) else { continue };
            if thin > 1e-3 && thin <= close {
                found.push((thin, name_of(a.0), name_of(b.0), add(scale(add(a.1, b.1), 0.5), scale(unit(sub(p, a.1)), (a.2 + b.2) / 2.0))));
            }
        }
    }
    found.sort_by(|a, b| round4(a.0).total_cmp(&round4(b.0))); // stable, as in Python
    let mut pairs: Vec<(f64, &str, &str, V)> = Vec::new(); // each pair where it is thinnest
    for x in found { if !pairs.iter().any(|y| (y.1, y.2) == (x.1, x.2)) { pairs.push(x) } }
    pairs.truncate(256);
    // when nobody can say whether it is a wall or a gap: name it
    let there = classes(body["name"].as_str().unwrap_or(""), &pairs.iter().map(|x| x.3).collect::<Vec<_>>()).ok();
    let walls: Vec<_> = pairs.iter().enumerate().filter(|(i, _)| there.as_ref().is_none_or(|t| t[*i] == "inside")).map(|(_, x)| x).collect();
    let Some((thin, a, b, point)) = walls.first() else { return Vec::new() };
    let more = if walls.len() > 1 { format!(" and {} more like it", walls.len() - 1) } else { String::new() };
    vec![json!({
        "rule": crate::min_wall_thickness::RULE, "location": {"point": point, "body": body["name"]},
        "message": format!("Wall between the tapering or curved faces {a} and {b} (about {thin:.2} mm where it is thinnest){more} was not checked: \
                            only walls between parallel flat faces and around holes are measured"),
    })]
}

/// The notes of both rules, body by body; `factor` replaces the profile's edge distance as in the entry `hole-edge-distance`.
pub fn notes(design: &Design, profile: &Profile, factor: Option<f64>) -> Vec<Value> {
    let given = factor;
    let factor = factor.or(profile.cfg["other_edge_distance_factor"].as_f64()).or(profile.cfg["hole_edge_distance_factor"].as_f64()).unwrap_or(1.5);
    let min_wall = profile.cfg["min_wall_thickness"].as_f64().unwrap_or(0.0);
    design.bodies.iter().flat_map(|(body, ex)| {
        let mut out = hole_without_side(ex, body, given, profile);
        out.extend(slot_sides(ex, factor));
        out.extend(tapering_walls(body, ex, min_wall));
        out.extend(crate::min_wall_thickness::flat_wall_notes(body, ex, min_wall));
        out.extend(crate::undercut::notes(body, ex, profile));
        out
    }).collect()
}

/// A single rule's result with the notes that concern it.
pub fn beside(rule: &str, mut result: Value, design: &Design, profile: &Profile, factor: Option<f64>) -> Value {
    let notes: Vec<Value> = notes(design, profile, factor).into_iter().filter(|n| n["rule"] == rule).collect();
    if !notes.is_empty() { result["not_checked"] = json!(notes) }
    result
}

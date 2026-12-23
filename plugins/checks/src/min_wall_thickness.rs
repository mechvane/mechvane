// Rule `min_wall_thickness` (design_rules.py `_check_body` rule 1, second half, and the two blocks that follow it): the wall
// between a hole and the part's edge (or a hollow cylinder), the wall between neighbouring holes, and the smallest body
// dimension. The distances to the edge come from `hole_distances`, shared with `hole_edge_distance`.

use crate::common::*;
use crate::hole_distances::{classes, distances, edges_unasked};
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

/// geometry.thin_radial_walls: for each hole the thinnest wall under its limit around it and the point on the hole's surface.
fn thin_radial_walls(body: &str, holes: &[&Hole], limits: &[f64]) -> Result<Vec<Option<(f64, V)>>, PluginError> {
    use std::f64::consts::PI;
    const SKIN: f64 = 0.01;
    let mut rays: Vec<Ray> = Vec::new();
    for (j, h) in holes.iter().enumerate() {
        if limits[j] <= 2.0 * SKIN { continue }
        let n = (4 * (PI * h.radius / 2.0).ceil() as usize).clamp(24, 240);
        let u = unit(cross(h.axis, if h.axis[0].abs() < 0.9 { [1.0, 0.0, 0.0] } else { [0.0, 1.0, 0.0] }));
        let w = cross(h.axis, u);
        for (k, o) in holes.iter().enumerate() {
            if k == j { continue }
            if let Some((s, way)) = nearest_between_axes(h, o) { rays.push((j, add(h.center, scale(h.axis, s)), way)) }
        }
        for k in [-0.25, 0.0, 0.25] {
            let c = add(h.center, scale(h.axis, k * h.length));
            for i in 0..n {
                let a = 2.0 * PI * i as f64 / n as f64;
                rays.push((j, c, add(scale(u, a.cos()), scale(w, a.sin()))));
            }
        }
    }
    let at = |ray: &Ray, depth: f64| add(ray.1, scale(ray.2, holes[ray.0].radius + depth));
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
        let a = (step / holes[j].radius).min(PI / 4.0);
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

pub fn check(design: &Design, profile: &Profile) -> Value {
    let src = profile_source(CATALOG_ENTRY, RULE, profile);
    let min_wall = profile.cfg["min_wall_thickness"].as_f64().unwrap_or(0.0);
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
            let loc = json!({"point": h.point, "face": h.faces[0]});
            if w < min_wall - 1e-4 {
                thin_holes.push((&h.faces[0], w));
                let what = if h.closed_side.is_some() { "slot end" } else { "hole" };
                findings.push(finding(json!({
                    "rule": RULE, "status": "fail", "location": loc,
                    "message": format!("Wall thickness to edge is {w:.2} mm < {min_wall:.2} mm for {what} Ø {:.1} mm", h.diameter()),
                    "value": round4(w), "threshold": round4(min_wall),
                }), &src));
            } else {
                findings.push(finding(json!({
                    "rule": RULE, "status": "ok", "location": loc,
                    "message": format!("Wall thickness to edge is {w:.2} mm >= {min_wall:.2} mm"),
                    "value": round4(w), "threshold": round4(min_wall),
                }), &src));
            }
        }
        // wall between neighbouring holes (holes only, no open rounds)
        let holes = &ex.holes;
        for i in 0..holes.len() {
            for j in (i + 1)..holes.len() {
                let (h1, h2) = (&holes[i], &holes[j]);
                if !parallel(h1.axis, h2.axis, 1e-3) { continue }
                // coaxial holes (counterbore and bore of one stepped hole) are not adjacent holes
                if dist_to_line(h1.center, h2.center, h1.axis) < 0.05 { continue }
                // holes that do not overlap along their axis are separated by material along it
                let (t1, t2) = (dists[i].t_range, dists[j].t_range);
                let sign = if dot(h1.axis, h2.axis) > 0.0 { 1.0 } else { -1.0 };
                let mut r2 = [sign * t2.0, sign * t2.1];
                r2.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
                if t1.1.min(r2[1]) - t1.0.max(r2[0]) < 1e-3 { continue }
                let delta = sub(h1.center, h2.center);
                let proj = norm(sub(delta, scale(h1.axis, dot(delta, h1.axis))));
                let w = proj - (h1.radius + h2.radius);
                if w < min_wall - 1e-4 {
                    thin_holes.extend([(h1.faces[0].as_str(), w), (h2.faces[0].as_str(), w)]);
                    findings.push(finding(json!({
                        "rule": RULE, "status": "fail",
                        "location": {"point": h1.point, "face": h1.faces[0]},
                        "message": format!("Wall thickness between holes is {w:.2} mm < {min_wall:.2} mm ({} to {})", h1.faces[0], h2.faces[0]),
                        "value": round4(w), "threshold": round4(min_wall),
                    }), &src));
                }
            }
        }
        thin.push(thin_holes);
        // smallest body dimension
        let (lo, hi) = (v(&body["bbox"]["min"]).unwrap_or_default(), v(&body["bbox"]["max"]).unwrap_or_default());
        let min_dim = (0..3).map(|k| hi[k] - lo[k]).fold(f64::INFINITY, f64::min);
        if min_dim < min_wall - 1e-4 {
            let point = body.get("center_of_mass").cloned().unwrap_or_else(|| json!(lo));
            findings.push(finding(json!({
                "rule": RULE, "status": "fail",
                "location": {"point": point, "body": body["name"]},
                "message": format!("Body minimum dimension {min_dim:.2} mm < {min_wall:.2} mm"),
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
                "message": format!("Wall between two flat faces is {w:.2} mm < {min_wall:.2} mm"),
                "value": round4(w), "threshold": round4(min_wall),
            }), &src));
        }
    }
    for ((body, ex), thin_holes) in design.bodies.iter().zip(&thin) {
        // walls the distances above do not see: to slanted and curved faces, slot ends and crossing holes (#407). Where a wall
        // is reported already, only a thinner one counts. Last of all, with the commands the rest left over.
        let rounds: Vec<&Hole> = ex.holes.iter().chain(ex.open_rounds.iter()).collect();
        let limits: Vec<f64> = rounds.iter().map(|h| {
            thin_holes.iter().filter(|(f, _)| *f == h.faces[0]).map(|(_, w)| w - 0.02).fold(min_wall, f64::min)
        }).collect();
        match thin_radial_walls(body["name"].as_str().unwrap_or(""), &rounds, &limits) {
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
                    "message": format!("Wall beside {what} Ø {:.1} mm is {w:.2} mm < {min_wall:.2} mm at this point", h.diameter()),
                    "value": round4(w), "threshold": round4(min_wall),
                }), &src));
            },
        }
    }
    rule_result(findings)
}

// Rule `pocket_corner_radius`: CNC inside corners of vertical pockets (design_rules.py `_check_body` rule 6): a
// concave blend with a radius below the cutter limit, and a sharp 90° vertical inside edge.

use crate::common::*;
use serde_json::{Value, json};

const CATALOG_ENTRY: &str = include_str!("../../../katalog/eintraege/cnc/innenradius_vertikale_kanten_hubs.json");
pub const RULE: &str = "pocket_corner_radius";
/// Mechvane's own: the radius of a 3 mm end mill; the source gives a share of the depth only (mechvane/mechvane#4).
const DEFAULT_MIN: f64 = 1.5;

/// design_rules._corner_probes: points beside a vertical edge between two flat walls, or a flat and a round one, of which one lies in the
/// material only when the edge is an inside corner (mechvane/mechvane#1). Empty where the walls go on in one line (within 10 degrees).
fn corner_probes(f1: &Value, f2: &Value, mid: V, tool: V) -> Vec<V> {
    let upright = |f: &Value| v(&f["plane_normal"]).filter(|n| !truthy(&f["cylinder"]) && dot(*n, tool).abs() < 0.1).map(unit);
    let (n, other) = match (upright(f1), upright(f2)) {
        (Some(n), _) => (n, f2),
        (None, Some(n)) => (n, f1),
        _ => return Vec::new(),
    };
    let others = if let Some(o) = upright(other) { vec![o] } else {
        let Some(cyl) = cyl_of(other).filter(|c| dot(c.axis, tool).abs() > 0.9) else { return Vec::new() };
        let (axis, out) = (unit(cyl.axis), sub(mid, cyl.origin));
        let r = unit(sub(out, scale(axis, dot(out, axis))));
        vec![r, scale(r, -1.0)]
    };
    others.into_iter().filter(|o| dot(n, *o) < 10f64.to_radians().cos()).map(|o| add(mid, scale(unit(sub(n, o)), PROBE))).collect()
}

pub fn check(design: &Design, profile: &Profile) -> Value {
    let src = rule_source(CATALOG_ENTRY);
    let mut findings = Vec::new();
    if profile.cfg["check_pocket_corner_radius"].as_bool() == Some(true) {
        let min_r = profile.cfg["min_pocket_corner_radius"].as_f64().unwrap_or(DEFAULT_MIN);
        let tool = unit(profile.build_direction);
        for (body, ex) in &design.bodies {
            let first = findings.len();
            // faces by name; a later face of the same name wins, as in the Python dict
            let f_map: std::collections::HashMap<&str, &Value> = ex.faces.iter().filter_map(|f| Some((f["name"].as_str()?, f))).collect();
            for f in &ex.faces {
                let name = f["name"].as_str().unwrap_or_default();
                let Some(cyl) = f.get("cylinder").filter(|c| c.as_object().is_some_and(|o| !o.is_empty())) else { continue };
                let Some(touch) = blend_parts(name) else { continue };
                let Some(axis) = v(&cyl["axis"]) else { continue };
                if dot(axis, tool).abs() <= 0.9 { continue }
                let mut concave = false;
                if touch.len() >= 2 {
                    if let (Some(f1), Some(f2)) = (f_map.get(touch[0].as_str()).copied(), f_map.get(touch[1].as_str()).copied()) {
                        let (n1, n2) = (v(&f1["plane_normal"]), v(&f2["plane_normal"]));
                        let (c1, c2) = (centroid_or_point(f1), centroid_or_point(f2));
                        if let (Some(n1), Some(n2), Some(c1), Some(c2)) = (n1, n2, c1, c2) {
                            if dot(n1, tool).abs() < 0.1 && dot(n2, tool).abs() < 0.1 {
                                if let Some(p0) = v(&cyl["origin"]) {
                                    let (d1, d2) = (dot(sub(p0, c1), n1), dot(sub(p0, c2), n2));
                                    if d1 > 0.05 && d2 > 0.05 { concave = true }
                                }
                            }
                        }
                    }
                }
                if !concave { continue }
                let r = cyl["radius"].as_f64().unwrap_or(0.0);
                if r < min_r - 1e-4 {
                    let point = f.get("point").filter(|p| p.as_array().is_some_and(|a| !a.is_empty())).or_else(|| f.get("centroid"));
                    findings.push(finding(json!({
                        "rule": RULE,
                        "status": "fail",
                        "location": {"point": point, "face": name},
                        "message": format!("Internal pocket corner radius {r:.2} mm < {min_r:.2} mm: needs an end mill of less than {} mm (Mechvane's own limit; the Hubs CNC guide asks for ⅓ of the depth)", 2.0 * min_r),
                        "value": round4(r),
                        "threshold": round4(min_r),
                    }), &src));
                }
            }
            // rounds that are no fillet between two flat walls (drawn in the sketch, slot ends)
            let known: std::collections::HashSet<String> = findings[first..].iter().filter_map(|f: &Value| f["location"]["face"].as_str().map(str::to_string))
                .chain(ex.holes.iter().flat_map(|h| h.faces.clone())).collect();
            let radius = |f: &Value| f["cylinder"]["radius"].as_f64();
            let small = |f: &Value| radius(f).is_some_and(|r| r < min_r - 1e-4)
                && v(&f["cylinder"]["axis"]).is_some_and(|a| dot(a, tool).abs() > 0.9)
                && !f["name"].as_str().is_some_and(|n| known.contains(n));
            if ex.faces.iter().any(small) {
                let report = run("inspect.machinability", json!({"body": body["name"], "setups": [tool], "min_internal_radius_mm": min_r}));
                let unmeasured = report.as_ref().err().map(reason);
                let report = report.unwrap_or(Value::Null);
                let inside: Vec<u64> = report["issues"].as_array().into_iter().flatten()
                    .filter(|i| i["kind"] == "small_internal_radius").filter_map(|i| i["face"].as_u64()).collect();
                for (idx, f) in ex.faces.iter().enumerate() {
                    if !inside.contains(&(idx as u64)) || !small(f) { continue }
                    let r = radius(f).unwrap_or(0.0);
                    let point = f.get("point").filter(|p| p.as_array().is_some_and(|a| !a.is_empty())).or_else(|| f.get("centroid"));
                    findings.push(finding(json!({
                        "rule": RULE, "status": "fail",
                        "location": {"point": point, "face": f["name"]},
                        "message": format!("Internal pocket corner radius {r:.2} mm < {min_r:.2} mm: needs an end mill of less than {} mm (Mechvane's own limit; the Hubs CNC guide asks for ⅓ of the depth)", 2.0 * min_r),
                        "value": round4(r), "threshold": round4(min_r),
                    }), &src));
                }
                if let Some(why) = unmeasured {
                    findings.push(finding(json!({
                        "rule": RULE, "status": "warn", "location": {"body": body["name"]},
                        "message": format!("Corner radii drawn in a sketch were not checked: {why}"),
                        "value": null, "threshold": round4(min_r),
                    }), &src));
                }
            }
            let (mut corners, mut probes) = (Vec::new(), Vec::new());
            for e in &ex.edges {
                let (Some(p1), Some(p2)) = (v(&e["start"]), v(&e["end"])) else { continue };
                let along = sub(p2, p1);
                if norm(along) <= 0.5 || dot(unit(along), tool).abs() <= 0.9 { continue }
                let mut t: Vec<String> = e["touches"].as_array()
                    .map(|a| a.iter().filter_map(|x| x.as_str().map(str::to_string)).collect()).unwrap_or_default();
                if t.is_empty() { if let Some(n) = e["name"].as_str().filter(|n| n.contains('|')) { t = edge_base(n).split('|').map(str::to_string).collect() } }
                if t.len() < 2 { continue }
                let (Some(f1), Some(f2)) = (f_map.get(t[0].as_str()).copied(), f_map.get(t[1].as_str()).copied()) else { continue };
                let mid = scale(add(p1, p2), 0.5);
                let own = corner_probes(f1, f2, mid, tool);
                if own.is_empty() { continue }
                let angle = if truthy(&f1["plane_normal"]) && truthy(&f2["plane_normal"]) { "90° " } else { "" };
                corners.push((e, mid, angle, probes.len()..probes.len() + own.len()));
                probes.extend(own);
            }
            match points_inside(&body["name"], &probes) {
                Ok(inside) => for (e, mid, angle, range) in corners {
                    if !inside[range].contains(&true) { continue }
                    findings.push(finding(json!({
                        "rule": RULE,
                        "status": "fail",
                        "location": {"point": mid, "edge": e["name"]},
                        "message": format!("Sharp vertical inside corner at {} (radius 0 mm): CNC end mills cannot cut sharp {angle}internal corners; add a fillet or relief (Hubs CNC guide)", e["name"].as_str().unwrap_or("edge")),
                        "value": 0.0,
                        "threshold": round4(min_r),
                    }), &src));
                },
                Err(why) => findings.push(finding(json!({
                    "rule": RULE, "status": "warn", "location": {"body": body["name"]},
                    "message": format!("Sharp inside corners were not checked: {}", reason(&why)),
                    "value": null, "threshold": round4(min_r),
                }), &src)),
            }
        }
    }
    rule_result(findings)
}

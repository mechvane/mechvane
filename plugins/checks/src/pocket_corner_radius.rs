// Rule `pocket_corner_radius`: CNC inside corners of vertical pockets (design_rules.py `_check_body` rule 6): a
// concave blend with a radius below the cutter limit, and a sharp 90° vertical inside edge.

use crate::common::*;
use serde_json::{Map, Value, json};

const CATALOG_ENTRY: &str = include_str!("../../../katalog/eintraege/cnc/innenradius_vertikale_kanten_hubs.json");
pub const RULE: &str = "pocket_corner_radius";
const DEFAULT_MIN: f64 = 1.5;

/// design_rules._sharp_at_round: a flat and a round wall along the tool meet at `mid` in an inside corner, not in one line (a slot's
/// end) (#477): from the edge the round wall leads to the open side of the flat one, by more than 10 degrees.
fn sharp_at_round(n: V, flat: &Value, round: &Value, mid: V, tool: V) -> bool {
    let (Some(cyl), Some(cf), Some(cr)) = (cyl_of(round), v(&flat["centroid"]), v(&round["centroid"])) else { return false };
    let axis = unit(cyl.axis);
    // a narrow piece of a cylinder carries a plane_normal too: two pieces of one round meet at a seam, not in a corner
    if truthy(&flat["cylinder"]) || dot(n, tool).abs() >= 0.1 || dot(axis, tool).abs() <= 0.9 { return false }
    let out = sub(mid, cyl.origin);
    let mut along = unit(cross(axis, sub(out, scale(axis, dot(out, axis)))));
    if dot(along, sub(cr, mid)) < 0.0 { along = scale(along, -1.0) }
    let back = dot(along, sub(cf, mid)) > 0.0; // folded back over the flat wall: a corner under 90 degrees
    dot(along, n) > if back { 1e-3 } else { 10f64.to_radians().sin() }
}

pub fn check(design: &Design, profile: &Profile) -> Value {
    let src = rule_source(CATALOG_ENTRY);
    let mut findings = Vec::new();
    if profile.cfg["check_pocket_corner_radius"].as_bool() == Some(true) {
        let min_r = profile.cfg["min_pocket_corner_radius"].as_f64()
            .unwrap_or_else(|| catalog_value(CATALOG_ENTRY, &["mindest-eckenradius", "mindest-innenradius standard"]).unwrap_or(DEFAULT_MIN));
        let tool = unit(profile.build_direction);
        for (body, ex) in &design.bodies {
            let first = findings.len();
            // faces by name; a later face of the same name wins, as in the Python dict
            let mut f_map: Map<String, Value> = Map::new();
            for f in &ex.faces { if let Some(n) = f["name"].as_str() { f_map.insert(n.to_string(), f.clone()) ; } }
            for f in &ex.faces {
                let name = f["name"].as_str().unwrap_or_default();
                let Some(cyl) = f.get("cylinder").filter(|c| c.as_object().is_some_and(|o| !o.is_empty())) else { continue };
                let Some(touch) = blend_parts(name) else { continue };
                let Some(axis) = v(&cyl["axis"]) else { continue };
                if dot(axis, tool).abs() <= 0.9 { continue }
                let mut concave = false;
                if touch.len() >= 2 {
                    if let (Some(f1), Some(f2)) = (f_map.get(&touch[0]), f_map.get(&touch[1])) {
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
                        "message": format!("Internal pocket corner radius {r:.2} mm < {min_r:.2} mm: smaller than common CNC milling cutter radius (Hubs CNC guide)"),
                        "value": round4(r),
                        "threshold": round4(min_r),
                    }), &src));
                }
            }
            // rounds that are no fillet between two flat walls (drawn in the sketch, slot ends)
            let known: Vec<String> = findings[first..].iter().filter_map(|f: &Value| f["location"]["face"].as_str().map(str::to_string))
                .chain(ex.holes.iter().flat_map(|h| h.faces.clone())).collect();
            let radius = |f: &Value| f["cylinder"]["radius"].as_f64();
            let small = |f: &Value| radius(f).is_some_and(|r| r < min_r - 1e-4)
                && v(&f["cylinder"]["axis"]).is_some_and(|a| dot(a, tool).abs() > 0.9)
                && !known.iter().any(|k| f["name"] == k.as_str());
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
                        "message": format!("Internal pocket corner radius {r:.2} mm < {min_r:.2} mm: smaller than common CNC milling cutter radius (Hubs CNC guide)"),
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
            for e in &ex.edges {
                let (Some(p1), Some(p2)) = (v(&e["start"]), v(&e["end"])) else { continue };
                let vec = sub(p2, p1);
                let len = norm(vec);
                if len <= 0.5 { continue }
                let u = scale(vec, 1.0 / len);
                if dot(u, tool).abs() <= 0.9 { continue }
                let ename = e["name"].as_str();
                let mut t: Vec<String> = e["touches"].as_array()
                    .map(|a| a.iter().filter_map(|x| x.as_str().map(str::to_string)).collect()).unwrap_or_default();
                if t.is_empty() { if let Some(n) = ename.filter(|n| n.contains('|')) { t = edge_base(n).split('|').map(str::to_string).collect() } }
                if t.len() < 2 { continue }
                let (Some(f1), Some(f2)) = (f_map.get(&t[0]), f_map.get(&t[1])) else { continue };
                let mid = scale(add(p1, p2), 0.5);
                let (sharp, angle) = match (v(&f1["plane_normal"]), v(&f2["plane_normal"])) {
                    (Some(n1), Some(n2)) => {
                        if dot(n1, tool).abs() >= 0.1 || dot(n2, tool).abs() >= 0.1 { continue }
                        let (Some(c1), Some(c2)) = (centroid_or_point(f1), centroid_or_point(f2)) else { continue };
                        (dot(sub(c1, mid), n2) > 0.1 && dot(sub(c2, mid), n1) > 0.1, "90° ")
                    }
                    (Some(n), None) => (sharp_at_round(n, f1, f2, mid, tool), ""),
                    (None, Some(n)) => (sharp_at_round(n, f2, f1, mid, tool), ""),
                    _ => continue,
                };
                if sharp {
                    findings.push(finding(json!({
                        "rule": RULE,
                        "status": "fail",
                        "location": {"point": mid, "edge": e["name"]},
                        "message": format!("Sharp vertical inside corner at {} (radius 0 mm < {min_r:.2} mm): CNC end mills cannot cut sharp {angle}internal corners; add a fillet or relief (Hubs CNC guide)", ename.unwrap_or("edge")),
                        "value": 0.0,
                        "threshold": round4(min_r),
                    }), &src));
                }
            }
        }
    }
    rule_result(findings)
}

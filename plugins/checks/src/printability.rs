// Rule `printability`: FDM overhangs and holes below the minimum diameter (design_rules.py `_check_body` rule 3).

use crate::common::*;
use serde_json::{Map, Value, json};

const CATALOG_ENTRY: &str = include_str!("../../../katalog/eintraege/fertigung/druckbarkeit_ueberhang_lochdurchmesser.json");
/// design_rules.OVERHANG_TOL
const TOL: f64 = 0.5;
pub const RULE: &str = "printability";

/// design_rules._format_build_direction
fn direction_label(d: V) -> String {
    for (name, vec, text) in [("+Z", [0.0, 0.0, 1.0], "[0, 0, 1]"), ("-Z", [0.0, 0.0, -1.0], "[0, 0, -1]"),
                              ("+X", [1.0, 0.0, 0.0], "[1, 0, 0]"), ("-X", [-1.0, 0.0, 0.0], "[-1, 0, 0]"),
                              ("+Y", [0.0, 1.0, 0.0], "[0, 1, 0]"), ("-Y", [0.0, -1.0, 0.0], "[0, -1, 0]")] {
        if dot(d, vec) > 1.0 - 1e-6 { return format!("{name} ({text})") }
    }
    format!("[{}]", d.iter().map(|x| py_float(round4(*x))).collect::<Vec<_>>().join(", "))
}

/// design_rules `_check_body` rule 3, curved faces: SolidCraft measures them, faces of holes have their own rules.
fn curved(body: &Value, ex: &Extracted, d: V, max_oh: f64, label: &str, timeline: &Map<String, Value>, src: &Value, findings: &mut Vec<Value>) {
    let of_hole = |name: &str| ex.holes.iter().any(|h| h.faces.iter().any(|f| f == name))
        || feature_id(name).and_then(|id| timeline.get(&id.to_string())).is_some_and(|f| f["type"] == "HoleFeature");
    let name_of = |f: &Value| f["name"].as_str().unwrap_or_default().to_string();
    let names: Vec<String> = ex.faces.iter().filter(|f| v(&f["plane_normal"]).is_none()).map(name_of).filter(|n| !of_hole(n)).collect();
    if names.is_empty() { return }
    let report = run("inspect.overhang.report", json!({"body": body["name"], "direction": d, "angle": max_oh, "angle_tolerance_deg": TOL}));
    let unmeasured = match &report {
        Ok(r) => {
            let left: Vec<&Value> = r["unchecked"].as_array().into_iter().flatten()
                .filter_map(|u| u["face"].as_u64().and_then(|i| ex.faces.get(i as usize))).filter(|f| names.contains(&name_of(f))).collect();
            // a corner that looks up at its sample point is no overhang
            let look = if left.is_empty() { Value::Null } else {
                run("inspect.classify_points", json!({"body": body["name"], "points": left.iter().map(|f| &f["point"]).collect::<Vec<_>>()})).unwrap_or(Value::Null)
            };
            let left: Vec<String> = left.iter().enumerate()
                .filter(|(i, _)| v(&look["results"][*i]["normal"]).is_none_or(|n| dot(n, d) < 0.1)).map(|(_, f)| name_of(f)).collect();
            if left.is_empty() { None } else { Some(format!("SolidCraft could not measure {}", left.join(", "))) }
        }
        Err(e) => Some(reason(e)),
    };
    for o in report.unwrap_or(Value::Null)["faces"].as_array().into_iter().flatten() {
        let Some(name) = o["face"].as_u64().and_then(|i| ex.faces.get(i as usize)).map(name_of) else { continue };
        if !names.contains(&name) { continue }
        let angle = o["steepest_angle_deg"].as_f64().unwrap_or(0.0);
        findings.push(finding(json!({
            "rule": RULE, "status": "warn",
            "location": {"point": o["steepest_point_mm"], "face": name},
            "message": format!("Curved face {name} overhangs up to {angle:.0}° from the build direction {label} (limit {max_oh:.0}°, {:.0} mm² beyond it): support or another orientation",
                               o["area_mm2"].as_f64().unwrap_or(0.0)),
            "value": round4(angle), "threshold": round4(max_oh),
        }), src));
    }
    if let Some(why) = unmeasured {
        findings.push(finding(json!({
            "rule": RULE, "status": "warn", "location": {"body": body["name"]},
            "message": format!("Curved faces were not all checked for overhang: {why}"),
            "value": null, "threshold": round4(max_oh),
        }), src));
    }
}

pub fn check(design: &Design, profile: &Profile) -> Value {
    let src = profile_source(CATALOG_ENTRY, RULE, profile);
    let min_hole_text = profile.cfg["min_hole_text"].as_str().unwrap_or("minimum hole diameter of the profile");
    let max_oh = profile.cfg["max_overhang_angle"].as_f64();
    let min_hole_d = profile.cfg["min_hole_diameter"].as_f64().unwrap_or(0.0);
    let d = unit(profile.build_direction);
    let mut findings = Vec::new();
    for (body, ex) in &design.bodies {
        if min_hole_d > 0.0 { findings.extend(ex.guess_finding(RULE, body).map(|f| finding(f, &src))) }
        if let Some(max_oh) = max_oh {
            let label = direction_label(d);
            let h_min = bbox_corners(body).iter().map(|c| dot(*c, d)).fold(f64::INFINITY, f64::min);
            let sin_limit = (max_oh + TOL).min(90.0).to_radians().sin();
            for f in &ex.faces {
                let Some(n) = v(&f["plane_normal"]) else { continue };
                let nd = dot(n, d);
                if nd >= -0.01 { continue }
                let Some(centroid) = v(&f["centroid"]) else { continue };
                // the face on the build plate
                if nd <= -0.99 && (dot(centroid, d) - h_min).abs() < 0.05 { continue }
                if nd < -sin_limit {
                    let name = f["name"].as_str().unwrap_or_default();
                    findings.push(finding(json!({
                        "rule": RULE,
                        "status": "fail",
                        "location": {"point": centroid, "face": name},
                        "message": format!("Unsupported overhang on face {name} (normal {}, centroid {}) exceeds {max_oh:.0}° limit in build direction {label}",
                                           py_str(&f["plane_normal"]), py_str(&f["centroid"])),
                    }), &src));
                }
            }
            curved(body, ex, d, max_oh, &label, &design.timeline, &src, &mut findings);
        }
        for h in &ex.holes {
            let hd = h.diameter();
            if hd < min_hole_d - 1e-4 {
                findings.push(finding(json!({
                    "rule": RULE,
                    "status": "warn",
                    "location": {"point": h.point, "face": h.faces[0]},
                    "message": format!("Hole diameter {hd:.1} mm < {min_hole_d:.1} mm ({min_hole_text})"),
                    "value": round4(hd),
                    "threshold": round4(min_hole_d),
                }), &src));
            }
        }
    }
    rule_result(findings)
}

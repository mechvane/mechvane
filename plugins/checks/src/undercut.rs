// Rule `undercut`: CNC faces that look down above the part's bottom and so cannot be reached from the tool direction
// in 3-axis milling (design_rules.py `_check_body` rule 8).

use crate::common::*;
use serde_json::{Value, json};

const CATALOG_ENTRY: &str = include_str!("../../../katalog/eintraege/cnc/hinterschnitte_fraesen_hubs.json");
pub const RULE: &str = "undercut";

pub fn check(design: &Design, profile: &Profile) -> Value {
    let src = rule_source(CATALOG_ENTRY);
    let mut findings = Vec::new();
    if profile.cfg["check_undercuts"].as_bool() == Some(true) {
        let tool = unit(profile.build_direction);
        for (body, ex) in &design.bodies {
            let min_h = bbox_corners(body).iter().map(|c| dot(*c, tool)).fold(f64::INFINITY, f64::min);
            let hole_faces: Vec<&String> = ex.holes.iter().flat_map(|h| h.faces.iter()).collect();
            for f in &ex.faces {
                let name = f["name"].as_str().unwrap_or_default();
                if hole_faces.iter().any(|h| h.as_str() == name) || [":bore:", ":cbore:", ":csink:"].iter().any(|k| name.contains(k)) { continue }
                let Some(n) = v(&f["plane_normal"]) else { continue };
                if dot(n, tool) >= -0.1 { continue }
                let Some(pt) = centroid_or_point(f) else { continue };
                if dot(pt, tool) > min_h + 0.1 {
                    let shown = if v(&f["centroid"]).is_some() { &f["centroid"] } else { &f["point"] };
                    findings.push(finding(json!({
                        "rule": RULE,
                        "status": "warn",
                        "location": {"point": pt, "face": name},
                        "message": format!("Possible undercut on face {name} (normal {}, centroid {}): downward surface is not directly accessible from above in 3-axis CNC milling (Hubs CNC guide)",
                                           py_str(&f["plane_normal"]), py_str(shown)),
                    }), &src));
                }
            }
        }
    }
    rule_result(findings)
}

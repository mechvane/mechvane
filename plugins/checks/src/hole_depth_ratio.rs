// Rule `hole_depth_ratio`: CNC holes deeper than the catalog's twist-drill ratio (design_rules.py `_check_body` rule 7).

use crate::common::*;
use serde_json::{Value, json};

const CATALOG_ENTRY: &str = include_str!("../../../katalog/eintraege/cnc/bohrungstiefe_fraesen_hubs.json");
pub const RULE: &str = "hole_depth_ratio";
const DEFAULT_MAX: f64 = 10.0;

pub fn check(design: &Design, profile: &Profile) -> Value {
    let mut findings = Vec::new();
    if profile.cfg["check_hole_depth_ratio"].as_bool() == Some(true) {
        let max = profile.cfg["max_hole_depth_factor"].as_f64()
            .unwrap_or_else(|| catalog_value(CATALOG_ENTRY, &["typisch machbare"]).unwrap_or(DEFAULT_MAX));
        let src = rule_source(CATALOG_ENTRY);
        for (body, ex) in &design.bodies {
            findings.extend(ex.guess_finding(RULE, body).map(|f| finding(f, &src)));
            for h in &ex.holes {
                if h.has_cbore() { continue }
                let depth_val = eval_length(&h.feature["definition"]["depth"], h.length);
                let act = if depth_val != 0.0 { depth_val.min(h.length) } else { h.length };
                let d = h.diameter();
                if d > 1e-4 {
                    let ratio = act / d;
                    if ratio > max + 1e-4 {
                        findings.push(json!({
                            "rule": RULE,
                            "status": "warn",
                            "location": {"point": h.point, "face": h.faces[0]},
                            "message": format!("Hole depth-to-diameter ratio {ratio:.1} > {max:.1} (depth {act:.1} mm for Ø {d:.1} mm exceeds standard twist drill ratio 10 × d, Hubs CNC guide)"),
                            "value": round4(ratio),
                            "threshold": round4(max),
                            "source": src,
                        }));
                    }
                }
            }
        }
    }
    rule_result(findings)
}

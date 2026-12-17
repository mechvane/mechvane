// Rule `thread_depth`: threaded and blind holes need the engagement depth `thread_depth_factor × d`
// (design_rules.py `_check_body` rule 2).
//
// Differences to Python: the factor is the profile's; the material table (material saved in the part file or assigned to
// the bodies, `thread_depth_basis`) is not read. Without a matched thread (none sits on the hole's axis) the designation comes from the hole feature's `thread` field, else from the tap-drill table.

use crate::common::*;
use serde_json::{Value, json};

const CATALOG_ENTRY: &str = include_str!("../../../katalog/eintraege/schrauben/einschraubtiefe_werkstoffgruppen.json");
pub const RULE: &str = "thread_depth";

// ISO metric coarse threads: (nominal diameter, tap drill diameter), design_rules.ISO_METRIC_THREADS without the pitch
const ISO_TAP_DRILL: [(f64, f64); 12] = [
    (2.0, 1.6), (2.5, 2.05), (3.0, 2.5), (4.0, 3.3), (5.0, 4.2), (6.0, 5.0),
    (8.0, 6.8), (10.0, 8.5), (12.0, 10.2), (14.0, 12.0), (16.0, 14.0), (20.0, 17.5),
];

/// design_rules.match_iso_tap_drill: the thread whose tap drill is within ±0.15 mm of the diameter.
fn match_iso_tap_drill(d: f64) -> Option<(f64, f64)> {
    ISO_TAP_DRILL.iter().copied().find(|&(_, tap)| (d - tap).abs() <= 0.15)
}

/// `float(thread_spec[1:].split("X")[0].split("x")[0])` for a designation starting with M; None when it does not parse.
fn nominal_diameter(spec: &str) -> Option<f64> {
    if !spec.to_uppercase().starts_with('M') { return None }
    let rest: String = spec.chars().skip(1).collect();
    rest.split('X').next()?.split('x').next()?.trim().parse::<f64>().ok()
}

pub fn check(design: &Design, profile: &Profile) -> Value {
    let factor = profile.cfg["thread_depth_factor"].as_f64().unwrap_or(1.5);
    let src = profile_source(CATALOG_ENTRY, RULE, profile);
    let mut findings = Vec::new();
    for (_, ex) in &design.bodies {
        for h in &ex.holes {
            // counterbores are bolt head recesses, never threaded
            if h.has_cbore() { continue }
            let defn = &h.feature["definition"];
            // clearance holes carry fasteners through, never internal threads
            if defn.get("clearance").is_some() { continue }
            let th = h.thread.as_ref();
            // truthiness of the designation: Python's `th.get("designation") if th else feat_defn.get("thread")`
            let mut spec = match th {
                Some(t) => t["designation"].as_str().map(str::to_string),
                None => defn["thread"].as_str().map(str::to_string),
            }.filter(|s| !s.is_empty());
            let mut nom_d = spec.as_deref().and_then(nominal_diameter).filter(|d| *d != 0.0);
            if nom_d.is_none() && (h.is_blind || th.is_some() || truthy(&defn["thread"])) {
                if let Some((nom, tap)) = match_iso_tap_drill(h.diameter()) {
                    nom_d = Some(nom);
                    spec = Some(format!("M{nom:.0} tap drill (Kernloch Ø {tap:.1} mm)"));
                }
            }
            let depth = || {
                let v = eval_length(&defn["depth"], h.length);
                if v != 0.0 { v.min(h.length) } else { h.length }
            };
            // a matched thread gives the engagement as its own length
            let engaged = || th.map(|t| (t["end"].as_f64().unwrap_or(0.0) - t["start"].as_f64().unwrap_or(0.0)).abs());
            let loc = json!({"point": h.point, "face": h.faces[0]});
            if let Some(nom) = nom_d {
                let req = factor * nom;
                let act = engaged().unwrap_or_else(depth);
                let spec = spec.unwrap_or_default();
                let (status, rel) = if act < req - 1e-4 { ("fail", "<") } else { ("ok", ">=") };
                findings.push(finding(json!({
                    "rule": RULE, "status": status, "location": loc,
                    "message": format!("Thread engagement depth {act:.1} mm {rel} {req:.1} mm ({factor:.1} × d for {spec})"),
                    "value": round4(act), "threshold": round4(req),
                }), &src));
            } else if h.is_blind {
                let req = factor * h.diameter();
                let act = depth();
                if act < req - 1e-4 {
                    findings.push(finding(json!({
                        "rule": RULE, "status": "warn", "location": loc,
                        "message": format!("Blind hole depth {act:.1} mm < {req:.1} mm ({factor:.1} × d if intended for threaded fasteners)"),
                        "value": round4(act), "threshold": round4(req),
                    }), &src));
                }
            }
        }
    }
    rule_result(findings)
}

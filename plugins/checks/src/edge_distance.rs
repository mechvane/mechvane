// Rule `hole_edge_distance`: port of mechvane/design_rules.py `_check_body` rule 1 and `_extract_holes`.
//
// Probe without a cut: `classify` (common.rs) asks `inspect.classify_points` where Python makes a probe cut,
// because a `read` entry may not edit the design; see the plugin README, "Deviations from the Python version".
// `model.threads` is refused to a read entry in 0.50, so internal threads take no part in the classification.
// Not exercised by the reference parts, ported literally: the counterbore exception, the open round without
// a wall in reach (`inf`). Blind holes and thread matching only feed other rules and are left out.

use crate::common::*;
use crate::hole_distances::{distances, edges_unasked};
use crate::craft::plugin::types::PluginError;
use serde_json::{Value, json};

/// The catalog entry that states the rule's threshold, read at build time: the catalog stays the only source.
const CATALOG_ENTRY: &str = include_str!("../../../katalog/eintraege/schrauben/randabstand_bohrung_kante.json");
pub const RULE: &str = "hole_edge_distance";

fn check_body(body: &Value, ex: &Extracted, factor: f64, source: &Value) -> Vec<Value> {
    let (dists, unasked) = distances(body, ex);
    let mut out: Vec<Value> = ex.guess_finding(RULE, body).or(unasked.as_ref().map(|why| edges_unasked(RULE, body, why))).into_iter().collect();
    if !source.is_null() { for f in &mut out { f["source"] = source.clone() } }
    for (h, dd) in ex.holes.iter().chain(ex.open_rounds.iter()).zip(dists) {
        let Some(dist) = &dd.dist else { continue }; // an open round with no wall in reach on its closed side
        if h.has_cbore() { continue } // head recess: its bore counts
        if dist.edge_dist.is_infinite() { continue }
        let (d, closed) = (h.diameter(), h.closed_side);
        let (min_dist, nearest) = (dist.edge_dist, &dist.nearest);
        let req = factor * d;
        let what = if closed.is_some() { "Slot end" } else { "Hole" };
        let fail = min_dist < req - 1e-4;
        let message = if fail {
            format!("{what} edge distance {min_dist:.2} mm < {req:.2} mm ({factor:.1} × d for Ø {d:.1} mm) to face {nearest}")
        } else {
            format!("{what} edge distance {min_dist:.2} mm >= {req:.2} mm ({factor:.1} × d for Ø {d:.1} mm)")
        };
        let mut finding = json!({
            "status": if fail { "fail" } else { "ok" },
            "location": {"point": h.point, "face": h.faces[0]},
            "message": message,
            "value": round4(min_dist),
            "threshold": round4(req),
            "rule": RULE,
        });
        if !source.is_null() { finding["source"] = source.clone() }
        out.push(finding);
    }
    out
}

pub fn check(design: &Design, factor: f64, want_debug: bool) -> Result<Value, PluginError> {
    let source = rule_source(CATALOG_ENTRY);
    let mut findings = Vec::new();
    let mut debug = Vec::new();
    for (body, ex) in &design.bodies {
        findings.extend(check_body(body, ex, factor, &source));
        debug.extend(ex.debug.iter().cloned());
    }
    let status = if findings.iter().any(|f| f["status"] == "fail") { "fail" }
        else if findings.iter().any(|f| f["status"] == "warn") { "warn" } else { "ok" };
    let mut out = json!({RULE: {"status": status, "findings": findings}});
    if want_debug { out["debug"] = json!(debug) }
    Ok(out)
}

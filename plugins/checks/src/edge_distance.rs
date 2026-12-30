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

/// The factor for one hole and whether the material's basis holds for it: an explicit factor wins over the profile's; a material's
/// can hold for smooth through holes only (EN 1993-1-8, bolt clearance holes).
pub fn factor_of(h: &Hole, factor: Option<f64>, profile: &Profile) -> (f64, bool) {
    let smooth = h.closed_side.is_none() && !h.is_blind && h.thread.is_none() && !truthy(&h.feature["definition"]["thread"]);
    let other = if smooth { None } else { profile.cfg["other_edge_distance_factor"].as_f64() };
    (factor.or(other).or(profile.cfg["hole_edge_distance_factor"].as_f64()).unwrap_or(1.5), smooth)
}

fn check_body(body: &Value, ex: &Extracted, factor: Option<f64>, profile: &Profile, source: &Value) -> Vec<Value> {
    let (dists, unasked) = distances(body, ex);
    let mut out: Vec<Value> = ex.guess_finding(RULE, body).or(unasked.as_ref().map(|why| edges_unasked(RULE, body, why))).into_iter().collect();
    if !source.is_null() { for f in &mut out { f["source"] = source.clone() } }
    for (h, dd) in ex.holes.iter().chain(ex.open_rounds.iter()).zip(dists) {
        let Some(dist) = &dd.dist else { continue }; // an open round with no wall in reach on its closed side
        if h.has_cbore() { continue } // head recess: its bore counts
        if dist.edge_dist.is_infinite() { continue }
        let (d, closed) = (h.diameter(), h.closed_side);
        let (min_dist, nearest) = (dist.edge_dist, &dist.nearest);
        let (used, smooth) = factor_of(h, factor, profile);
        let basis = if factor.is_some() || !smooth { "" } else { profile.basis(RULE) };
        let factor = used;
        let req = factor * d;
        let what = if closed.is_some() { "Slot end" } else { "Hole" };
        let fail = min_dist < req - 1e-4;
        let unread = fail && h.unread; // the bore is narrower than `d`: no number to fail on
        let message = if unread {
            format!("Hole edge distance {min_dist:.2} mm to face {nearest} not checked: the hole's diameter could not be read")
        } else if fail {
            format!("{what} edge distance {min_dist:.2} mm < {req:.2} mm ({factor:.1} × d{basis} for Ø {d:.1} mm) to face {nearest}")
        } else {
            format!("{what} edge distance {min_dist:.2} mm >= {req:.2} mm ({factor:.1} × d{basis} for Ø {d:.1} mm)")
        };
        let mut finding = json!({
            "status": if unread { "warn" } else if fail { "fail" } else { "ok" },
            "location": {"point": h.point, "face": h.faces[0]},
            "message": message,
            "value": round4(min_dist),
            "threshold": (!unread).then(|| round4(req)),
            "rule": RULE,
        });
        if !source.is_null() { finding["source"] = source.clone() }
        out.push(finding);
    }
    out
}

pub fn check(design: &Design, factor: Option<f64>, profile: &Profile, want_debug: bool) -> Result<Value, PluginError> {
    let source = if factor.is_some() { rule_source(CATALOG_ENTRY) } else { profile_source(CATALOG_ENTRY, RULE, profile) };
    let mut findings = Vec::new();
    let mut debug = Vec::new();
    for (body, ex) in &design.bodies {
        findings.extend(check_body(body, ex, factor, profile, &source));
        debug.extend(ex.debug.iter().cloned());
    }
    let status = if findings.iter().any(|f| f["status"] == "fail") { "fail" }
        else if findings.iter().any(|f| f["status"] == "warn") { "warn" } else { "ok" };
    let mut out = json!({RULE: {"status": status, "findings": findings}});
    if want_debug { out["debug"] = json!(debug) }
    Ok(out)
}

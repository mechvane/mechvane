// Rule `min_wall_thickness` (design_rules.py `_check_body` rule 1, second half, and the two blocks that follow it): the wall
// between a hole and the part's edge (or a hollow cylinder), the wall between neighbouring holes, and the smallest body
// dimension. The distances to the edge come from `hole_distances`, shared with `hole_edge_distance`.

use crate::common::*;
use crate::hole_distances::distances;
use serde_json::{Value, json};

const CATALOG_ENTRY: &str = include_str!("../../../katalog/eintraege/fertigung/mindestwandstaerke_fdm_cnc.json");
pub const RULE: &str = "min_wall_thickness";

pub fn check(design: &Design, profile: &Profile) -> Value {
    let src = profile_source(CATALOG_ENTRY, RULE, profile);
    let min_wall = profile.cfg["min_wall_thickness"].as_f64().unwrap_or(0.0);
    let mut findings = Vec::new();
    for (body, ex) in &design.bodies {
        let dists = distances(body, ex);
        // wall to the edge, per hole and open round
        for (h, dd) in ex.holes.iter().chain(ex.open_rounds.iter()).zip(&dists) {
            let Some(dist) = &dd.dist else { continue };
            let w = dist.w_edge;
            let loc = json!({"point": h.point, "face": h.faces[0]});
            if w < min_wall - 1e-4 {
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
                    findings.push(finding(json!({
                        "rule": RULE, "status": "fail",
                        "location": {"point": h1.point, "face": h1.faces[0]},
                        "message": format!("Wall thickness between holes is {w:.2} mm < {min_wall:.2} mm ({} to {})", h1.faces[0], h2.faces[0]),
                        "value": round4(w), "threshold": round4(min_wall),
                    }), &src));
                }
            }
        }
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
        let report = run("inspect.machinability", json!({"body": body["name"], "min_wall_mm": min_wall}));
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
    rule_result(findings)
}

// Rule `countersink_clearance`: a countersink tool leaves its flat top face (`csink:base`) only when it cut material
// above the entry face, i.e. notched a neighbouring wall (design_rules.py `_check_body`, before rule 1). No profile
// switch: the rule runs for every profile.

use crate::common::*;
use serde_json::{Value, json};

const CATALOG_ENTRY: &str = include_str!("../../../katalog/eintraege/cnc/senkung_freiraum_nachbarwand.json");
pub const RULE: &str = "countersink_clearance";

pub fn check(design: &Design) -> Value {
    let src = rule_source(CATALOG_ENTRY);
    let mut findings = Vec::new();
    for (_, ex) in &design.bodies {
        for f in &ex.faces {
            let name = f["name"].as_str().unwrap_or_default();
            if name.split('#').next().unwrap_or("").ends_with(":csink:base") {
                let point = f.get("point").filter(|p| p.as_array().is_some_and(|a| !a.is_empty())).or_else(|| f.get("centroid"));
                findings.push(finding(json!({
                    "rule": RULE,
                    "status": "fail",
                    "location": {"point": point, "face": name},
                    "message": format!("Countersink cuts into material above its entry face (face {name}): a neighbouring wall is notched, move the hole away or use a counterbore"),
                }), &src));
            }
        }
        // the cone went through: its narrow end is wider than the bore it should lead into (#476)
        for h in &ex.holes {
            let Some(narrow) = h.narrow.filter(|n| h.unread || *n > h.diameter() + 0.02) else { continue };
            findings.push(finding(json!({
                "rule": RULE,
                "status": "warn",
                "location": {"point": h.point, "face": h.faces[0]},
                "message": if h.unread {
                    format!("Countersink is as deep as the material or deeper: nothing of the bore is left, the hole is Ø {narrow:.2} mm at its narrow end; the bore's own diameter could not be read")
                } else { format!("Countersink is deeper than the material: nothing of the bore Ø {:.1} mm is left, the hole is Ø {narrow:.2} mm at its narrow end", h.diameter()) },
                "value": round4(narrow),
                "threshold": (!h.unread).then(|| round4(h.diameter())),
            }), &src));
        }
    }
    rule_result(findings)
}

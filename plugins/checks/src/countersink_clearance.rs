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
    }
    rule_result(findings)
}

// Rule `horizontal_hole`: FDM holes whose axis lies across the build direction and whose diameter is above the
// catalog limit sag when bridged (design_rules.py `_check_body` rule 4).

use crate::common::*;
use serde_json::{Value, json};

const CATALOG_ENTRY: &str = include_str!("../../../katalog/eintraege/passungen/fdm_liegende_bohrungen_tropfenform.json");
pub const RULE: &str = "horizontal_hole";
// the defaults of design_rules._load_katalog_verfahrensregeln, kept for an entry without the value
const DEFAULT_MAX: f64 = 6.0;

pub fn check(design: &Design, profile: &Profile) -> Value {
    let mut findings = Vec::new();
    if profile.cfg["check_horizontal_holes"].as_bool() == Some(true) {
        let max = profile.cfg["max_horizontal_hole_diameter"].as_f64()
            .unwrap_or_else(|| catalog_value(CATALOG_ENTRY, &["grenzdurchmesser"]).unwrap_or(DEFAULT_MAX));
        let src = rule_source(CATALOG_ENTRY);
        let d_build = unit(profile.build_direction);
        for (body, ex) in &design.bodies {
            findings.extend(ex.guess_finding(RULE, body).map(|f| finding(f, &src)));
            for h in &ex.holes {
                let d = h.diameter();
                if dot(h.axis, d_build).abs() < 0.1 && d > max + 1e-4 {
                    findings.push(json!({
                        "rule": RULE,
                        "status": "warn",
                        "location": {"point": h.point, "face": h.faces[0]},
                        "message": format!("Horizontal hole Ø {d:.1} mm > {max:.1} mm: needs support or a teardrop/diamond profile to avoid bridging sag (Mechvane's own limit; the Hubs FDM guide describes the sag without a size)"),
                        "value": round4(d),
                        "threshold": round4(max),
                        "source": src,
                    }));
                }
            }
        }
    }
    rule_result(findings)
}

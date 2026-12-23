// Rule `thread_depth`: threaded and blind holes need the engagement depth `thread_depth_factor × d`
// (design_rules.py `_check_body` rule 2).
//
// The factor is the material's when one applies (argument `material`, else the material saved in the part file by
// `save_rules`, else the material assigned to the bodies in SolidCraft, as `design_rules.check` resolves it), else the
// profile's. The material table and the ISO tap-drill table are one shared file, `mechvane/data/thread_engagement.json`,
// embedded here and read by Python (`hole_tables.py`): no second truth (#372). Without a matched thread (none sits on the
// hole's axis) the designation comes from the hole feature's `thread` field, else from the tap-drill table.

use crate::common::*;
use crate::hole_distances::longest_run;
use crate::craft::plugin::types::PluginError;
use serde_json::{Value, json};

const CATALOG_ENTRY: &str = include_str!("../../../katalog/eintraege/schrauben/einschraubtiefe_werkstoffgruppen.json");
pub const RULE: &str = "thread_depth";

const TABLE: &str = include_str!("../../../mechvane/data/thread_engagement.json");

/// The shared table, parsed once. The file is embedded at build time and checked by Python's import, a broken one fails loudly.
fn table() -> &'static Value {
    static T: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
    T.get_or_init(|| serde_json::from_str(TABLE).expect("thread_engagement.json is valid JSON"))
}

/// The material the factor comes from: its factor and the message suffix (` in alu`, plus `, unverified value`), or why there is no factor.
pub struct Material { pub factor: f64, pub basis: String, pub unknown: Option<String> }

/// hole_tables.no_engagement_value: a named material without a value leaves the threads unchecked, the other rules run (#391).
fn without_value(material: &str) -> Material {
    let plastic = matches!(material.trim().to_lowercase().as_str(), "pla" | "petg" | "abs" | "asa");
    let hint = if plastic { "; use a heat-set insert or a thread-forming screw" } else { "" };
    Material { factor: 1.5, basis: String::new(), unknown: Some(format!("no engagement value for material '{material}'{hint}")) }
}

/// hole_tables.normalize_material: the canonical key of the engagement table, None when it has none.
fn normalize_material(material: &str) -> Option<String> {
    let t = table();
    let raw = material.trim().to_lowercase().replace('-', "_").replace(' ', "_");
    let canon = t["aliases"][raw.as_str()].as_str().unwrap_or(&raw).to_string();
    t["engagement_depths"].get(&canon).map(|_| canon)
}

fn material_of(name: &str) -> Option<Material> {
    let canon = normalize_material(name)?;
    let entry = &table()["engagement_depths"][canon.as_str()];
    let verified = entry["verified"].as_bool().unwrap_or(false);
    Some(Material {
        factor: entry["factor"].as_f64().unwrap_or(1.0),
        basis: format!(" in {canon}{}", if verified { "" } else { ", unverified value" }),
        unknown: None,
    })
}

/// `design_rules.saved_rules`: the `rules` object saved in the part file (profile, material; `save_rules`), Null for none. Read through `component.metadata` of the design itself;
/// this layer's entry under the current or the legacy key (mechvane.read_metadata).
pub fn saved_rules() -> Result<Value, PluginError> {
    let meta = run_kept("component.metadata", json!({"component": 0}))?;
    let ours = &meta["metadata"];
    let entry = [&ours["dev.mechvane"], &ours["io.github.nilsgollub.inventa"]].into_iter().find(|e| truthy(e)).cloned().unwrap_or(Value::Null);
    Ok(entry["rules"].clone())
}

/// design_rules.check's material choice: the argument, else `rules.material` of the part file's metadata (save_rules; `component.metadata` of the design itself, `document.metadata` is an edit command for the host),
/// else the one material assigned to the bodies (Default and unknown groups do not count). None leaves the profile's factor.
pub fn resolve_material(params: &Value) -> Result<Option<Material>, PluginError> {
    if let Some(m) = params["material"].as_str().filter(|m| !m.is_empty()) { return Ok(Some(material_of(m).unwrap_or_else(|| without_value(m)))) }
    if let Some(m) = saved_rules()?["material"].as_str().filter(|m| !m.is_empty()) { return Ok(Some(material_of(m).unwrap_or_else(|| without_value(m)))) }
    let measured = run_kept("inspect.measure", json!({}))?;
    let names: std::collections::BTreeSet<String> = measured["bodies"].as_array().into_iter().flatten()
        .filter_map(|b| b["material"].as_str()).filter(|m| *m != "Default").map(str::to_string).collect();
    if names.len() != 1 { return Ok(None) }
    // an unknown group is not an error here: the body's SolidCraft material may simply not be in the table
    Ok(names.iter().next().and_then(|n| material_of(n)))
}

/// design_rules.match_iso_tap_drill: the thread whose tap drill is within ±0.15 mm of the diameter, as (nominal, tap drill).
fn match_iso_tap_drill(d: f64) -> Option<(f64, f64)> {
    table()["iso_metric_threads"].as_array()?.iter()
        .filter_map(|t| Some((t[0].as_f64()?, t[2].as_f64()?)))
        .find(|&(_, tap)| (d - tap).abs() <= 0.15)
}

/// `float(thread_spec[1:].split("X")[0].split("x")[0])` for a designation starting with M; None when it does not parse.
fn nominal_diameter(spec: &str) -> Option<f64> {
    if !spec.to_uppercase().starts_with('M') { return None }
    let rest: String = spec.chars().skip(1).collect();
    rest.split('X').next()?.split('x').next()?.trim().parse::<f64>().ok()
}

pub fn check(design: &Design, profile: &Profile, material: Option<&Material>) -> Value {
    let factor = material.map(|m| m.factor).or(profile.cfg["thread_depth_factor"].as_f64()).unwrap_or(1.5);
    let basis = material.map(|m| m.basis.as_str()).unwrap_or("");
    let unknown = material.and_then(|m| m.unknown.as_deref());
    let src = profile_source(CATALOG_ENTRY, RULE, profile);
    let mut findings = Vec::new();
    for (body, ex) in &design.bodies {
        findings.extend(ex.guess_finding(RULE, body).map(|f| finding(f, &src)));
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
            let by_size = th.is_none() && !truthy(&defn["thread"]); // smooth: only its diameter says that it may become a thread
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
            // a screw holds in one lug at a time
            let run = || {
                // SolidCraft lists a thread per piece of the hole: together they reach from the first to the last
                let mut span: Option<(f64, f64)> = None;
                for x in design.threads.iter().filter(|x| th.is_some_and(|t| x["internal"] == true && x["body"] == t["body"])) {
                    let Some(p) = v(&x["axis_point"]) else { continue };
                    if dist_to_line(p, h.center, h.axis) >= 0.05 { continue }
                    let ta = dot(v(&x["axis"]).map(unit).unwrap_or(h.axis), h.axis);
                    for k in ["start", "end"] {
                        let t = dot(p, h.axis) + ta * x[k].as_f64().unwrap_or(0.0);
                        span = Some(span.map_or((t, t), |(a, b)| (a.min(t), b.max(t))));
                    }
                }
                longest_run(body, h, &ex.edges, span)
            };
            let loc = json!({"point": h.point, "face": h.faces[0]});
            if let Some(nom) = nom_d {
                let req = factor * nom;
                let act = engaged().unwrap_or_else(depth);
                let (piece, unsure) = match run() {
                    Ok(p) => (p, None),
                    Err(e) => (None, Some(format!("the hole is in several pieces and what lies between them could not be read: {}", reason(&e)))),
                };
                let act = piece.map_or(act, |r| if th.is_some() { r } else { act.min(r) });
                let spec = spec.unwrap_or_default();
                if let Some(why) = unknown.or(unsure.as_deref()) {
                    findings.push(finding(json!({
                        "rule": RULE, "status": "warn", "location": loc,
                        "message": format!("Thread engagement depth {act:.1} mm for {spec} not checked: {why}"),
                        "value": round4(act), "threshold": null,
                    }), &src));
                    continue;
                }
                // a smooth hole with the size of a tap drill can be a magnet or dowel pocket: a guess warns (#407)
                let short = act < req - 1e-4;
                let (status, rel) = if !short { ("ok", ">=") } else if by_size { ("warn", "<") } else { ("fail", "<") };
                let note = if short && by_size { ", if this smooth hole is to be tapped" } else { "" };
                findings.push(finding(json!({
                    "rule": RULE, "status": status, "location": loc,
                    "message": format!("Thread engagement depth {act:.1} mm {rel} {req:.1} mm ({factor:.1} × d for {spec}{basis}){note}"),
                    "value": round4(act), "threshold": round4(req),
                }), &src));
            } else if h.is_blind && unknown.is_none() {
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

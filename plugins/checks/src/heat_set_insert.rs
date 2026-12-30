// Rule `heat_set_insert`: holes marked as heat-set inserts need the Ruthex pilot hole diameter and depth
// (design_rules.py `_check_body` rule 5, FDM only). The sizes come from the catalog entry, as in Python.
//
// A hole without a matched thread (none of the threads sits on its axis) gets its size from the marker, the feature's `thread` field, the feature name or the pilot diameter.

use crate::common::*;
use serde_json::{Value, json};

const CATALOG_ENTRY: &str = include_str!("../../../katalog/eintraege/schrauben/gewindeeinsaetze_3ddruck_ruthex.json");
pub const RULE: &str = "heat_set_insert";

struct Spec { size: String, d_hole: f64, min_depth: f64, len: f64, code: String }

// design_rules._load_katalog_verfahrensregeln: the fallback when the entry gives no sizes
fn fallback() -> Vec<Spec> {
    [("M2", 3.2, 5.0, 4.0, "RX-M2x4"), ("M2.5", 4.0, 6.7, 5.7, "RX-M2.5x5.7"), ("M3", 4.0, 6.7, 5.7, "RX-M3x5.7"),
     ("M4", 5.6, 9.1, 8.1, "RX-M4x8.1"), ("M5", 6.4, 10.5, 9.5, "RX-M5x9.5"), ("M6", 8.0, 13.7, 12.7, "RX-M6x12.7"),
     ("M8", 9.6, 13.7, 12.7, "RX-M8x12.7")]
        .into_iter().map(|(s, d, m, l, c)| Spec { size: s.into(), d_hole: d, min_depth: m, len: l, code: c.into() }).collect()
}

/// The sizes of the catalog entry (`geltungsbereich.groesse`, in that order) with pilot hole, minimum depth, length and code.
fn specs() -> Vec<Spec> {
    let Ok(e) = serde_json::from_str::<Value>(CATALOG_ENTRY) else { return fallback() };
    let werte = e["werte"].as_array().cloned().unwrap_or_default();
    // a name given twice: the last one wins (dict comprehension)
    let by_name = |name: &str| werte.iter().rev().find(|w| w["name"].as_str() == Some(name)).and_then(|w| w["wert"].as_f64());
    let mut out = Vec::new();
    for size in e["geltungsbereich"]["groesse"].as_array().cloned().unwrap_or_default() {
        let Some(size) = size.as_str() else { continue };
        let (Some(d_hole), Some(min_depth)) = (by_name(&format!("{size} Vorlochbohrung")), by_name(&format!("{size} Mindestbohrungstiefe"))) else { continue };
        let prefix = format!("{size} Länge");
        let l_entry = werte.iter().find(|w| w["name"].as_str().is_some_and(|n| n.starts_with(&prefix) && !n.to_lowercase().contains("short")));
        let len = l_entry.and_then(|w| w["wert"].as_f64()).unwrap_or(min_depth - 1.0);
        let code = l_entry.and_then(|w| w["name"].as_str()).and_then(|n| n.split_whitespace().nth(2)).filter(|p| p.starts_with("RX-"))
            .map(str::to_string).unwrap_or_else(|| format!("RX-{size}"));
        out.push(Spec { size: size.to_string(), d_hole, min_depth, len, code });
    }
    if out.is_empty() { fallback() } else { out }
}

/// The first match of `(?:^|[^a-zA-Z0-9])(M\d+(?:\.\d+)?)(?:[^a-zA-Z0-9]|$)` (ignore case) in the text, upper-cased.
fn m_size_in(text: &str) -> Option<String> {
    let c: Vec<char> = text.chars().collect();
    let alnum = |ch: char| ch.is_ascii_alphanumeric();
    for i in 0..=c.len() {
        // the match starts with a non-alphanumeric separator (then M follows) or at the start of the text
        let m = if i == 0 { 0 } else if !alnum(c[i - 1]) { i } else { continue };
        if m >= c.len() || !matches!(c[m], 'M' | 'm') { continue }
        let mut j = m + 1;
        let d0 = j;
        while j < c.len() && c[j].is_ascii_digit() { j += 1 }
        if j == d0 { continue }
        let end_ok = |k: usize| k >= c.len() || !alnum(c[k]);
        // greedy: with the fraction first, then without
        if j < c.len() && c[j] == '.' {
            let mut k = j + 1;
            while k < c.len() && c[k].is_ascii_digit() { k += 1 }
            if k > j + 1 && end_ok(k) { return Some(c[m..k].iter().collect::<String>().to_uppercase()) }
        }
        if end_ok(j) { return Some(c[m..j].iter().collect::<String>().to_uppercase()) }
    }
    None
}

/// `(?:^|[_ -])(insert|ruthex|gewindeeinsatz|einschmelz)(?:[_ -]|$)` (ignore case): the name has one of the words as a part.
pub fn name_marks_insert(name: &str) -> bool {
    name.to_lowercase().split(['_', ' ', '-']).any(|p| matches!(p, "insert" | "ruthex" | "gewindeeinsatz" | "einschmelz"))
}

/// What marks the hole as an insert: a string (looked at for the M size) or just a yes.
enum Marker { Text(String), Yes }

fn marker_of(v: &Value) -> Marker { match v.as_str() { Some(s) => Marker::Text(s.to_string()), None => Marker::Yes } }

fn insert_marker(h: &Hole, profile: &Profile) -> Option<Marker> {
    let feat = &h.feature;
    let defn = &feat["definition"];
    let name = feat["name"].as_str().unwrap_or("");
    if truthy(&defn["insert"]) { return Some(marker_of(&defn["insert"])) }
    if defn["hole_type"].as_str() == Some("insert") || truthy(&defn["use_insert"]) { return Some(Marker::Yes) }
    if truthy(&defn["insert_norm"]) { return Some(marker_of(&defn["insert_norm"])) }
    if truthy(&feat["insert"]) { return Some(marker_of(&feat["insert"])) }
    if truthy(&feat["use_insert"]) { return Some(Marker::Yes) }
    if name_marks_insert(name) { return Some(Marker::Text(name.to_string())) }
    let cfg = if truthy(&profile.cfg["insert_holes"]) { &profile.cfg["insert_holes"] } else { &profile.cfg["inserts"] };
    match cfg {
        Value::Array(list) if !list.is_empty() => {
            let has = |s: &str| list.iter().any(|x| x.as_str() == Some(s));
            if has(name) || h.faces.iter().any(|f| has(f)) { return Some(Marker::Yes) }
        }
        Value::Bool(true) => return Some(Marker::Yes),
        _ => {}
    }
    None
}

pub fn check(design: &Design, profile: &Profile) -> Value {
    let mut findings = Vec::new();
    if truthy(&profile.cfg["check_heat_set_inserts"]) {
        let specs = specs();
        let find = |size: &str| specs.iter().find(|s| s.size == size);
        let src = profile_source(CATALOG_ENTRY, RULE, profile);
        for (body, ex) in &design.bodies {
            findings.extend(ex.guess_finding(RULE, body).map(|f| finding(f, &src)));
            findings.extend(ex.unsplit_finding(RULE, body).map(|f| finding(f, &src)));
            for h in &ex.holes {
                if h.has_cbore() { continue }
                let defn = &h.feature["definition"];
                if defn.get("clearance").is_some() { continue }
                let name = h.feature["name"].as_str().unwrap_or("");
                let Some(marker) = insert_marker(h, profile) else { continue };
                let mut size: Option<String> = None;
                if let Marker::Text(t) = &marker {
                    size = m_size_in(t).filter(|m| find(m).is_some());
                }
                if size.is_none() {
                    let spec = match &h.thread { Some(t) => t["designation"].as_str(), None => defn["thread"].as_str() };
                    if let Some(t) = spec.filter(|t| t.to_uppercase().starts_with('M')) {
                        let part = t.to_uppercase();
                        let part = part.split('X').next().unwrap_or("").split('-').next().unwrap_or("").trim().to_string();
                        if find(&part).is_some() { size = Some(part) }
                    }
                }
                if size.is_none() { size = m_size_in(name).filter(|m| find(m).is_some()) }
                if size.is_none() {
                    // by pilot hole diameter
                    size = specs.iter().find(|s| (h.diameter() - s.d_hole).abs() < 0.2).map(|s| s.size.clone());
                }
                let Some(spec) = size.as_deref().and_then(find) else { continue };
                let m = &spec.size;
                let depth_val = eval_length(&defn["depth"], h.length);
                let act = if depth_val != 0.0 { depth_val.min(h.length) } else { h.length };
                let loc = json!({"point": h.point, "face": h.faces[0]});
                let d = h.diameter();
                if d < spec.d_hole - 0.2 {
                    findings.push(finding(json!({
                        "rule": RULE, "status": "fail", "location": loc,
                        "message": format!("Hole Ø {d:.1} mm is too small for {m} heat-set insert: ruthex {} requires hole Ø {:.1} mm", spec.code, spec.d_hole),
                        "value": round4(d), "threshold": round4(spec.d_hole),
                    }), &src));
                } else if h.is_blind && act < spec.min_depth - 1e-4 {
                    findings.push(finding(json!({
                        "rule": RULE, "status": "fail", "location": loc,
                        "message": format!("Blind hole depth {act:.1} mm < {:.1} mm for {m} heat-set insert (ruthex {} requires L={:.1} mm + 1 mm clearance)", spec.min_depth, spec.code, spec.len),
                        "value": round4(act), "threshold": round4(spec.min_depth),
                    }), &src));
                }
            }
        }
    }
    rule_result(findings)
}

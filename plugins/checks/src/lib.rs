// Mechvane design rules as a SolidCraft command plugin (U2 #220, U3 #221).
//
// The Python code (mechvane/design_rules.py, mechvane/geometry.py) is the specification: same grouping,
// classification, distances, messages and rounding, so that the findings equal those of `mechvane check`.
// One module per rule (`edge_distance`), shared geometry helpers in `common`. An entry per rule and the entry
// `all-rules`, which runs every rule ported so far and merges their results under the rule names.

wit_bindgen::generate!({ path: "wit", world: "panel-plugin" });

use craft::plugin::types::{FieldFailure, PluginError};
use exports::craft::plugin::entry::Guest;
use serde_json::{Value, json};

mod common;
mod countersink_clearance;
mod edge_distance;
mod hole_distances;
mod hole_depth_ratio;
mod heat_set_insert;
mod horizontal_hole;
mod min_wall_thickness;
mod not_checked;
mod panel;
mod pocket_corner_radius;
mod printability;
mod thread_depth;
mod undercut;

struct Plugin;

/// The profile an entry runs with and its build direction.
fn profile_of(params: &Value) -> Result<common::Profile, PluginError> { profile_or(params, "fdm_0.4") }

/// Name of the profile as `design_rules.check` chooses it: the parameter, else the profile saved in the part file (`save_rules`),
/// else the default of the entry (`fdm_0.4`; the CNC rules default to `cnc_alu`, as their schema says).
fn profile_name(params: &Value, default: &str) -> Result<String, PluginError> {
    if let Some(p) = params["profile"].as_str() { return Ok(p.to_string()) }
    Ok(thread_depth::saved_rules()?["profile"].as_str().filter(|p| !p.is_empty()).unwrap_or(default).to_string())
}

fn profile_or(params: &Value, default: &str) -> Result<common::Profile, PluginError> {
    common::load_profile(&profile_name(params, default)?, params["build_direction"].as_str())
}

/// The profile of an entry whose thresholds the part's material can change (#47).
fn profile_with_material(params: &Value) -> Result<common::Profile, PluginError> {
    let mut profile = profile_of(params)?;
    if let Some(canon) = thread_depth::resolve_material(params)?.and_then(|m| m.canon) { profile.apply_material(&canon) }
    Ok(profile)
}

fn edge_distance(design: &common::Design, params: &Value, profile: &common::Profile) -> Result<Value, PluginError> {
    edge_distance::check(design, params["factor"].as_f64(), profile, params["debug"].as_bool().unwrap_or(false))
}

/// The result of one rule under its name. Moved: `json!` would copy it while the design is still in memory (mechvane/mechvane#11).
fn only(rule: &str, result: Value) -> Value { Value::Object([(rule.to_string(), result)].into_iter().collect()) }

/// Each finding carries the source of its rule, about a kilobyte. While the rules of `all-rules` run each source is kept once, in this list, and the
/// findings hold its number; `restore` gives them their own again (mechvane/mechvane#11).
#[derive(Default)]
struct Sources(Vec<Value>);

impl Sources {
    fn keep(&mut self, mut rule: Value) -> Value {
        for source in rule["findings"].as_array_mut().into_iter().flatten().filter_map(|f| f.get_mut("source")) {
            let at = self.0.iter().position(|s| s == source).unwrap_or_else(|| { self.0.push(source.clone()); self.0.len() - 1 });
            *source = json!(at);
        }
        rule
    }

    /// Stops when the memory is full; `enough_memory` then ends the run.
    fn restore(&self, rules: &mut Value) {
        let findings = rules.as_object_mut().into_iter().flat_map(|o| o.values_mut()).filter_map(|r| r.get_mut("findings")?.as_array_mut()).flatten();
        for source in findings.filter_map(|f| f.get_mut("source")) {
            let Some(own) = source.as_u64().and_then(|at| self.0.get(at as usize)) else { continue };
            if !common::room(common::SPARE) { return }
            *source = own.clone();
        }
    }
}

/// Every rule ported so far, results merged under the rule names (the shape of `design_rules.check` "rules"). The findings hold the numbers of their
/// sources in `sources`.
fn all_rules(design: &common::Design, params: &Value, profile: &common::Profile, material: Option<&thread_depth::Material>, sources: &mut Sources) -> Result<Value, PluginError> {
    let design = design;
    let mut out = serde_json::Map::new();
    // a rule that had to stop for want of memory has not found everything
    let mut whole = |rule: Value| common::enough_memory().map(|_| sources.keep(rule));
    let mut ed = edge_distance(&design, params, &profile)?;
    out.insert(edge_distance::RULE.into(), whole(ed[edge_distance::RULE].take())?);
    // `debug` (the hole groups of edge_distance) stays beside the rules when asked for
    if let Some(d) = ed.get("debug") { out.insert("debug".into(), d.clone()); }
    out.insert(horizontal_hole::RULE.into(), whole(horizontal_hole::check(&design, &profile))?);
    out.insert(hole_depth_ratio::RULE.into(), whole(hole_depth_ratio::check(&design, &profile))?);
    out.insert(thread_depth::RULE.into(), whole(thread_depth::check(&design, &profile, material))?);
    out.insert(heat_set_insert::RULE.into(), whole(heat_set_insert::check(&design, &profile))?);
    out.insert(countersink_clearance::RULE.into(), whole(countersink_clearance::check(&design))?);
    out.insert(printability::RULE.into(), whole(printability::check(&design, &profile))?);
    out.insert(pocket_corner_radius::RULE.into(), whole(pocket_corner_radius::check(&design, &profile))?);
    out.insert(undercut::RULE.into(), whole(undercut::check(&design, &profile))?);
    // last: it measures as much as the commands left over allow (a run has 256)
    out.insert(min_wall_thickness::RULE.into(), whole(min_wall_thickness::check(&design, &profile))?);
    // each rule says how many of its findings passed, as `ok_count` of `design_rules.check` (the findings themselves stay in the list)
    for (_, r) in out.iter_mut().filter(|(k, _)| k.as_str() != "debug") {
        let ok = r["findings"].as_array().map_or(0, |f| f.iter().filter(|f| f["status"] == "ok").count());
        r["ok_count"] = json!(ok);
    }
    Ok(Value::Object(out))
}

/// The overall verdict and summary beside the rules, worded as `design_rules.check` does (`status`, `verdict`, `profile`, `summary`).
/// A part without solid bodies is no pass.
fn add_verdict(out: &mut Value, design: &common::Design, profile: &str, notes: Vec<Value>) {
    // in the order of `design_rules.check` (the JSON map is sorted by name)
    const ORDER: [&str; 10] = ["min_wall_thickness", "hole_edge_distance", "thread_depth", "printability", "countersink_clearance",
        "horizontal_hole", "heat_set_insert", "pocket_corner_radius", "hole_depth_ratio", "undercut"];
    let rules: Vec<(String, String)> = ORDER.iter()
        .filter_map(|k| Some((k.to_string(), out[*k]["status"].as_str()?.to_string()))).collect();
    let names = |st: &str| rules.iter().filter(|(_, s)| s == st).map(|(k, _)| k.as_str()).collect::<Vec<_>>().join(", ");
    let (verdict, mut summary) = if design.bodies.is_empty() {
        ("warn", format!("Design check ({profile}): WARN - the part has no solid bodies"))
    } else if !names("fail").is_empty() {
        ("fail", format!("Design check ({profile}): FAIL - failed rules: {}", names("fail")))
    } else if !names("warn").is_empty() {
        ("warn", format!("Design check ({profile}): WARN - warnings in: {}", names("warn")))
    } else {
        ("ok", format!("Design check ({profile}): OK - all rules passed"))
    };
    if !notes.is_empty() { // no part of the verdict (#477)
        summary += &format!("; {} not checked (see not_checked)", notes.len());
        out["not_checked"] = json!(notes);
    }
    out["status"] = json!(verdict);
    out["verdict"] = json!(verdict);
    out["profile"] = json!(profile);
    out["summary"] = json!(summary);
}

/// The most a run may return; SolidCraft drops a larger result and with it the whole run.
const MAX_RESULT: usize = 1 << 20;

/// The result as text. One that is too large goes without the findings that passed, as `design_rules.check` gives it without `verbose`: they are
/// counted in `ok_count`, and `left_out` says so (mechvane/mechvane#11).
fn fitting(mut out: Value, most: usize) -> Result<String, PluginError> {
    common::enough_memory()?;
    if let Some(text) = written(&out, most) { return Ok(text) }
    let (mut passed, mut left) = (0, 0);
    for r in out.as_object_mut().into_iter().flat_map(|o| o.values_mut()) {
        let Some(findings) = r.get_mut("findings").and_then(Value::as_array_mut) else { continue };
        let all = findings.len();
        findings.retain(|f| f["status"] != "ok");
        let ok = all - findings.len();
        (passed, left) = (passed + ok, left + findings.len());
        r["ok_count"] = json!(ok);
    }
    out["left_out"] = json!(format!("{passed} findings that passed are only counted (ok_count): with them the result is larger than the 1 MiB one plugin run may return"));
    if let Some(text) = written(&out, most) { return Ok(text) }
    Err(common::too_large(&format!("its {left} warnings and failures are more than the 1 MiB one plugin run may return")))
}

/// The text of a result, None when it is longer than `most`: not written to its end to find that out.
fn written(out: &Value, most: usize) -> Option<String> {
    use std::fmt::Write;
    struct Text { text: String, most: usize }
    impl Write for Text {
        fn write_str(&mut self, s: &str) -> std::fmt::Result {
            let length = self.text.len() + s.len();
            if length > self.most { return Err(std::fmt::Error) }
            self.text.push_str(s);
            Ok(())
        }
    }
    let mut to = Text { text: String::new(), most };
    write!(to, "{out}").ok()?;
    Some(to.text)
}

impl Guest for Plugin {
    fn execute(entry: String, params: String) -> Result<String, PluginError> {
        common::reset_calls(entry == "all-rules");
        let params: Value = serde_json::from_str(&params).map_err(|e| invalid("params", e))?;
        let out = match entry.as_str() {
            "hole-edge-distance" => {
                let (design, profile) = (common::load_design()?, profile_with_material(&params)?);
                let factor = params["factor"].as_f64();
                not_checked::beside(edge_distance::RULE, edge_distance(&design, &params, &profile)?, &design, &profile, factor)
            }
            "min-wall-thickness" => {
                let (design, profile) = (common::load_design()?, profile_with_material(&params)?);
                not_checked::beside(min_wall_thickness::RULE, only(min_wall_thickness::RULE, min_wall_thickness::check(&design, &profile)), &design, &profile, None)
            }
            "horizontal-hole" => only(horizontal_hole::RULE, horizontal_hole::check(&common::load_design()?, &profile_of(&params)?)),
            "countersink-clearance" => only(countersink_clearance::RULE, countersink_clearance::check(&common::load_design()?)),
            "printability" => only(printability::RULE, printability::check(&common::load_design()?, &profile_of(&params)?)),
            "pocket-corner-radius" => only(pocket_corner_radius::RULE, pocket_corner_radius::check(&common::load_design()?, &profile_or(&params, "cnc_alu")?)),
            "undercut" => {
                let (design, profile) = (common::load_design()?, profile_or(&params, "cnc_alu")?);
                not_checked::beside(undercut::RULE, only(undercut::RULE, undercut::check(&design, &profile)), &design, &profile, None)
            }
            "hole-depth-ratio" => only(hole_depth_ratio::RULE, hole_depth_ratio::check(&common::load_design()?, &profile_of(&params)?)),
            "thread-depth" => only(thread_depth::RULE, thread_depth::check(&common::load_design()?, &profile_of(&params)?, thread_depth::resolve_material(&params)?.as_ref())),
            "heat-set-insert" => only(heat_set_insert::RULE, heat_set_insert::check(&common::load_design()?, &profile_of(&params)?)),
            "all-rules" => {
                let design = common::load_design()?;
                // the profile is chosen once: `component.metadata` is asked once, and the summary names the profile the rules ran with
                let name = profile_name(&params, "fdm_0.4")?;
                let mut profile = common::load_profile(&name, params["build_direction"].as_str())?;
                let material = thread_depth::resolve_material(&params)?;
                if let Some(canon) = material.as_ref().and_then(|m| m.canon.as_deref()) { profile.apply_material(canon) }
                let mut sources = Sources::default();
                let mut out = all_rules(&design, &params, &profile, material.as_ref(), &mut sources)?;
                let notes = not_checked::notes(&design, &profile, params["factor"].as_f64());
                sources.restore(&mut out);
                // The findings panel is a side effect: the returned JSON is the same with or without it, and a host that
                // refuses the panel calls (headless run, older host) must not turn a good check into an error; it is logged.
                if !common::room(common::SPARE) { common::enough_memory()? }
                if let Err(e) = panel::publish(&out, &design) { craft::plugin::log::log(craft::plugin::log::Level::Warn, &format!("findings panel not updated: {e:?}")) }
                // verdict and summary come after the panel, which reads the rules only
                add_verdict(&mut out, &design, &name, notes);
                out
            }
            panel::SELECT_ENTRY => panel::select(&params),
            _ => return Err(invalid("entry", format!("no entry `{entry}`"))),
        };
        fitting(out, MAX_RESULT)
    }
}

pub(crate) fn invalid(field: &str, reason: impl ToString) -> PluginError {
    PluginError::InvalidInput(FieldFailure { field: field.into(), reason: reason.to_string() })
}

impl exports::craft::plugin::ui_provider::Guest for Plugin {
    fn describe() -> craft::plugin::ui::Declarations { panel::describe() }
    // Clicks arrive as ordinary entry runs (`on_select`), so these hooks have nothing to do.
    fn on_event(_event: craft::plugin::ui::UiEvent) -> Result<(), PluginError> { Ok(()) }
    fn on_enter(_workspace: String) -> Result<(), PluginError> { Ok(()) }
    fn on_exit(_workspace: String) -> Result<(), PluginError> { Ok(()) }
}

export!(Plugin);

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn memory_as_in_the_manifest() {
        let manifest: Value = serde_json::from_str(include_str!("../mechvane-checks/plugin.json")).unwrap_or_default();
        assert_eq!(manifest["runtime"]["limits"]["memory_mib"].as_u64(), Some(common::MEMORY as u64 >> 20));
    }

    #[test]
    fn every_finding_gets_its_source_again() {
        let rule = |sources: [&str; 3]| json!({"status": "fail", "findings": sources.map(|s| json!({"status": "fail", "source": {"url": s}}))});
        let (a, b) = (rule(["x", "y", "x"]), json!({"status": "ok", "findings": [{"status": "ok"}, {"status": "ok", "source": {"url": "y"}}]}));
        let mut sources = Sources::default();
        let mut out = json!({"debug": {"findings": 1}, "a": sources.keep(a.clone()), "b": sources.keep(b.clone())});
        assert_eq!((sources.0.len(), &out["a"]["findings"][1]["source"]), (2, &json!(1)));
        sources.restore(&mut out);
        assert_eq!(out, json!({"debug": {"findings": 1}, "a": a, "b": b}));
    }

    #[test]
    fn large_result_keeps_warnings_and_failures() {
        let finding = |status: &str, n: usize| json!({"status": status, "message": "x".repeat(n)});
        let out = json!({"undercut": {"status": "fail", "findings": [finding("ok", 200), finding("fail", 9), finding("ok", 200), finding("warn", 9)]}, "verdict": "x"});
        // one that fits stays as it is
        assert_eq!(fitting(out.clone(), 1 << 20).ok(), Some(out.to_string()));
        let less: Value = serde_json::from_str(&fitting(out.clone(), 450).unwrap_or_default()).unwrap_or_default();
        assert_eq!(less["undercut"], json!({"status": "fail", "findings": [finding("fail", 9), finding("warn", 9)], "ok_count": 2}));
        assert!(less["left_out"].as_str().is_some_and(|t| t.starts_with("2 findings that passed")));
        // the warnings and failures alone are too many: said in words, never shortened
        assert!(matches!(fitting(out.clone(), 100), Err(PluginError::LimitExceeded(t)) if t.contains("its 2 warnings and failures") && !t.contains("one by one")));
        common::reset_calls(true);
        assert!(matches!(fitting(out, 100), Err(PluginError::LimitExceeded(t)) if t.contains("Run the rules one by one")));
    }
}

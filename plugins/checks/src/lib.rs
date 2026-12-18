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
mod panel;
mod pocket_corner_radius;
mod printability;
mod thread_depth;
mod undercut;

struct Plugin;

/// The profile an entry runs with (`fdm_0.4` unless given) and its build direction.
fn profile_of(params: &Value) -> Result<common::Profile, PluginError> { profile_or(params, "fdm_0.4") }

/// The same with the default of the entry: the CNC rules default to `cnc_alu`, as their schema says.
fn profile_or(params: &Value, default: &str) -> Result<common::Profile, PluginError> {
    common::load_profile(params["profile"].as_str().unwrap_or(default), params["build_direction"].as_str())
}

fn edge_distance(design: &common::Design, params: &Value, profile: &common::Profile) -> Result<Value, PluginError> {
    // an explicit factor wins over the profile's
    let factor = params["factor"].as_f64().or(profile.cfg["hole_edge_distance_factor"].as_f64()).unwrap_or(1.5);
    edge_distance::check(design, factor, params["debug"].as_bool().unwrap_or(false))
}

/// Every rule ported so far, results merged under the rule names (the shape of `design_rules.check` "rules").
fn all_rules(design: &common::Design, params: &Value) -> Result<Value, PluginError> {
    let design = design;
    let profile = profile_of(params)?;
    let mut out = serde_json::Map::new();
    let ed = edge_distance(&design, params, &profile)?;
    out.insert(edge_distance::RULE.into(), ed[edge_distance::RULE].clone());
    // `debug` (the hole groups of edge_distance) stays beside the rules when asked for
    if let Some(d) = ed.get("debug") { out.insert("debug".into(), d.clone()); }
    out.insert(min_wall_thickness::RULE.into(), min_wall_thickness::check(&design, &profile));
    out.insert(horizontal_hole::RULE.into(), horizontal_hole::check(&design, &profile));
    out.insert(hole_depth_ratio::RULE.into(), hole_depth_ratio::check(&design, &profile));
    out.insert(thread_depth::RULE.into(), thread_depth::check(&design, &profile, thread_depth::resolve_material(params)?.as_ref()));
    out.insert(heat_set_insert::RULE.into(), heat_set_insert::check(&design, &profile));
    out.insert(countersink_clearance::RULE.into(), countersink_clearance::check(&design));
    out.insert(printability::RULE.into(), printability::check(&design, &profile));
    out.insert(pocket_corner_radius::RULE.into(), pocket_corner_radius::check(&design, &profile));
    out.insert(undercut::RULE.into(), undercut::check(&design, &profile));
    Ok(Value::Object(out))
}

impl Guest for Plugin {
    fn execute(entry: String, params: String) -> Result<String, PluginError> {
        let params: Value = serde_json::from_str(&params).map_err(|e| invalid("params", e))?;
        let out = match entry.as_str() {
            "hole-edge-distance" => {
                let (design, profile) = (common::load_design()?, profile_of(&params)?);
                edge_distance(&design, &params, &profile)?
            }
            "min-wall-thickness" => json!({min_wall_thickness::RULE: min_wall_thickness::check(&common::load_design()?, &profile_of(&params)?)}),
            "horizontal-hole" => json!({horizontal_hole::RULE: horizontal_hole::check(&common::load_design()?, &profile_of(&params)?)}),
            "countersink-clearance" => json!({countersink_clearance::RULE: countersink_clearance::check(&common::load_design()?)}),
            "printability" => json!({printability::RULE: printability::check(&common::load_design()?, &profile_of(&params)?)}),
            "pocket-corner-radius" => json!({pocket_corner_radius::RULE: pocket_corner_radius::check(&common::load_design()?, &profile_or(&params, "cnc_alu")?)}),
            "undercut" => json!({undercut::RULE: undercut::check(&common::load_design()?, &profile_or(&params, "cnc_alu")?)}),
            "hole-depth-ratio" => json!({hole_depth_ratio::RULE: hole_depth_ratio::check(&common::load_design()?, &profile_of(&params)?)}),
            "thread-depth" => json!({thread_depth::RULE: thread_depth::check(&common::load_design()?, &profile_of(&params)?, thread_depth::resolve_material(&params)?.as_ref())}),
            "heat-set-insert" => json!({heat_set_insert::RULE: heat_set_insert::check(&common::load_design()?, &profile_of(&params)?)}),
            "all-rules" => {
                let design = common::load_design()?;
                let out = all_rules(&design, &params)?;
                // The findings panel is a side effect: the returned JSON is the same with or without it, and a host that
                // refuses the panel calls (headless run, older host) must not turn a good check into an error; it is logged.
                if let Err(e) = panel::publish(&out, &design) { craft::plugin::log::log(craft::plugin::log::Level::Warn, &format!("findings panel not updated: {e:?}")) }
                out
            }
            panel::SELECT_ENTRY => panel::select(&params),
            _ => return Err(invalid("entry", format!("no entry `{entry}`"))),
        };
        Ok(out.to_string())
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

// Thread engagement by material: the table `mechvane check` and `bolted_connection` read (mechvane/data/thread_engagement.json).

use crate::{Res, invalid, run};
use serde_json::{Value, json};

const TABLE: &str = include_str!("../../../mechvane/data/thread_engagement.json");

/// How much deeper than its thread a tapped blind hole of `size` is drilled (mm): e1 of DIN 76-1 table 2 (#424).
pub fn overhang(size: &str) -> Res<f64> {
    let t: Value = serde_json::from_str(TABLE).map_err(|e| invalid("size", e))?;
    t["blind_hole_overhang"]["e1"][size].as_f64().ok_or_else(|| invalid("size", format!("no blind hole overhang known for {size}")))
}

pub struct Engagement { pub name: String, pub factor: f64, pub verified: bool, pub source: String }

/// The factor for the asked material, else for the one SolidCraft has on the threaded body. A blind thread in a material without
/// a value is refused: a guessed engagement can strip.
pub fn engagement(asked: Option<&str>, body: &str) -> Res<Engagement> {
    let t: Value = serde_json::from_str(TABLE).map_err(|e| invalid("material", e))?;
    let name = match asked.filter(|m| !m.trim().is_empty()) {
        Some(m) => m.to_string(),
        None => run("inspect.measure", json!({}))?["bodies"].as_array().into_iter().flatten()
            .find(|b| b["name"] == body).and_then(|b| b["material"].as_str()).unwrap_or("Default").to_string(),
    };
    let raw = name.trim().to_lowercase().replace(['-', ' '], "_");
    let key = t["aliases"][raw.as_str()].as_str().unwrap_or(&raw).to_string();
    let e = &t["engagement_depths"][key.as_str()];
    let known = || t["engagement_depths"].as_object().map(|o| o.keys().cloned().collect::<Vec<_>>().join(", ")).unwrap_or_default();
    // plastics: a metric thread cut into a print is not reliable, mechvane recommends inserts there
    if key == "plastic" || ["pla", "petg", "abs", "asa"].contains(&raw.as_str()) {
        return Err(invalid("material", format!("no metric thread straight into {name}: use a through bolt or a heat-set insert")));
    }
    let factor = e["factor"].as_f64().ok_or_else(|| {
        invalid("material", format!("no thread engagement known for `{name}` ({body}); name the material: {}", known()))
    })?;
    Ok(Engagement { name: key, factor, verified: e["verified"] == true, source: e["source"].as_str().unwrap_or("").to_string() })
}

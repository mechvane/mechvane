// Mechvane's engineering knowledge as a read-only SolidCraft plugin (#591): search the catalog, read one entry, look up one
// row of a standard's table or one property of a material. No host commands, no network; of files only the store of the user's
// own sources (#594, `own.rs`), and only after the user allowed its folder and ran `connect`.
//
// Two packages come from this code: `mechvane-knowledge` with the public catalog alone, and with the feature `own-sources`
// `mechvane-knowledge-own`. SolidCraft's install window insists on every folder a manifest names, so a single package would
// shut out everyone without own sources. They become one again once a folder can be optional (README, solidcraft#35991).

wit_bindgen::generate!({ path: "wit", world: "command-plugin" });

pub mod answer;
pub mod catalog;
pub mod index;
pub mod lookup;
pub mod own;
pub mod py;
pub mod search;
pub mod text;
pub mod words;

use craft::plugin::types::{FieldFailure, PluginError};
#[cfg(feature = "own-sources")]
use craft::plugin::{files, user_storage};
use exports::craft::plugin::entry::Guest;
use search::Search;
use serde_json::{Value, json};

struct Plugin;

/// Keeps an answer under the 20 kB the built-in assistant reads, and the run within its fuel.
const MAX_WORDS: usize = 60;

fn invalid(field: &str, reason: impl ToString) -> PluginError {
    PluginError::InvalidInput(FieldFailure { field: field.into(), reason: reason.to_string() })
}

/// A text parameter; blank counts as left out.
fn text_param<'a>(params: &'a Value, name: &str) -> Result<Option<&'a str>, PluginError> {
    match params.get(name) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s.trim()).filter(|s| !s.is_empty())),
        Some(_) => Err(invalid(name, "must be a text")),
    }
}

fn required<'a>(params: &'a Value, name: &str) -> Result<&'a str, PluginError> {
    text_param(params, name)?.ok_or_else(|| invalid(name, "must be a non-empty text"))
}

/// Answers one entry of the plugin. `gate.py` calls it on the host, SolidCraft through `execute`.
pub fn run(entry: &str, params: &Value, catalog: &Search) -> Result<Value, PluginError> {
    match entry {
        "lookup" => match params.get("columns") {
            None | Some(Value::Null | Value::String(_) | Value::Array(_)) => Ok(lookup::lookup(params, catalog.entries())),
            Some(_) => Err(invalid("columns", "must be a list of column names")),
        },
        "entry" => Ok(answer::entry(required(params, "id")?, catalog.entries())),
        "search" => {
            let limit = match params.get("limit") {
                None | Some(Value::Null) => 5,
                Some(n) => n.as_f64().ok_or_else(|| invalid("limit", "must be a number"))?.clamp(1.0, 10.0) as usize,
            };
            let [area, material, process] = ["area", "material", "process"].map(|k| text_param(params, k));
            let question = required(params, "question")?;
            if question.split_whitespace().count() > MAX_WORDS {
                return Err(invalid("question", format!("at most {MAX_WORDS} words: ask for one topic at a time")));
            }
            Ok(catalog.answer(question, limit, area?, material?, process?))
        }
        _ => Err(invalid("entry", format!("no entry `{entry}`"))),
    }
}

/// The store in the folder the user allowed. Without that permission the host ends the run at the first read.
#[cfg(feature = "own-sources")]
fn own_entries() -> Result<Vec<Value>, &'static str> {
    let load = || own::load(|name| files::read_file(own::GRANT, name).ok());
    match load() {
        Err(own::BROKEN) => load(), // a check may have put a new store in place between two files
        out => out,
    }
}

/// Answers with the catalog and the user's own entries; says so when the own ones could not be used.
pub fn run_with(entry: &str, params: &Value, mut catalog: Search, own: Option<Result<Vec<Value>, &str>>) -> Result<Value, PluginError> {
    let problem = match own {
        None => None,
        Some(Err(why)) => Some(why.to_string()),
        Some(Ok(entries)) => {
            let twice = catalog.add(entries, entry == "search");
            (!twice.is_empty()).then(|| format!("{} (this id is in the catalog already, rename it); the others were used", twice.join(", ")))
        }
    };
    let mut out = run(entry, params, &catalog)?;
    if let Some(why) = problem {
        out["own_sources"] = json!(format!("{}{why}", own::NOT_USED));
    }
    Ok(out)
}

/// Turns the user's own sources on or off for all later calls.
#[cfg(feature = "own-sources")]
fn connect(params: &Value) -> Result<Value, PluginError> {
    if params["off"] == true {
        user_storage::remove(own::MARK)?;
        return Ok(json!({"connected": false, "note": "only the public catalog answers from now on"}));
    }
    Ok(match own_entries() {
        Ok(entries) => {
            user_storage::set(own::MARK, "true")?;
            json!({"connected": true, "entries": entries.len(), "note": "search, entry and lookup now answer from the user's own sources too, \
                marked `privat`; after a change only `mechvane sources check` is needed"})
        }
        // an earlier `connect` still holds: once the store is whole again, its entries are used
        Err(why) => json!({"connected": user_storage::get(own::MARK)?.as_deref() == Some("true"), "note": format!("{}{why}", own::NOT_USED)}),
    })
}

/// Whether this call may read the user's own sources.
#[cfg(feature = "own-sources")]
fn wants_own(params: &Value) -> Result<bool, PluginError> {
    match text_param(params, "sources")? {
        None | Some("all") => Ok(user_storage::get(own::MARK)?.as_deref() == Some("true")),
        Some("public") => Ok(false),
        Some(_) => Err(invalid("sources", "must be `all` or `public`")),
    }
}

impl Guest for Plugin {
    fn execute(entry: String, params: String) -> Result<String, PluginError> {
        let params: Value = serde_json::from_str(&params).map_err(|e| invalid("params", e))?;
        #[cfg(feature = "own-sources")]
        if entry == "connect" {
            return Ok(connect(&params)?.to_string());
        }
        #[cfg(feature = "own-sources")]
        let own = wants_own(&params)?.then(own_entries);
        #[cfg(not(feature = "own-sources"))]
        let own = None;
        Ok(run_with(&entry, &params, Search::load(), own)?.to_string())
    }
}

export!(Plugin);

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_embedded_entry_has_a_public_source_and_nothing_private() {
        let entries = catalog::entries();
        assert!(entries.len() >= 400, "only {} entries", entries.len());
        for e in &entries {
            let sources = e["quellen"].as_array().unwrap();
            assert!(!sources.is_empty() && sources.iter().all(|q| q["url"].as_str().unwrap().starts_with("http")), "{}", e["id"]);
            assert!(sources.iter().all(|q| q.get("werk").is_none() && q.get("zitat").is_none()) && e.get("_privat").is_none(), "{}", e["id"]);
        }
    }

    #[test]
    fn a_question_outside_the_catalog_finds_nothing() {
        let out = run("search", &json!({"question": "Kernreaktor Neutronenfluss Abschirmung"}), &Search::load()).unwrap();
        assert_eq!(out["hits"], json!([]));
    }

    #[test]
    fn an_unknown_id_gets_similar_ones_and_no_values() {
        let out = run("entry", &json!({"id": "oring_nutmasse_9mm_statisch"}), &Search::load()).unwrap();
        assert_eq!(out["error"], "no entry 'oring_nutmasse_9mm_statisch'");
        assert!(out["similar_ids"].as_array().unwrap().contains(&json!("oring_nutmasse_2mm_statisch")) && out.get("werte").is_none());
    }

    #[test]
    fn wrong_parameters_are_refused() {
        let catalog = Search::load();
        for (entry, params) in [
            ("search", json!({})),
            ("search", json!({"question": "  "})),
            ("search", json!({"question": "O-Ring", "material": 3})),
            ("search", json!({"question": "O-Ring", "limit": "many"})),
            ("search", json!({"question": "Nut ".repeat(61)})),
            ("lookup", json!({"table": "DIN 471", "columns": {"m": 1}})),
            ("entry", json!({})),
            ("nothing", json!({})),
        ] {
            assert!(run(entry, &params, &catalog).is_err(), "{entry} {params}");
        }
    }
}

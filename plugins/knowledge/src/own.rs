//! The user's own sources (#594): a store that `mechvane sources check` writes and the user allows as the folder `store`
//! when installing the plugin. The same checks as `load` of `mechvane/sources.py`.
//!
//! Reading a folder that is not allowed ends the whole run, and the plugin cannot catch that. So it reads the folder only after
//! `connect` has read it once and left a mark in the plugin's own settings; without the mark it answers from the catalog alone.

use serde_json::{Value, json};

const OVERVIEW: &str = "mechvane-sources.json";
const FORMAT: u64 = 1;
pub const MARK: &str = "own_sources";
/// Names the folder in the manifest.
pub const GRANT: &str = "store";

// the same words as in mechvane/sources.py
pub const NOT_USED: &str = "the user's own sources were not used: ";
pub const NO_STORE: &str = "no store in the folder, run `mechvane sources check`";
pub const BROKEN: &str = "the store is damaged or incomplete, run `mechvane sources check`";
pub const OTHER_FORMAT: &str = "the store was made by another version of Mechvane, run `mechvane sources check` with a version that fits";

/// `entries-<16 hex digits>-<number>.json`: nothing else is read, whatever the overview says.
fn is_part(name: &str) -> bool {
    let middle = name.strip_prefix("entries-").and_then(|n| n.strip_suffix(".json")).and_then(|n| n.split_once('-'));
    middle.is_some_and(|(stamp, n)| {
        stamp.len() == 16
            && stamp.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
            && !n.is_empty()
            && n.bytes().all(|b| b.is_ascii_digit())
    })
}

/// The entries of the store, marked as private, or why there are none. `read` gives a file's bytes, `None` when it is not there.
pub fn load(mut read: impl FnMut(&str) -> Option<Vec<u8>>) -> Result<Vec<Value>, &'static str> {
    let json = |bytes: Vec<u8>| serde_json::from_slice::<Value>(&bytes).map_err(|_| BROKEN);
    let top = json(read(OVERVIEW).ok_or(NO_STORE)?)?;
    if top["format"].as_u64() != Some(FORMAT) {
        return Err(OTHER_FORMAT);
    }
    let mut entries = Vec::new();
    for name in top["parts"].as_array().ok_or(BROKEN)? {
        let name = name.as_str().filter(|n| is_part(n)).ok_or(BROKEN)?;
        let mut part = json(read(name).ok_or(BROKEN)?)?;
        if !part["stamp"].is_string() || part["stamp"] != top["stamp"] {
            return Err(BROKEN);
        }
        let Value::Array(some) = part["entries"].take() else { return Err(BROKEN) };
        entries.extend(some);
    }
    if top["entries"].as_u64() != Some(entries.len() as u64) || !entries.iter().all(|e| e["id"].is_string()) {
        return Err(BROKEN);
    }
    for e in &mut entries {
        e["_privat"] = json!(true);
    }
    Ok(entries)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn store(top: &str, part: &str) -> Result<Vec<Value>, &'static str> {
        load(|name| match name {
            OVERVIEW => Some(top.into()),
            "entries-0123456789abcdef-1.json" => Some(part.into()),
            _ => None,
        })
    }

    #[test]
    fn a_store_is_read_whole_or_not_at_all() {
        let top = r#"{"format":1,"stamp":"s","parts":["entries-0123456789abcdef-1.json"],"entries":1}"#;
        let part = r#"{"stamp":"s","entries":[{"id":"own_a"}]}"#;
        assert_eq!(store(top, part).unwrap(), [json!({"id": "own_a", "_privat": true})]);
        assert_eq!(load(|_| None), Err(NO_STORE));
        assert_eq!(store(&top.replace(":1,\"stamp", ":2,\"stamp"), part), Err(OTHER_FORMAT));
        for (top, part) in [
            ("{", part),
            (top, "{"),
            (top, &part.replace("\"s\"", "\"t\"")),
            (top, r#"{"stamp":"s","entries":[]}"#),
            (top, r#"{"stamp":"s","entries":[{"no":"id"}]}"#),
            (&top.replace("cdef-1", "cdef-2"), part),
            (&top.replace("entries-0123456789abcdef-1.json", "../secret.json"), part),
        ] {
            assert_eq!(store(top, part), Err(BROKEN), "{top} {part}");
        }
    }
}

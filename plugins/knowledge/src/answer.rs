//! What an agent gets to read: search hits and whole entries, as `mechvane/katalog_suche.py` writes them (`hit`, `full_entry`,
//! `neighbours`). Only the sentences that name a tool of the MCP server differ; `gate.py` lists them.

use crate::lookup::{scope, source, thickness};
use crate::py;
use crate::search::Hit;
use crate::text::{normalize, tokens};
use serde_json::{Map, Value, json};
use std::collections::HashSet;

/// Values of a table that `entry` shows; larger tables come from the user's own sources.
const MAX_CELLS: usize = 400;
const STATEMENT_MAX: usize = 170;
const VALUES_MAX: usize = 4;
/// Hits with values, scope and source; the rest only id and statement.
const FULL_HITS: usize = 3;

pub const NOTE_NOTHING: &str = "nothing in the catalog covers this question: rephrase once with other technical terms, otherwise say that \
    the catalog has no source for it before answering from general knowledge";
pub const NOTE_WEAK: &str = "probably a gap, the best hit shares few words with the question. ";
pub const NOTE_HITS: &str = "candidates ranked by words, not meaning. `missing`: question words absent; if size, material or part is listed \
    or values do not cover it, say so, never carry over a neighbour. `weak: true` on a hit flags a missing material designation or weak \
    match. No `missing` is no proof: check size and material. The command `entry` gives the whole entry, `lookup` one row of a table";

fn str_of<'a>(v: &'a Value, key: &str) -> &'a str {
    v.get(key).and_then(Value::as_str).unwrap_or("")
}

fn list<'a>(v: &'a Value, key: &str) -> &'a [Value] {
    v.get(key).and_then(Value::as_array).map_or(&[], Vec::as_slice)
}

/// From the user's own sources.
pub fn private(e: &Value) -> bool {
    e["_privat"] == true
}

/// The table, or the start of one with more than `MAX_CELLS` values.
fn shown_table(tab: &Value) -> Value {
    let rows = list(tab, "zeilen");
    let keep = (MAX_CELLS / (list(tab, "schluessel").len() + list(tab, "spalten").len()).max(1)).max(3);
    if rows.len() <= keep {
        return tab.clone();
    }
    let mut out = tab.as_object().cloned().unwrap_or_default();
    out["zeilen"] = json!(rows[..keep]);
    out.insert("gekuerzt".into(), json!(format!("the first {keep} of {} rows, look up the others by their keys", rows.len())));
    Value::Object(out)
}

fn short(text: &str, n: usize) -> String {
    let text = text.split_whitespace().collect::<Vec<_>>().join(" ");
    if text.chars().count() <= n {
        return text;
    }
    format!("{}…", text.chars().take(n - 1).collect::<String>().trim_end())
}

fn value(w: &Value) -> String {
    let v = match (w.get("wert"), w.get("bereich").and_then(Value::as_array)) {
        (Some(v), _) => py::text(v),
        (None, Some(range)) => range.iter().map(py::text).collect::<Vec<_>>().join("–"),
        _ => "?".into(),
    };
    let unit = match str_of(w, "einheit") {
        "" | "-" => String::new(),
        u => format!(" {u}"),
    };
    format!("{}: {v}{unit}", str_of(w, "name"))
}

fn columns(table: &Value, key: &str) -> String {
    list(table, key).iter().map(|c| str_of(c, "spalte")).collect::<Vec<_>>().join(", ")
}

/// The `n`-th search hit.
pub fn hit(e: &Value, h: &Hit, question: &str, n: usize) -> Value {
    let mut out = Map::new();
    let mut put = |k: &str, v: Value| out.insert(k.to_string(), v);
    put("id", e["id"].clone());
    if n >= FULL_HITS {
        put("aussage", json!(short(str_of(e, "aussage"), 140)));
    } else {
        put("area", e["_area"].clone());
        put("aussage", json!(short(str_of(e, "aussage"), STATEMENT_MAX)));
        // values that share a word with the question ("M8", "Aluminium") first
        let asked: HashSet<String> = tokens(question).into_iter().collect();
        let mut values: Vec<&Value> = list(e, "werte").iter().collect();
        values.sort_by_cached_key(|w| {
            let name: HashSet<String> = tokens(str_of(w, "name")).into_iter().collect();
            std::cmp::Reverse(name.intersection(&asked).count())
        });
        let table = e.get("tabelle").filter(|t| t.is_object());
        if !values.is_empty() {
            let mut shown: Vec<String> = values.iter().take(VALUES_MAX).map(|w| value(w)).collect();
            if values.len() > VALUES_MAX {
                shown.push(format!("… {} more (command `entry`)", values.len() - VALUES_MAX));
            }
            put("werte", json!(shown));
        } else if table.is_none() {
            put("nur_regel", json!(true));
        }
        if let Some(t) = table {
            let (keys, cols) = (columns(t, "schluessel"), columns(t, "spalten"));
            let rows = list(t, "zeilen").len();
            put("tabelle", json!(format!("{} ({rows} rows; keys: {keys}; cols: {cols}; use the command `lookup`)", str_of(t, "norm"))));
        }
        if !list(e, "dickenbereiche").is_empty() {
            put("dickenbereiche", json!("strength depends on thickness and product form: read the whole `entry` before using a value"));
        }
        let mut shown = Map::new();
        for (k, v) in scope(e).as_object().into_iter().flatten().filter(|(k, _)| *k != "verfahren") {
            let all = v.as_array().unwrap();
            let mut some = all[..all.len().min(4)].to_vec();
            if all.len() > 4 {
                some.push(json!("…"));
            }
            shown.insert(k.clone(), Value::Array(some));
        }
        if !shown.is_empty() {
            put("geltungsbereich", Value::Object(shown));
        }
        put("pruefstatus", e["pruefstatus"].clone());
        if let Some(mut src) = source(e) {
            if let Some(place) = src.get("stelle").and_then(Value::as_str).map(|p| short(p, 70)) {
                src["stelle"] = json!(place);
            }
            put("quelle", src);
        }
    }
    if private(e) {
        put("privat", json!(true));
    }
    put("score", json!(h.score));
    if h.weak {
        put("weak", json!(true));
    }
    if !h.missing.is_empty() {
        put("missing", json!(h.missing));
    }
    Value::Object(out)
}

/// The whole entry for an id. An unknown id gets the ids that look alike.
pub fn entry(id: &str, entries: &[Value]) -> Value {
    let Some(e) = entries.iter().find(|e| e["id"] == id) else {
        let asked: HashSet<String> = tokens(&id.replace('_', " ")).into_iter().collect();
        let mut alike: Vec<(usize, &str)> = entries
            .iter()
            .map(|e| str_of(e, "id"))
            .map(|i| (normalize(i).split('_').filter(|w| asked.contains(*w)).count(), i))
            .filter(|(n, _)| *n > 0)
            .collect();
        alike.sort_by_key(|(n, i)| (std::cmp::Reverse(*n), *i));
        let alike: Vec<&str> = alike.into_iter().take(5).map(|(_, i)| i).collect();
        return json!({"error": format!("no entry {}", py::str_repr(id)), "similar_ids": alike});
    };
    let mut out = Map::new();
    let mut put = |k: &str, v: Value| out.insert(k.to_string(), v);
    put("id", e["id"].clone());
    put("area", e["_area"].clone());
    for k in ["aussage", "begruendung", "ausnahmen", "haerte", "pruefstatus", "herkunft"] {
        if !str_of(e, k).is_empty() {
            put(k, e[k].clone());
        }
    }
    put("werte", json!(list(e, "werte").iter().map(value).collect::<Vec<_>>()));
    if let Some(t) = e.get("tabelle").filter(|t| t.is_object()) {
        put("tabelle", shown_table(t));
    }
    if !list(e, "dickenbereiche").is_empty() {
        put("dickenbereiche", json!(list(e, "dickenbereiche").iter().map(thickness).collect::<Vec<_>>()));
    }
    put("geltungsbereich", scope(e));
    put("quellen", e["quellen"].clone());
    if private(e) {
        put("privat", json!(true));
    }
    put("nachbarn", neighbours(e, entries));
    Value::Object(out)
}

/// Related entries, outgoing and incoming.
fn neighbours(e: &Value, entries: &[Value]) -> Value {
    let id = str_of(e, "id");
    let mut out = Vec::new();
    let mut add = |relation: &Value, direction: &str, other: &str, found: Option<&Value>| {
        let kind = str_of(relation, "typ");
        let mut n = json!({"typ": kind, "richtung": direction, "id": other, "aussage": found.map(|x| short(str_of(x, "aussage"), 160))});
        if found.is_some_and(private) {
            n["privat"] = json!(true);
        }
        match (kind, direction) {
            ("ersetzt", "aus") => n["hinweis"] = json!(format!("this entry replaces {other}: use this one")),
            ("ersetzt", _) => n["hinweis"] = json!(format!("this entry is superseded by {other}: use that one")),
            ("widerspricht", _) => n["hinweis"] = json!("conflicting statement: compare scope and source before using either"),
            _ => {}
        }
        out.push(n);
    };
    for b in list(e, "beziehungen") {
        let target = str_of(b, "ziel");
        add(b, "aus", target, entries.iter().find(|x| x["id"] == target));
    }
    for x in entries.iter().filter(|x| x["id"] != id) {
        for b in list(x, "beziehungen").iter().filter(|b| b["ziel"] == id) {
            add(b, "ein", str_of(x, "id"), Some(x));
        }
    }
    Value::Array(out)
}

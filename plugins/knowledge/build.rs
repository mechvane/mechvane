//! Embeds the public part of the catalog (`katalog/eintraege/`), the search index over it and the glossary.

use serde_json::{Map, Value, json};
use std::path::{Path, PathBuf};
use std::{env, fs};

// the same code as at run time, so the index holds the words a question is split into
#[path = "src/index.rs"]
#[allow(dead_code)]
mod index;
#[path = "src/py.rs"]
#[allow(dead_code)]
mod py;
#[path = "src/text.rs"]
#[allow(dead_code)]
mod text;
#[path = "src/words.rs"]
#[allow(dead_code)]
mod words;

fn read(path: &Path) -> Value {
    println!("cargo:rerun-if-changed={}", path.display());
    let text = fs::read_to_string(path).unwrap_or_else(|e| panic!("{}: {e}", path.display()));
    serde_json::from_str(&text).unwrap_or_else(|e| panic!("{}: {e}", path.display()))
}

fn sorted(dir: &Path) -> Vec<PathBuf> {
    println!("cargo:rerun-if-changed={}", dir.display());
    let mut out: Vec<PathBuf> = fs::read_dir(dir).unwrap_or_else(|e| panic!("{}: {e}", dir.display())).map(|f| f.unwrap().path()).collect();
    out.sort();
    out
}

fn main() {
    println!("cargo:rerun-if-changed=build.rs");
    for module in ["index", "py", "text", "words"] {
        println!("cargo:rerun-if-changed=src/{module}.rs");
    }
    let root = PathBuf::from(env::var("CARGO_MANIFEST_DIR").unwrap()).join("../..");
    let mut entries = Vec::new();
    for area in sorted(&root.join("katalog/eintraege")).iter().filter(|p| p.is_dir()) {
        let name = area.file_name().unwrap().to_str().unwrap();
        for path in sorted(area).iter().filter(|p| p.extension().is_some_and(|x| x == "json")) {
            entries.extend(public_entry(&read(path), name));
        }
    }
    let out = PathBuf::from(env::var("OUT_DIR").unwrap());
    let write = |name: &str, text: String| fs::write(out.join(name), text).unwrap();
    write("index.json", serde_json::to_string(&index::build(&entries)).unwrap());
    write("entries.json", serde_json::to_string(&entries).unwrap());
    let glossary = index::glossary(&read(&root.join("mechvane/data/katalog_glossar.json")));
    write("glossary.json", serde_json::to_string(&glossary).unwrap());
}

/// The catalog's own fields, without quotes and retrieval dates. A source needs a public address and must not be a
/// book; an entry left without a source is dropped, and so is anything private.
fn public_entry(raw: &Value, area: &str) -> Option<Value> {
    if raw.get("_privat").is_some() {
        return None;
    }
    let sources: Vec<Value> = raw["quellen"]
        .as_array()?
        .iter()
        .filter(|q| q.get("werk").is_none_or(|w| w.as_str() == Some("")))
        .filter(|q| q["url"].as_str().is_some_and(|u| u.starts_with("https://") || u.starts_with("http://")))
        .map(|q| Value::Object(["url", "stelle"].iter().filter_map(|k| Some((k.to_string(), q.get(*k)?.clone()))).collect()))
        .collect();
    if sources.is_empty() {
        return None;
    }
    let mut out = Map::new();
    for key in ["id", "aussage", "begruendung", "ausnahmen", "haerte", "pruefstatus", "herkunft", "geltungsbereich", "werte", "dickenbereiche", "tabelle", "beziehungen"] {
        if let Some(v) = raw.get(key) {
            out.insert(key.into(), v.clone());
        }
    }
    out.insert("quellen".into(), json!(sources));
    out.insert("_area".into(), json!(area));
    Some(Value::Object(out))
}

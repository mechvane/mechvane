//! The data the build embeds: the public catalog entries, the search index over them and the glossary.

use crate::index::{Glossary, Index};
use serde_json::Value;

pub fn entries() -> Vec<Value> {
    serde_json::from_str(include_str!(concat!(env!("OUT_DIR"), "/entries.json"))).expect("entries.json is made by build.rs")
}

pub fn index() -> Index {
    serde_json::from_str(include_str!(concat!(env!("OUT_DIR"), "/index.json"))).expect("index.json is made by build.rs")
}

pub fn glossary() -> Glossary {
    serde_json::from_str(include_str!(concat!(env!("OUT_DIR"), "/glossary.json"))).expect("glossary.json is made by build.rs")
}

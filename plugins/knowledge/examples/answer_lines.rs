//! Answers one question per input line, `["lookup", {…}]`, for `gate.py`: thousands of questions without starting SolidCraft
//! for each. With a folder as argument also from that store of own sources (#594).

use mechvane_knowledge::{own, run, search::Search};
use serde_json::Value;
use std::io::{BufRead, Write, stdin, stdout};

fn main() {
    let mut catalog = Search::load();
    if let Some(store) = std::env::args().nth(1) {
        let entries = own::load(|name| std::fs::read(std::path::Path::new(&store).join(name)).ok()).expect("a whole store");
        assert!(catalog.add(entries, true).is_empty(), "an id of the store is in the catalog");
    }
    let mut out = stdout().lock();
    for line in stdin().lock().lines() {
        let (entry, params): (String, Value) = serde_json::from_str(&line.unwrap()).expect("one question per line");
        writeln!(out, "{}", run(&entry, &params, &catalog).expect("valid parameters")).unwrap();
    }
}

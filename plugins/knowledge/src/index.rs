//! What the search reads, made from the catalog when the plugin is built (`Index.__init__` and `_glossar` of
//! `mechvane/katalog_suche.py`): a question then costs no indexing.

use crate::py;
use crate::text::{self, is_plain_number, is_stop, normalize, raw_tokens, tokens};
use regex_lite::{Regex, RegexBuilder};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::{BTreeMap, HashMap, HashSet};
use std::sync::LazyLock;

/// A word repeated across the rows of a table counts at most this often, so large tables are not penalized.
const WERTE_MAX_TF: u32 = 3;

/// One word of the catalog.
#[derive(Serialize, Deserialize)]
pub struct Word {
    pub word: String,
    /// It stands in an entry's text and not only in the name of a source's section.
    pub content: bool,
    /// Entries holding it, with its weighted frequency.
    pub docs: Vec<(u32, f64)>,
}

#[derive(Serialize, Deserialize)]
pub struct Index {
    /// Sorted by word.
    pub words: Vec<Word>,
    pub lengths: Vec<f64>,
    pub avg_len: f64,
    /// Per entry the sizes in mm it applies to.
    pub ranges: Vec<Vec<(f64, f64)>>,
}

/// Key words -> targets, each target a phrase of catalog words.
pub type Section = BTreeMap<String, Vec<String>>;

#[derive(Serialize, Deserialize)]
pub struct Glossary {
    pub en: Section,
    pub de: Section,
}

fn str_of<'a>(v: &'a Value, key: &str) -> &'a str {
    v.get(key).and_then(Value::as_str).unwrap_or("")
}

fn list<'a>(v: &'a Value, key: &str) -> &'a [Value] {
    v.get(key).and_then(Value::as_array).map_or(&[], Vec::as_slice)
}

fn table_text(tab: &Value) -> Vec<String> {
    if !tab.is_object() {
        return Vec::new();
    }
    let mut parts = vec![str_of(tab, "norm").to_string(), str_of(tab, "kurzname").to_string()];
    parts.extend(list(tab, "alias").iter().map(py::text));
    let (keys, cols) = (list(tab, "schluessel"), list(tab, "spalten"));
    for c in keys.iter().chain(cols) {
        parts.extend(["spalte", "name", "einheit"].map(|k| str_of(c, k).to_string()));
    }
    let column_text = |c: &Value| format!("{} {} {}", str_of(c, "name"), str_of(c, "spalte"), str_of(c, "einheit")).trim().to_string();
    let mut column_texts: Vec<_> = cols.iter().map(|c| ((str_of(c, "spalte"), column_text(c)), 0)).collect();
    for row in list(tab, "zeilen") {
        for k in keys {
            let (name, unit) = (str_of(k, "name"), str_of(k, "einheit"));
            let Some(v) = row.get(str_of(k, "spalte")).filter(|v| !v.is_null()) else { continue };
            let text = if v.is_object() {
                let pick = |a: &'static str, b: &'static str| if v.get(a).is_some() { (a, &v[a]) } else { (b, v.get(b).unwrap_or(&Value::Null)) };
                let ((lo_word, lo), (hi_word, hi)) = (pick("ueber", "ab"), pick("bis", "unter"));
                match (lo.is_null(), hi.is_null()) {
                    (false, false) => format!("{name} >{}..{} {unit}", py::text(lo), py::text(hi)),
                    (false, true) => format!("{name} {lo_word} {} {unit}", py::text(lo)),
                    (true, false) => format!("{name} {hi_word} {} {unit}", py::text(hi)),
                    (true, true) => continue,
                }
            } else {
                format!("{} {} {unit}", str_of(k, "spalte"), py::text(v))
            };
            parts.push(text.trim().to_string());
        }
        for (text, used) in &mut column_texts {
            // the same text for every row: its words stop counting after WERTE_MAX_TF
            if *used < WERTE_MAX_TF && row.get(text.0).is_some() {
                *used += 1;
                parts.push(text.1.clone());
            }
        }
    }
    parts
}

/// An entry's fields: name, weight, text.
fn field_texts(e: &Value) -> [(&'static str, f64, String); 7] {
    let mut scope: Vec<String> = Vec::new();
    for v in e["geltungsbereich"].as_object().into_iter().flat_map(|o| o.values()) {
        match v {
            Value::Array(a) => scope.extend(a.iter().map(py::text)),
            Value::String(s) => scope.push(s.clone()),
            _ => {}
        }
    }
    let mut values: Vec<String> = list(e, "werte").iter().flat_map(|w| ["name", "einheit"].map(|k| str_of(w, k).to_string())).collect();
    values.extend(table_text(&e["tabelle"]));
    let sections: Vec<&str> = list(e, "quellen").iter().map(|q| str_of(q, "stelle")).collect();
    [
        ("id", 2.0, str_of(e, "id").replace('_', " ")),
        ("aussage", 1.5, str_of(e, "aussage").to_string()),
        ("geltungsbereich", 1.2, scope.join(" ")),
        ("werte", 1.0, values.join(" ")),
        ("begruendung", 0.6, str_of(e, "begruendung").to_string()),
        ("ausnahmen", 0.4, str_of(e, "ausnahmen").to_string()),
        ("stelle", 0.4, sections.join(" ")),
    ]
}

static MM_RANGE: LazyLock<Regex> = LazyLock::new(|| {
    RegexBuilder::new(r"(\d+(?:[.,]\d+)?)\s*(?:\.\.|bis|-)\s*(\d+(?:[.,]\d+)?)\s*mm\b").case_insensitive(true).build().unwrap()
});
// the character after the range takes the place of Python's look-ahead
static PLAIN_RANGE: LazyLock<Regex> = LazyLock::new(|| text::re(r"(\d+(?:[.,]\d+)?)\s*(?:\.\.|bis)\s*(\d+(?:[.,]\d+)?)(?:[^.\d]|$)"));

fn size_ranges(pattern: &Regex, source: &str, out: &mut Vec<(f64, f64)>) {
    if !source.contains("..") && !source.contains('-') && !source.to_ascii_lowercase().contains("bis") {
        return; // the signs of a range; the patterns are slow on a large table
    }
    let t = text::ascii_words(source);
    let mut at = 0;
    while let Some(m) = pattern.captures_at(&t, at) {
        let start = m.get(0).unwrap().start();
        if t[..start].ends_with(|c: char| c == '.' || c.is_ascii_digit()) {
            at = start + 1; // the tail of a longer number (Python's look-behind)
            continue;
        }
        at = m.get(2).unwrap().end();
        let n = |i: usize| m[i].replace(',', ".").parse::<f64>().unwrap();
        if n(1) < n(2) && n(2) <= 500.0 {
            out.push((n(1), n(2)));
        }
    }
}

pub fn build(entries: &[Value]) -> Index {
    let mut words: BTreeMap<String, Word> = BTreeMap::new();
    let (mut lengths, mut ranges) = (Vec::new(), Vec::new());
    for (d, e) in entries.iter().enumerate() {
        let mut length = 0.0;
        let mut sizes = Vec::new();
        let groesse: Vec<String> = e.get("geltungsbereich").map_or(&[][..], |g| list(g, "groesse")).iter().map(py::text).collect();
        size_ranges(&PLAIN_RANGE, &groesse.join(" "), &mut sizes);
        for (field, weight, content) in field_texts(e) {
            if ["aussage", "geltungsbereich", "werte"].contains(&field) {
                size_ranges(&MM_RANGE, &content, &mut sizes);
            }
            let mut seen: HashMap<String, u32> = HashMap::new();
            for tok in tokens(&content) {
                if field == "werte" {
                    let n = seen.entry(tok.clone()).or_default();
                    if *n >= WERTE_MAX_TF {
                        continue;
                    }
                    *n += 1;
                }
                if !(field == "werte" && is_plain_number(&tok)) {
                    length += weight;
                }
                let w = words.entry(tok.clone()).or_insert_with(|| Word { word: tok, content: false, docs: Vec::new() });
                w.content |= field != "stelle";
                match w.docs.last_mut() {
                    Some((last, tf)) if *last == d as u32 => *tf += weight,
                    _ => w.docs.push((d as u32, weight)),
                }
            }
        }
        lengths.push(length);
        ranges.push(sizes);
    }
    Index { words: words.into_values().collect(), avg_len: mean(&lengths), lengths, ranges }
}

impl Index {
    /// The index over the entries this one covers and `more` after them, as `build` over all of them would make it.
    pub fn extend(&mut self, more: &[Value]) {
        let first = self.lengths.len() as u32;
        let new = build(more);
        let mut words: BTreeMap<String, Word> = std::mem::take(&mut self.words).into_iter().map(|w| (w.word.clone(), w)).collect();
        for w in new.words {
            let docs = w.docs.into_iter().map(|(d, tf)| (d + first, tf));
            let known = words.entry(w.word.clone()).or_insert_with(|| Word { word: w.word, content: false, docs: Vec::new() });
            known.content |= w.content;
            known.docs.extend(docs);
        }
        self.words = words.into_values().collect();
        self.lengths.extend(new.lengths);
        self.ranges.extend(new.ranges);
        self.avg_len = mean(&self.lengths);
    }
}

fn mean(lengths: &[f64]) -> f64 {
    if lengths.is_empty() { 1.0 } else { lengths.iter().sum::<f64>() / lengths.len() as f64 }
}

fn or_else(a: Vec<String>, b: impl FnOnce() -> Vec<String>) -> Vec<String> {
    if a.is_empty() { b() } else { a }
}

/// A target without the joined and the split form of a hyphenated word side by side.
fn target(v: &str) -> String {
    let mut out: Vec<String> = Vec::new();
    for word in normalize(v).split_whitespace() {
        let joined = word.replace('-', "");
        let parts = tokens(&word.replace('-', " "));
        if word.contains('-') && parts.len() > 1 {
            out.extend(parts);
        } else {
            out.extend(or_else(tokens(&joined), || raw_tokens(&joined)));
        }
    }
    out.join(" ")
}

fn section(raw: &Value, blocked: &HashSet<String>) -> Section {
    let mut out = Section::new();
    let mut add = |key: String, targets: &[String]| {
        let known = out.entry(key).or_default();
        for t in targets {
            if !known.contains(t) {
                known.push(t.clone());
            }
        }
    };
    for (key, values) in raw.as_object().expect("a glossary section") {
        let k = or_else(raw_tokens(key), || normalize(key).split_whitespace().map(str::to_string).collect());
        if k.is_empty() {
            continue;
        }
        let targets: Vec<String> =
            values.as_array().into_iter().flatten().filter_map(Value::as_str).map(target).filter(|t| !t.is_empty()).collect();
        add(k.join(" "), &targets);
        if key.contains('-') {
            // also the split form, for "o ring gland" and for a joined word the catalog does not know
            let spaced = key.replace('-', " ");
            let parts = raw_tokens(&spaced);
            let stops = text::TOKEN.find_iter(&normalize(&spaced)).any(|t| is_stop(t.as_str()));
            if parts.len() >= 2 && parts != k && !blocked.contains(&parts.join(" ")) && !stops {
                add(parts.join(" "), &targets);
            }
        }
    }
    out
}

pub fn glossary(raw: &Value) -> Glossary {
    let en = section(&raw["en"], &HashSet::new());
    let de = section(&raw["de"], &en.keys().cloned().collect());
    Glossary { en, de }
}

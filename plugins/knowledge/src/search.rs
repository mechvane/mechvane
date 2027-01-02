//! Full-text search over the catalog: `suche` of `mechvane/katalog_suche.py`, step for step. `gate.py` asks both the same
//! questions and compares the whole answers.

use crate::catalog;
use crate::index::{Glossary, Index, Word};
use crate::text::{self, TOKEN, is_alpha, is_digits, is_plain_number, is_short, is_stop, normalize, re};
use crate::words::{FILLER, FILTER_WORDS, NON_DIM_PRE, UNITS};
use crate::{answer, py};
use regex_lite::Regex;
use serde_json::{Map, Value, json};
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::sync::LazyLock;

// see the constants of the same names in katalog_suche.py
const MIN_SCORE: f64 = 2.0;
const MIN_CONCEPTS_MULTI: usize = 3;
const MIN_MATCHES_MULTI: usize = 2;
const MIN_CONCEPTS_MANY: usize = 5;
const MIN_SCORE_MANY: f64 = 4.0;
const DIRECT_MATCH_MIN: f64 = 0.75;
const WEAK_SHARE: f64 = 0.4;
const WEAK_SCORE: f64 = 8.5;
const K1: f64 = 1.6;
const B: f64 = 0.6;
const COVERAGE_POWER: f64 = 0.5;
const UNPROVEN_FACTOR: f64 = 0.8;
const STEM_FACTOR: f64 = 0.9;
const COMPOUND_FACTOR: f64 = 0.6;
const GLOSSAR_FACTOR: f64 = 0.85;
const GLOSSAR_EN_RAW_FACTOR: f64 = 0.5;
const GLOSSAR_EN_FACTOR: f64 = 1.1;
const PLAIN_NUMERIC_WEIGHT: f64 = 0.5;
const RANGE_MATCH: f64 = 1.5;

/// Everyday German dimension adjectives and the catalog's nouns for them (`_DE_ADJ_NOUNS`).
const DE_ADJ_NOUNS: &[(&str, &[&str])] = &[
    ("tief", &["tiefe", "einschraubtiefe", "gewindetiefe", "nuttiefe", "bohrungstiefe"]),
    ("hart", &["haerte", "mindesthaerte"]),
    ("heiss", &["temperatur", "fuegetemperatur"]),
    ("duenn", &["mindestwandstaerke", "wandstaerke"]),
];
const DE_STEM_SUFFIXES: &[&str] =
    &["ungen", "ische", "ischen", "ischer", "iertes", "ierten", "ung", "heit", "keit", "isch", "ten", "tem", "ter", "tes"];
/// Compounds that say no more than their first part (`_SAME`).
const SAME: &[(&str, &str)] = &[("kernlochdurchmesser", "kernloch"), ("vorlochdurchmesser", "vorloch")];

static NORM: LazyLock<Regex> = LazyLock::new(|| re(r"(?:din|iso|en|vdi|astm|sae)\d"));
static NORM_START: LazyLock<Regex> = LazyLock::new(|| re(r"^(?:din|iso|en|vdi|astm|sae)\d"));
/// A material's own name or number: 6061, 1.4301, 304 stainless, s355, 17-4ph. Not a bearing 62xx or 63xx.
static DESIGNATION: LazyLock<Regex> = LazyLock::new(|| {
    re(r"\b(?:(?:[0-57-9]\d|6[014-9])\d{2}|\d\.\d{4}|(?:aisi )?\d{3} stainless(?: steel)?|aisi \d{3,4}|s\d{3}|\d+-\dph)\b")
});
static PH_NAME: LazyLock<Regex> = LazyLock::new(|| re(r"\bph(\d+)x(\d)\b"));
static QUANTITY: LazyLock<Regex> = LazyLock::new(|| re(r"\b(\d{4})\s*([a-z]+|°|1/min)"));
static THREAD: LazyLock<Regex> = LazyLock::new(|| re(r"^m\d+$"));
static SCOPE_TOKEN: LazyLock<Regex> = LazyLock::new(|| re(r"[a-z]+|\d+(?:\.\d+)?"));

fn is_unit(word: &str) -> bool {
    UNITS.binary_search(&word).is_ok()
}

/// Terms of which the best match counts once: a word of the question with its translations. A term of several words needs all.
type Concept = Vec<(String, f64)>;

pub struct Search {
    entries: Vec<Value>,
    index: Index,
    glossary: Glossary,
}

#[derive(Default, Clone)]
struct Score {
    sum: f64,
    subject_sum: f64,
    covered: f64,
    matched: Vec<String>,
    subject_matched: Vec<String>,
    direct: bool,
}

pub struct Hit {
    pub doc: usize,
    pub score: f64,
    pub missing: Vec<String>,
    pub weak: bool,
    subject_score: f64,
    matched: Vec<String>,
    subject_matched: Vec<String>,
    direct: bool,
}

#[derive(Clone)]
struct Match {
    tf: f64,
    word: String,
    whole: bool,
    direct: bool,
}

struct Postings {
    docs: BTreeMap<usize, (f64, String)>,
    idf: f64,
    direct: BTreeSet<usize>,
    /// Entries holding the whole word (`blech` is not held by `kupferblech`).
    whole: BTreeSet<usize>,
}

/// Python's `round(x, 3)`.
fn round3(x: f64) -> f64 {
    format!("{x:.3}").parse().unwrap()
}

/// Joins unique words in their first order.
fn join_unique<'a>(words: impl Iterator<Item = &'a str>) -> String {
    let mut out: Vec<&str> = Vec::new();
    for w in words {
        if !out.contains(&w) {
            out.push(w);
        }
    }
    out.join(" ")
}

/// Keeps the insertion order of Python's dict, and the larger factor.
struct Factors<'a> {
    order: Vec<(&'a str, f64)>,
    at: HashMap<&'a str, usize>,
}

impl<'a> Factors<'a> {
    fn raise(&mut self, word: &'a str, factor: f64) {
        match self.at.get(word) {
            Some(&i) => self.order[i].1 = self.order[i].1.max(factor),
            None => {
                self.at.insert(word, self.order.len());
                self.order.push((word, factor));
            }
        }
    }
}

/// Numbers of the question that may be a size in mm (`_mm_range_nums`).
fn size_numbers(question: &str) -> HashSet<String> {
    let q = normalize(question).replace('-', " ");
    let toks: Vec<(String, usize)> = TOKEN.find_iter(&q).map(|m| (m.as_str().replace(',', "."), m.end())).collect();
    let mut out = HashSet::new();
    for (i, (tok, end)) in toks.iter().enumerate() {
        let after: String = q[*end..].chars().take(3).collect();
        if !is_plain_number(tok) || after.trim_start().starts_with(['°', '%']) {
            continue;
        }
        let next = toks.get(i + 1).map_or("", |t| t.0.as_str());
        let prev = if i > 0 { toks[i - 1].0.as_str() } else { "" };
        if next == "mm" || !(is_unit(next) || NON_DIM_PRE.contains(&prev) || THREAD.is_match(prev)) {
            out.insert(tok.clone());
        }
    }
    out
}

fn tokens_match(needle: &[&str], hay: &[&str]) -> bool {
    !needle.is_empty() && needle.iter().all(|n| hay.iter().any(|h| h == n || (is_alpha(n) && n.len() >= 3 && h.starts_with(n))))
}

/// The filter value and the catalog's words for each part of it.
fn filter_words(want: &str) -> Vec<String> {
    let w = normalize(want).trim().to_string();
    let mut rest = format!(" {} ", w.replace('-', " ").split_whitespace().collect::<Vec<_>>().join(" "));
    let mut out = vec![w];
    for (key, words) in FILTER_WORDS {
        let key = format!(" {key} ");
        if rest.contains(&key) {
            out.extend(words.iter().map(|w| w.to_string()));
            rest = rest.replace(&key, " | ");
        }
    }
    out
}

fn scope_values<'a>(entry: &'a Value, key: &str) -> &'a [Value] {
    entry["geltungsbereich"].get(key).and_then(Value::as_array).map_or(&[], Vec::as_slice)
}

fn in_scope(values: &[Value], wanted: &[String]) -> bool {
    fn toks(t: &str) -> Vec<&str> {
        SCOPE_TOKEN.find_iter(t).map(|m| m.as_str()).collect()
    }
    values.iter().map(|v| normalize(&py::text(v))).any(|v| {
        let have = toks(&v);
        wanted.iter().any(|cand| {
            let want = toks(cand);
            *cand == v || tokens_match(&want, &have) || tokens_match(&have, &want)
        })
    })
}

impl Search {
    pub fn load() -> Self {
        Search { entries: catalog::entries(), index: catalog::index(), glossary: catalog::glossary() }
    }

    /// Adds the user's own entries. An id that the catalog has too is not replaced: gives the ids left out. Only a search needs
    /// them in the index, which is most of the work.
    pub fn add(&mut self, own: Vec<Value>, searchable: bool) -> Vec<String> {
        let used: HashSet<&str> = self.entries.iter().filter_map(|e| e["id"].as_str()).collect();
        let (new, twice): (Vec<Value>, Vec<Value>) = own.into_iter().partition(|e| !used.contains(e["id"].as_str().unwrap_or("")));
        if searchable {
            self.index.extend(&new);
        }
        self.entries.extend(new);
        let mut twice: Vec<String> = twice.iter().map(|e| py::text(&e["id"])).collect();
        twice.sort();
        twice
    }

    pub fn entries(&self) -> &[Value] {
        &self.entries
    }

    fn word(&self, word: &str) -> Option<&Word> {
        self.index.words.binary_search_by(|w| w.word.as_str().cmp(word)).ok().map(|i| &self.index.words[i])
    }

    fn idf(&self, docs: usize) -> f64 {
        let (n, docs) = (self.entries.len() as f64, docs as f64);
        (1.0 + (n - docs + 0.5) / (docs + 0.5)).ln()
    }

    /// Catalog words a term matches, with a factor: 1 exact, less for stems and compounds.
    fn expand(&self, term: &str, backward: bool) -> Vec<(&Word, f64)> {
        let mut out = Factors { order: Vec::new(), at: HashMap::new() };
        let known = self.word(term);
        if let Some(w) = known {
            out.raise(&w.word, 1.0);
        }
        let alpha = || self.index.words.iter().map(|w| w.word.as_str()).filter(|w| is_alpha(w));
        if !is_unit(term) {
            if let Some((_, nouns)) = DE_ADJ_NOUNS.iter().find(|(adj, _)| *adj == term) {
                for (i, noun) in nouns.iter().enumerate() {
                    if let Some(w) = self.word(noun) {
                        out.raise(&w.word, if i == 0 { STEM_FACTOR } else { COMPOUND_FACTOR });
                    }
                    if i == 0 {
                        alpha().filter(|t| t != noun && (t.starts_with(noun) || t.ends_with(noun))).for_each(|t| out.raise(t, COMPOUND_FACTOR));
                    }
                }
            }
            if is_alpha(term) && term.len() >= 5 {
                let suffix = DE_STEM_SUFFIXES.iter().find(|s| term.len() >= s.len() + 5 && term.ends_with(*s));
                let stem = match suffix {
                    Some(s) => &term[..term.len() - s.len()],
                    None if term.len() >= 6 => &term[..(term.len() - 2).max(5)],
                    None => term,
                };
                // gebogen ~ bogen
                let alt = stem.strip_prefix("ge").filter(|_| stem.len() >= 6);
                let alt = alt.map(|a| if a.len() >= 6 { a.strip_suffix('t').unwrap_or(a) } else { a }).filter(|a| a.len() >= 5);
                for t in alpha().filter(|t| *t != term) {
                    if (t.starts_with(stem) && t.len() <= term.len() + 3) || alt.is_some_and(|a| t.starts_with(a) && t.len() <= a.len() + 3) {
                        out.raise(t, STEM_FACTOR);
                    } else if t.len() > term.len() {
                        if t.starts_with(term) || t.ends_with(term) || (term.len() >= 6 && t.contains(term)) {
                            out.raise(t, COMPOUND_FACTOR);
                        }
                    } else if backward
                        && t.len() >= 5
                        && term.len() > t.len()
                        && ((t.len() >= 8 && term.starts_with(t))
                            || (known.is_none() && term.ends_with(t))
                            || (!term.starts_with(t) && t.len() >= 6 && term.contains(t)))
                    {
                        out.raise(t, COMPOUND_FACTOR);
                    }
                }
            }
        }
        out.order.sort_by(|a, b| b.1.total_cmp(&a.1));
        out.order.into_iter().map(|(w, f)| (self.word(w).unwrap(), f)).collect()
    }

    /// The glossary's targets of a key and whether the key is English. A German key is off once the catalog itself uses its words.
    fn translate(&self, key: &str) -> Option<(&[String], bool)> {
        let english = self.glossary.en.get(key);
        let german = self.glossary.de.get(key).filter(|_| {
            let all: Vec<&str> = key.split(' ').collect();
            let long: Vec<&str> = all.iter().copied().filter(|w| !is_short(w)).collect();
            !(if long.is_empty() { all } else { long }).iter().all(|w| self.word(w).is_some_and(|w| w.content))
        });
        german.or(english).map(|t| (t.as_slice(), english.is_some()))
    }

    fn concepts(&self, question: &str) -> Vec<Concept> {
        let add_targets = |members: &mut Concept, targets: &[String], english: bool| {
            let weight = if english { GLOSSAR_EN_FACTOR } else { GLOSSAR_FACTOR };
            members.extend(targets.iter().map(|t| (t.clone(), weight)));
        };
        let raw_weight = |english| if english { GLOSSAR_EN_RAW_FACTOR } else { 1.0 };
        let mut concepts: Vec<Concept> = Vec::new();

        // glossary keys made only of stop words ("back out")
        let words = text::all_tokens(question);
        for n in [3, 2] {
            for w in words.windows(n).filter(|w| w.iter().all(|t| is_stop(t))) {
                if let Some((targets, english)) = self.translate(&w.join(" ")) {
                    let mut members: Concept = w.iter().map(|t| (t.clone(), raw_weight(english))).collect();
                    add_targets(&mut members, targets, english);
                    concepts.push(members);
                }
            }
        }

        // a hyphenated word comes joined and then in parts: keep the joined one only when the catalog knows it
        let raw: Vec<String> = words.into_iter().filter(|t| !is_stop(t)).collect();
        let joined = |i: usize| (2..5).any(|k| raw[i + 1..(i + 1 + k).min(raw.len())].concat() == raw[i]);
        let toks: Vec<&String> = (0..raw.len()).filter(|&i| self.word(&raw[i]).is_some() || !joined(i)).map(|i| &raw[i]).collect();
        let mut i = 0;
        while i < toks.len() {
            let phrase = |n: usize| toks[i..i + n].iter().map(|t| t.as_str()).collect::<Vec<_>>();
            // the longest glossary phrase starting here, up to four words
            let found = (1..=4.min(toks.len() - i)).rev().find_map(|n| Some((n, self.translate(&phrase(n).join(" "))?)));
            let n = found.map_or(1, |f| f.0);
            let long: Vec<&str> = phrase(n).into_iter().filter(|t| !is_short(t)).collect();
            let english = found.is_some_and(|f| f.1.1);
            let mut members: Concept = if english && long.len() >= 2 {
                vec![(long.join(" "), raw_weight(true))]
            } else {
                long.iter().map(|t| (t.to_string(), raw_weight(english))).collect()
            };
            if let Some((_, (targets, _))) = found {
                add_targets(&mut members, targets, english);
            }
            if !members.is_empty() {
                concepts.push(members);
            }
            i += n;
        }

        // the same concept twice counts once
        let mut seen: HashSet<BTreeSet<String>> = HashSet::new();
        concepts.retain(|c| seen.insert(c.iter().map(|m| m.0.clone()).collect()));
        concepts
    }

    /// A bare size, not a material number (6061) and not a code the glossary knows (304).
    fn is_size(&self, concept: &Concept) -> bool {
        let word = &concept[0].0;
        concept.len() == 1
            && is_plain_number(word)
            && !self.glossary.de.contains_key(word)
            && !self.glossary.en.contains_key(word)
            && !(is_digits(word) && word.len() >= 4)
    }

    fn postings(&self, concept: &Concept, sizes: &HashSet<String>) -> Postings {
        let mut p = Postings { docs: BTreeMap::new(), idf: 0.0, direct: BTreeSet::new(), whole: BTreeSet::new() };
        let first = &concept[0].0;
        let is_direct =
            |factor: f64, word: &str| factor >= DIRECT_MATCH_MIN && (word.bytes().any(|b| b.is_ascii_alphabetic()) || (word.contains('.') && word.len() >= 4));
        let best = |docs: &mut BTreeMap<usize, (f64, String)>, d: usize, tf: f64, word: &str| {
            if docs.get(&d).is_none_or(|old| tf > old.0) {
                docs.insert(d, (tf, word.to_string()));
            }
        };
        for (term, weight) in concept {
            let parts: Vec<&str> = term.split(' ').collect();
            if let [part] = parts[..] {
                for (w, f) in self.expand(part, *weight == 1.0 || *weight == GLOSSAR_EN_RAW_FACTOR) {
                    let word = w.word.as_str();
                    // the 6 and 4 of "ti-6al-4v" stand in every other entry: digits only prove a concept that is a number
                    let whole = (f > COMPOUND_FACTOR || word.len() > part.len()) && (!is_digits(word) || is_digits(first));
                    for &(d, tf) in &w.docs {
                        let d = d as usize;
                        if whole || SAME.contains(&(part, word)) {
                            p.whole.insert(d);
                        }
                        if is_direct(weight * f, word) {
                            p.direct.insert(d);
                        }
                        best(&mut p.docs, d, tf * (weight * f), word);
                    }
                }
                continue;
            }
            let matches: Vec<HashMap<usize, Match>> = parts.iter().map(|part| self.part_matches(part, *weight, is_direct)).collect();
            let rarest = matches.iter().min_by_key(|m| m.len()).unwrap();
            for (&d, rare) in rarest {
                let Some(all) = matches.iter().map(|m| m.get(&d)).collect::<Option<Vec<&Match>>>() else { continue };
                if all.iter().all(|m| m.whole) {
                    p.whole.insert(d);
                }
                if all.iter().any(|m| m.direct) {
                    p.direct.insert(d);
                }
                best(&mut p.docs, d, all.iter().map(|m| m.tf).fold(f64::INFINITY, f64::min), &rare.word);
            }
        }
        let size = self.is_size(concept);
        if size && sizes.contains(first) {
            let x: f64 = first.parse().unwrap();
            for (d, ranges) in self.index.ranges.iter().enumerate() {
                if ranges.iter().any(|(lo, hi)| *lo <= x && x <= *hi) {
                    p.whole.insert(d);
                    p.docs.entry(d).or_insert_with(|| (RANGE_MATCH, first.clone()));
                }
            }
        }
        p.idf = self.idf(p.docs.len()) * if size { PLAIN_NUMERIC_WEIGHT } else { 1.0 };
        p
    }

    /// The best match per entry of one word out of a term of several.
    fn part_matches(&self, part: &str, weight: f64, is_direct: impl Fn(f64, &str) -> bool) -> HashMap<usize, Match> {
        let mut out: HashMap<usize, Match> = HashMap::new();
        for (w, f) in self.expand(part, false) {
            let whole = f > COMPOUND_FACTOR || w.word.len() > part.len();
            let direct = is_direct(weight * f, &w.word);
            for &(d, tf) in &w.docs {
                let new = Match { tf: tf * (weight * f), word: w.word.clone(), whole, direct };
                match out.get_mut(&(d as usize)) {
                    Some(old) if new.tf <= old.tf => {
                        old.whole |= whole;
                        old.direct |= direct;
                    }
                    _ => {
                        out.insert(d as usize, new);
                    }
                }
            }
        }
        out
    }

    /// Ranks the entries for a question, best first. Empty when even the best match is too weak.
    pub fn search(&self, question: &str, limit: usize, area: Option<&str>, material: Option<&str>, process: Option<&str>) -> Vec<Hit> {
        let concepts = self.concepts(question);
        let sizes = size_numbers(question);
        let normal = normalize(question);
        let asks_norm = NORM.is_match(&normal);
        // the words of the question behind each concept, as the question wrote them
        let labels: Vec<String> = concepts
            .iter()
            .map(|c| join_unique(c.iter().filter(|m| m.1 == c[0].1).map(|m| m.0.as_str())))
            .map(|label| PH_NAME.replace_all(&label, "${1}-${2}ph").into_owned())
            .collect();
        // "1000 mm", "1500 U/min" are quantities, not material numbers
        let quantities: HashSet<String> = QUANTITY
            .captures_iter(&normal)
            .filter(|m| is_unit(&m[2]) || ["u", "°", "1/min"].contains(&&m[2]))
            .map(|m| m[1].to_string())
            .collect();

        let mut scores: BTreeMap<usize, Score> = BTreeMap::new();
        let mut holders = Vec::new();
        let (mut total_idf, mut subjects) = (0.0, 0);
        for (c, label) in concepts.iter().zip(&labels) {
            let subject = !self.is_size(c) && !label.split_whitespace().all(is_unit);
            subjects += subject as usize;
            let p = self.postings(c, &sizes);
            holders.push(p.whole);
            if p.docs.is_empty() {
                continue; // a word the catalog never uses says nothing either way
            }
            total_idf += p.idf;
            for (d, (tf, word)) in p.docs {
                let norm = K1 * (1.0 - B + B * self.index.lengths[d] / self.index.avg_len);
                let score = p.idf * tf * (K1 + 1.0) / (tf + norm);
                let s = scores.entry(d).or_default();
                s.sum += score;
                s.covered += p.idf;
                s.direct |= p.direct.contains(&d);
                if subject {
                    s.subject_sum += score;
                    s.subject_matched.push(word.clone());
                }
                s.matched.push(word);
            }
        }

        let (material, process) = (material.map(filter_words), process.map(filter_words));
        // an entry without a scope of this kind applies to every material and process
        let passes = |e: &Value, key: &str, want: &Option<Vec<String>>| {
            let have = scope_values(e, key);
            want.as_ref().is_none_or(|w| have.is_empty() || in_scope(have, w))
        };
        let mut hits: Vec<Hit> = Vec::new();
        for (d, s) in scores {
            let e = &self.entries[d];
            if area.is_some_and(|a| e["_area"] != a) || !passes(e, "werkstoff", &material) || !passes(e, "verfahren", &process) {
                continue;
            }
            let factor = if e["pruefstatus"] == "nicht_belegt" { UNPROVEN_FACTOR } else { 1.0 };
            let coverage = (s.covered / total_idf).powf(COVERAGE_POWER);
            let missing = labels
                .iter()
                .zip(&holders)
                .filter(|(label, whole)| !whole.contains(&d) && FILLER.binary_search(&label.as_str()).is_err())
                .map(|(label, _)| label.clone())
                .collect();
            hits.push(Hit {
                doc: d,
                score: round3(s.sum * factor * coverage),
                missing,
                weak: false,
                subject_score: round3(s.subject_sum * factor * coverage),
                matched: s.matched,
                subject_matched: s.subject_matched,
                direct: s.direct,
            });
        }
        let id = |h: &Hit| self.entries[h.doc]["id"].as_str().unwrap();
        hits.sort_by(|a, b| b.score.total_cmp(&a.score).then_with(|| id(a).cmp(id(b))));
        if hits.first().is_none_or(|h| !passes_floor(h, subjects, asks_norm)) {
            return Vec::new();
        }
        hits.retain(|h| passes_floor(h, subjects, asks_norm));
        hits.truncate(limit);
        for h in &mut hits {
            let few = h.matched.len() < concepts.len() && (h.matched.len() as f64) < WEAK_SHARE * concepts.len() as f64;
            // another alloy's value is the dangerous neighbour
            h.weak = (few && h.score < WEAK_SCORE) || h.missing.iter().any(|m| !quantities.contains(m) && DESIGNATION.is_match(m));
        }
        hits
    }

    /// The answer of the `search` entry, as the MCP tool `knowledge_search` gives it.
    pub fn answer(&self, question: &str, limit: usize, area: Option<&str>, material: Option<&str>, process: Option<&str>) -> Value {
        let areas: BTreeSet<&str> = self.entries.iter().filter_map(|e| e["_area"].as_str()).collect();
        let area = match area.map(|a| (a, areas.iter().copied().find(|x| normalize(x) == normalize(a)))) {
            Some((a, None)) => return json!({"error": format!("no area {}", py::str_repr(a)), "areas": areas}),
            Some((_, found)) => found,
            None => None,
        };
        let hits = self.search(question, limit, area, material, process);
        let weak = hits.first().is_some_and(|h| h.weak);
        let shown: Vec<Value> = hits.iter().enumerate().map(|(n, h)| answer::hit(&self.entries[h.doc], h, question, n)).collect();
        let mut note = String::new();
        let unknown: Vec<String> = [("material", "werkstoff", material), ("process", "verfahren", process)]
            .into_iter()
            .filter_map(|(name, key, want)| Some((name, key, want?)))
            .filter(|(_, key, want)| {
                let words = filter_words(want);
                !self.entries.iter().any(|e| in_scope(scope_values(e, key), &words))
            })
            .map(|(name, _, want)| format!("{name} {}", py::str_repr(want)))
            .collect();
        if !unknown.is_empty() {
            note = format!(
                "no entry is scoped to {}: only entries without such a scope were searched; ask again without the filter or with \
                 another name (Aluminium, Stahl, CNC-Fräsen, 3D-Druck). ",
                unknown.join(" or ")
            );
        }
        let mut out = Map::new();
        out.insert("hits".into(), json!(shown));
        if weak {
            out.insert("weak".into(), json!(true));
            note += answer::NOTE_WEAK;
        }
        note += if hits.is_empty() { answer::NOTE_NOTHING } else { answer::NOTE_HITS };
        out.insert("note".into(), json!(note));
        Value::Object(out)
    }
}

/// Whether a partial match is more than chance (`_passes_floor`).
fn passes_floor(h: &Hit, subjects: usize, asks_norm: bool) -> bool {
    let found = h.subject_matched.len();
    if found >= subjects {
        return true;
    }
    let has_norm = asks_norm && h.matched.iter().any(|w| NORM_START.is_match(w));
    let distinct = h.subject_matched.iter().collect::<HashSet<_>>().len();
    h.subject_score >= MIN_SCORE
        && (has_norm || subjects < MIN_CONCEPTS_MULTI || found >= MIN_MATCHES_MULTI)
        && (has_norm || subjects < MIN_CONCEPTS_MANY || distinct > MIN_MATCHES_MULTI || h.subject_score >= MIN_SCORE_MANY)
        && (subjects < 2 || h.direct)
}

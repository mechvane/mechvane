//! Exact lookup in catalog tables and material properties: `mechvane/katalog_lookup.py` in Rust.
//!
//! Same rules, same answers (`gate.py` compares both): a missing size gives no value and names its
//! neighbours, never an interpolated or rounded one; a related alloy never stands in for another.
//! The functions carry the names of their Python counterparts. Change both together.

use crate::py;
use regex_lite::{Regex, RegexBuilder};
use serde_json::{Map, Value, json};
use std::collections::HashSet;
use std::sync::LazyLock;

type Obj = Map<String, Value>;

/// Key values an answer lists.
const MAX_LISTED: usize = 100;
const NORM_EQUIVALENTS: &[(&str, &str)] = &[
    ("din1481", "ISO 8752"),
    ("iso8752", "ISO 8752"),
    ("dineniso8752", "ISO 8752"),
    ("din7346", "ISO 13337"),
    ("iso13337", "ISO 13337"),
    ("din7343", "ISO 8750"),
    ("iso8750", "ISO 8750"),
    ("din471", "DIN 471"),
    ("din6799", "DIN 6799"),
];

const KEY_ALIASES: &[(&str, &[&str])] = &[
    ("groesse", &["size", "gewinde", "gewindegroesse", "thread", "threadsize", "nenngroesse", "nennmass"]),
    ("festigkeitsklasse", &["klasse", "class", "propertyclass", "grade", "strengthclass", "fk"]),
    ("norm", &["standard"]),
    ("nenngroesse", &["nennmass", "size", "groesse"]),
];

const GENERIC_MATERIALS: &[&str] = &[
    "aluminium", "aluminum", "alu", "aluguss", "flugzeugaluminium", "knetlegierung", "gusslegierung", "edelstahl",
    "edelstahlrostfrei", "rostfrei", "stainless", "stainlesssteel", "nirosta", "austenit", "austenitisch", "stahl",
    "steel", "baustahl", "verguetungsstahl", "automatenstahl", "einsatzstahl", "federstahl", "werkzeugstahl",
    "carbonsteel", "mildsteel", "structuralsteel", "alloy", "legierung", "kupfer", "copper", "messing", "brass",
    "bronze", "gussbronze", "zinnbronze", "titan", "titanium", "gusseisen", "grauguss", "castiron", "guss",
    "kunststoff", "kunststoffe", "plastic", "plastics", "polymer", "thermoplast", "polyamid", "polyamide", "nylon",
    "aisi", "din", "en", "enaw", "enac", "engjl", "sae", "astm", "uns", "iso", "metall", "metal", "aw", "ac", "cw",
    "cc", "gjl",
];

const EN_GENERIC_TO_DE: &[(&str, &str)] = &[
    ("aluminum", "aluminium"),
    ("stainless", "edelstahl"),
    ("stainlesssteel", "edelstahl"),
    ("steel", "stahl"),
    ("mildsteel", "baustahl"),
    ("structuralsteel", "baustahl"),
    ("copper", "kupfer"),
    ("brass", "messing"),
    ("titanium", "titan"),
    ("castiron", "gusseisen"),
];

struct PropertySpec {
    id: &'static str,
    aliases: &'static [&'static str],
    patterns: &'static [&'static str],
    excludes: &'static [&'static str],
    strength: bool,
}

const PROPERTY_SPECS: &[PropertySpec] = &[
    PropertySpec {
        id: "yield_strength",
        aliases: &[
            "yield strength", "yield", "yield stress", "proof stress", "0.2% proof stress", "0,2% dehngrenze",
            "0.2 dehngrenze", "rp0.2", "rp0,2", "rp02", "r_p0,2", "r_p02", "reh", "r_eh", "streckgrenze", "dehngrenze",
            "streckspannung", "mindeststreckgrenze", "mindestdehngrenze", "kernstreckgrenze",
        ],
        patterns: &[r"dehngrenze\b", r"streckgrenze\b", r"streckspannung\b", r"r_?p0[.,]2", r"\breh\b"],
        excludes: &[r"rp0[.,]1", r"0[.,]1%"],
        strength: true,
    },
    PropertySpec {
        id: "tensile_strength",
        aliases: &[
            "tensile strength", "ultimate tensile strength", "uts", "tensile", "rm", "r_m", "zugfestigkeit",
            "mindestzugfestigkeit", "kernzugfestigkeit",
        ],
        patterns: &[r"zugfestigkeit\b"],
        excludes: &[r"scherfestigkeit\b"],
        strength: true,
    },
    PropertySpec {
        id: "elastic_modulus",
        aliases: &[
            "youngs modulus", "young's modulus", "young modulus", "elastic modulus", "modulus of elasticity",
            "e-modulus", "e modulus", "e-modul", "e modul", "emodul", "elastizitaetsmodul", "elastizitätsmodul",
        ],
        patterns: &[r"elastizitaetsmodul"],
        excludes: &[],
        strength: false,
    },
    PropertySpec {
        id: "shear_modulus",
        aliases: &["shear modulus", "schubmodul", "g-modul", "g modul", "g-modulus", "g modulus", "gleitmodul"],
        patterns: &[r"schubmodul", r"gleitmodul"],
        excludes: &[],
        strength: false,
    },
    PropertySpec {
        id: "poisson_ratio",
        aliases: &[
            "poisson's ratio", "poissons ratio", "poisson ratio", "poisson", "querkontraktionszahl", "querkontraktion",
            "poissonzahl", "nu",
        ],
        patterns: &[r"querkontraktionszahl"],
        excludes: &[],
        strength: false,
    },
    PropertySpec { id: "density", aliases: &["density", "dichte", "rho"], patterns: &[r"\bdichte\b"], excludes: &[], strength: false },
    PropertySpec {
        id: "elongation",
        aliases: &["elongation", "elongation at break", "fracture elongation", "bruchdehnung", "dehnung", "a5", "a50"],
        patterns: &[r"bruchdehnung"],
        excludes: &[],
        strength: false,
    },
    PropertySpec {
        id: "hardness",
        aliases: &[
            "hardness", "haerte", "härte", "brinell", "brinellhaerte", "brinellhärte", "vickers", "vickershaerte",
            "vickershärte", "shore", "hbw", "hb", "hv", "hrc", "rockwell", "rockwellhaerte", "randhaerte",
            "oberflaechenhaerte", "surface hardness",
        ],
        patterns: &[r"haerte\b"],
        excludes: &[r"haertetemperatur", r"haertungstiefe"],
        strength: false,
    },
    PropertySpec {
        id: "shear_strength",
        aliases: &["shear strength", "scherfestigkeit", "tau_b", "taub"],
        patterns: &[r"scherfestigkeit"],
        excludes: &[],
        strength: true,
    },
    PropertySpec {
        id: "thermal_conductivity",
        aliases: &["thermal conductivity", "waermeleitfaehigkeit", "wärmeleitfähigkeit", "lambda"],
        patterns: &[r"waermeleitfaehigkeit"],
        excludes: &[],
        strength: false,
    },
    PropertySpec {
        id: "thermal_expansion",
        aliases: &[
            "thermal expansion", "cte", "coefficient of thermal expansion", "waermeausdehnung", "wärmeausdehnung",
            "waermeausdehnungskoeffizient", "wärmeausdehnungskoeffizient",
        ],
        patterns: &[r"waermeausdehnung"],
        excludes: &[],
        strength: false,
    },
];

const HARDNESS_SCALES: &[(&str, &[&str])] =
    &[("hrc", &["hrc", "rockwell"]), ("hv", &["hv", "vickers"]), ("hb", &["hb", "brinell"]), ("shore", &["shore"])];

fn re(p: &str) -> Regex {
    Regex::new(p).unwrap()
}

fn re_i(p: &str) -> Regex {
    RegexBuilder::new(p).case_insensitive(true).build().unwrap()
}

// Python's pattern looks ahead for the digit after the last body; spelled out here, without look-around.
static STD_REF: LazyLock<Regex> = LazyLock::new(|| {
    re_i(
        r"\b((?:(?:din|en|iso|vdi|bs|astm|sae)[\s\-]+)*(?:din|en|iso|vdi|bs|astm|sae)[\s\-]*)(\d+)(?:\s*(?:-|teil\s+|blatt\s+|part\s+)\s*(\d+))?\b",
    )
});
static TEMPERS: LazyLock<[Regex; 3]> = LazyLock::new(|| {
    [
        re_i(r"^(.*?)[\s\-]*(\+[a-z]{1,3})$"),
        re_i(r"^(.*?)[\s\-]+((?:grade\s+\d+(?:\s+eli)?|t\d{1,3}|h\d{2,3}|f\d{2}|r\d{3}|o))$"),
        re_i(r"^(.*?\d)((?:t\d{1,3}|h\d{2,3}))$"),
    ]
});
static NUMERIC: LazyLock<Regex> = LazyLock::new(|| re(r"^([+-]?\d+(?:[.,]\d+)?)\s*([a-zA-Z°%µμ/]*)$"));
static THREAD: LazyLock<Regex> = LazyLock::new(|| re(r"^[mM]\s*(\d+(?:[.,]\d+)?)$"));
static NUMBER: LazyLock<Regex> = LazyLock::new(|| re(r"^\d+(?:[.,]\d+)?$"));
static WORD: LazyLock<Regex> = LazyLock::new(|| re(r"[a-z]*\d+(?:[.,]\d+)?|[a-z]+"));
static BODY: LazyLock<Regex> = LazyLock::new(|| re(r"[a-z]+"));
static EN_ALLOY: LazyLock<Regex> = LazyLock::new(|| re(r"^en\s*(aw|ac)[\s\-]*(\d{4,5})$"));
static AISI: LazyLock<Regex> = LazyLock::new(|| re(r"^aisi\s*(\d{3}[a-z]{0,2})$"));
static GJL: LazyLock<Regex> = LazyLock::new(|| re(r"^en[\s\-]*(gj[ls][\s\-]*\d+)$"));

// ---------------------------------------------------------------- access

fn s<'a>(v: &'a Value, key: &str) -> &'a str {
    v.get(key).and_then(Value::as_str).unwrap_or("")
}

fn arr<'a>(v: &'a Value, key: &str) -> &'a [Value] {
    v.get(key).and_then(Value::as_array).map_or(&[], Vec::as_slice)
}

fn truthy(v: Option<&Value>) -> bool {
    match v {
        None | Some(Value::Null) | Some(Value::Bool(false)) => false,
        Some(Value::String(t)) => !t.is_empty(),
        Some(Value::Array(a)) => !a.is_empty(),
        Some(Value::Object(o)) => !o.is_empty(),
        Some(Value::Number(n)) => n.as_f64() != Some(0.0),
        Some(Value::Bool(true)) => true,
    }
}

/// A key of `geltungsbereich` (`werkstoff`, `festigkeitsklasse`, `groesse`).
fn scope_list<'a>(entry: &'a Value, key: &str) -> &'a [Value] {
    entry.get("geltungsbereich").map_or(&[], |gb| arr(gb, key))
}

fn strs(vals: &[Value]) -> Vec<&str> {
    vals.iter().filter_map(Value::as_str).collect()
}

fn pick(v: &Value, keys: &[&str]) -> Value {
    Value::Object(keys.iter().filter_map(|k| v.get(*k).map(|x| (k.to_string(), x.clone()))).collect())
}

fn obj(v: Value) -> Obj {
    match v {
        Value::Object(o) => o,
        _ => unreachable!("built with json!({{..}})"),
    }
}

// ---------------------------------------------------------------- text and numbers

fn norm_text(text: &str) -> String {
    let t = text.trim().to_lowercase().replace('ß', "ss").replace('ä', "ae").replace('ö', "oe").replace('ü', "ue");
    let mut out = String::with_capacity(t.len());
    let mut space = false;
    for c in t.chars() {
        if c.is_whitespace() {
            if !space {
                out.push(' ');
            }
            space = true;
        } else {
            out.push(c);
            space = false;
        }
    }
    out
}

fn compact(text: &str) -> String {
    norm_text(text).chars().filter(|c| c.is_ascii_lowercase() || c.is_ascii_digit()).collect()
}

fn compact_keep_dot(text: &str) -> String {
    norm_text(text).chars().filter(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == '.').collect()
}

/// `needle` stands in `hay` with no letter or digit next to it.
fn stands_alone(needle: &str, hay: &str) -> bool {
    let word = |c: char| c.is_ascii_lowercase() || c.is_ascii_digit();
    hay.char_indices().map(|(i, _)| i).chain([hay.len()]).any(|i| {
        hay[i..].starts_with(needle)
            && !hay[..i].chars().next_back().is_some_and(word)
            && !hay[i + needle.len()..].chars().next().is_some_and(word)
    })
}

fn decimal(text: &str) -> f64 {
    text.replace(',', ".").parse().unwrap_or(f64::NAN)
}

fn bound(rng: &Value, key: &str) -> Option<f64> {
    rng.get(key).and_then(Value::as_f64)
}

fn fmt_range(rng: &Value, unit: &str) -> String {
    let mut parts = Vec::new();
    if let Some(x) = bound(rng, "ueber") {
        parts.push(format!("über {}", py::g(x)));
    } else if let Some(x) = bound(rng, "ab") {
        parts.push(format!("ab {}", py::g(x)));
    }
    if let Some(x) = bound(rng, "bis") {
        parts.push(format!("bis {}", py::g(x)));
    } else if let Some(x) = bound(rng, "unter") {
        parts.push(format!("unter {}", py::g(x)));
    }
    let text = parts.join(" ");
    if unit.is_empty() { text } else { format!("{text} {unit}").trim().to_string() }
}

/// Lower bound, whether it belongs to the range, upper bound, whether it belongs to the range.
fn range_bounds(rng: &Value) -> (f64, bool, f64, bool) {
    let lo = bound(rng, "ab").or(bound(rng, "ueber")).unwrap_or(f64::NEG_INFINITY);
    let hi = bound(rng, "bis").or(bound(rng, "unter")).unwrap_or(f64::INFINITY);
    (lo, rng.get("ab").is_some(), hi, rng.get("bis").is_some())
}

fn in_range(x: f64, rng: &Value) -> bool {
    let (lo, lo_inc, hi, hi_inc) = range_bounds(rng);
    (if lo_inc { x >= lo } else { x > lo }) && (if hi_inc { x <= hi } else { x < hi })
}

/// A key value as a number; a unit is allowed when it is the table's own, and never converted.
fn parse_numeric_input(raw: &Value, expected_unit: &str) -> Result<f64, String> {
    if let Some(x) = raw.as_f64() {
        return if x.is_finite() { Ok(x) } else { Err(format!("invalid number {}", py::repr(raw))) };
    }
    let Some(text) = raw.as_str() else {
        return Err(format!("expected a number, got {}", py::type_name(raw)));
    };
    // "24 mm" copied from a page often holds a no-break space, which regex-lite's \s does not know
    let text: String = text.trim().chars().map(|c| if c.is_whitespace() { ' ' } else { c }).collect();
    let Some(m) = NUMERIC.captures(&text) else {
        return Err(format!("cannot parse numeric key value {}", py::repr(raw)));
    };
    let unit = m[2].trim().to_lowercase();
    let exp = expected_unit.trim().to_lowercase();
    if !unit.is_empty() && !exp.is_empty() && unit != exp {
        return Err(format!("unit mismatch: got {}, table expects {}", py::str_repr(&unit), py::str_repr(expected_unit)));
    }
    if !unit.is_empty() && exp.is_empty() {
        return Err(format!("unexpected unit {} for unitless key", py::str_repr(&unit)));
    }
    Some(decimal(&m[1])).filter(|x| x.is_finite()).ok_or_else(|| "invalid number: too large".into())
}

fn norm_exact_str(val: &Value, col: &str) -> String {
    if let Some(x) = val.as_f64() {
        return py::g(x);
    }
    let text = py::text(val).split_whitespace().collect::<Vec<_>>().join(" ");
    if col == "norm" {
        let c = compact(&text);
        if let Some((_, eq)) = NORM_EQUIVALENTS.iter().find(|(k, _)| *k == c) {
            return eq.to_string();
        }
    }
    if let Some(m) = THREAD.captures(&text) {
        return format!("M{}", m[1].replace(',', "."));
    }
    if text.contains(',') && NUMBER.is_match(&text) {
        return text.replace(',', ".");
    }
    text
}

type SortKey = (u8, f64, String);

fn sort_key_for_exact(val: &Value) -> SortKey {
    if let Some(x) = val.as_f64() {
        return (0, x, String::new());
    }
    let text = py::text(val).trim().to_string();
    if let Some(m) = THREAD.captures(&text) {
        return (1, decimal(&m[1]), text.to_uppercase());
    }
    if NUMBER.is_match(&text) {
        return (0, decimal(&text), text);
    }
    (2, 0.0, text.to_lowercase())
}

fn by_sort_key(a: &Value, b: &Value) -> std::cmp::Ordering {
    let (a, b) = (sort_key_for_exact(a), sort_key_for_exact(b));
    a.0.cmp(&b.0).then(a.1.total_cmp(&b.1)).then(a.2.cmp(&b.2))
}

/// The first largest element, as Python's `max` (Rust's `max_by` takes the last).
fn first_max<T: Copy>(items: &[T], key: impl Fn(T) -> f64) -> Option<T> {
    items.iter().copied().reduce(|best, x| if key(x) > key(best) { x } else { best })
}

fn first_min<T: Copy>(items: &[T], key: impl Fn(T) -> f64) -> Option<T> {
    first_max(items, |x| -key(x))
}

// ---------------------------------------------------------------- tables

fn table_summary(entry: &Value, brief: bool) -> Value {
    let tab = &entry["tabelle"];
    let mut out = head(entry);
    if brief {
        out.insert("schluessel".into(), arr(tab, "schluessel").iter().map(|k| json!(s(k, "spalte"))).collect());
    } else {
        out.insert("schluessel".into(), arr(tab, "schluessel").iter().map(|k| pick(k, &["spalte", "name", "einheit", "art"])).collect());
        out.insert("spalten".into(), arr(tab, "spalten").iter().map(|c| json!(s(c, "spalte"))).collect());
    }
    Value::Object(out)
}

/// A table of the user may have thousands of rows: an answer lists the first `MAX_LISTED` of them and says how many there are.
fn first(mut values: Vec<Value>) -> Vec<Value> {
    let n = values.len();
    if n > MAX_LISTED {
        values.truncate(MAX_LISTED);
        values.push(json!(format!("… ({n})")));
    }
    values
}

fn head(entry: &Value) -> Obj {
    let tab = &entry["tabelle"];
    let mut out = obj(json!({"entry_id": entry["id"], "norm": tab["norm"]}));
    if truthy(tab.get("kurzname")) {
        out.insert("kurzname".into(), tab["kurzname"].clone());
    }
    if crate::answer::private(entry) {
        out.insert("privat".into(), json!(true));
    }
    out
}

fn resolve_columns<'a>(tab: &'a Value, requested: &[String]) -> (Vec<&'a Value>, Vec<String>) {
    let cols = arr(tab, "spalten");
    let mut matched: Vec<&Value> = Vec::new();
    let mut unknown = Vec::new();
    for raw in requested {
        let q = raw.trim();
        if q.is_empty() {
            continue;
        }
        let (q_low, q_comp) = (q.to_lowercase(), compact(q));
        let hit = cols
            .iter()
            .find(|c| s(c, "spalte") == q)
            .or_else(|| cols.iter().find(|c| s(c, "spalte").to_lowercase() == q_low))
            .or_else(|| cols.iter().find(|c| compact(s(c, "spalte")) == q_comp || compact(s(c, "name")) == q_comp))
            .or_else(|| {
                let cands: Vec<&Value> = cols.iter().filter(|c| compact(s(c, "name")).contains(&q_comp)).collect();
                (q_comp.len() >= 3 && cands.len() == 1).then(|| cands[0])
            });
        match hit {
            None => unknown.push(q.to_string()),
            Some(h) if !matched.iter().any(|m| s(m, "spalte") == s(h, "spalte")) => matched.push(h),
            Some(_) => {}
        }
    }
    (matched, unknown)
}

fn table_has_all_columns(entry: &Value, requested: &[String]) -> bool {
    if requested.is_empty() {
        return true;
    }
    let (matched, unknown) = resolve_columns(&entry["tabelle"], requested);
    !matched.is_empty() && unknown.is_empty()
}

/// A standard named in a text: its bodies (`din`, `en`, `iso`), its number and its part.
#[derive(Clone)]
struct StdRef {
    bodies: Vec<String>,
    number: String,
    part: Option<String>,
}

fn extract_std_refs(text: &str) -> (Vec<StdRef>, String) {
    let norm = norm_text(text);
    let refs = STD_REF
        .captures_iter(&norm)
        .map(|m| StdRef {
            bodies: BODY.find_iter(&m[1]).map(|b| b.as_str().to_string()).collect(),
            number: m[2].to_string(),
            part: m.get(3).map(|p| p.as_str().to_string()),
        })
        .collect();
    (refs, STD_REF.replace_all(&norm, " ").into_owned())
}

fn std_ref_matches(q: &StdRef, t: &StdRef) -> bool {
    let subset = |a: &StdRef, b: &StdRef| a.bodies.iter().all(|x| b.bodies.contains(x));
    q.number == t.number && (subset(q, t) || subset(t, q)) && (q.part.is_none() || q.part == t.part)
}

fn word_tokens(text: &str) -> Vec<String> {
    WORD.find_iter(&norm_text(text)).map(|m| m.as_str().replace(',', ".")).collect()
}

/// Every query word is in the table's words: equal, the start of one, or one with a German ending.
fn tokens_present(query: &[String], hay: &[String]) -> bool {
    let alpha = |t: &str| t.chars().all(|c| c.is_ascii_alphabetic());
    query.iter().all(|qt| {
        hay.contains(qt)
            || (alpha(qt)
                && qt.len() >= 4
                && hay.iter().filter(|ht| alpha(ht) && ht.len() >= 4).any(|ht| {
                    ht.starts_with(qt.as_str())
                        || qt.strip_prefix(ht.as_str()).is_some_and(|end| ["e", "n", "en", "s", "es"].contains(&end))
                }))
    })
}

fn has_norm_key(tab: &Value) -> bool {
    arr(tab, "schluessel").iter().any(|k| s(k, "spalte") == "norm")
}

/// The different values of the key column `norm`, sorted.
fn row_norms(tab: &Value) -> Vec<String> {
    let mut out: Vec<String> = arr(tab, "zeilen").iter().filter_map(|r| r.get("norm")).map(py::text).filter(|n| !n.is_empty()).collect();
    out.sort();
    out.dedup();
    out
}

fn entry_std_refs(entry: &Value) -> Vec<StdRef> {
    let tab = &entry["tabelle"];
    let mut sources = vec![s(tab, "norm").to_string()];
    sources.extend(strs(arr(tab, "alias")).iter().map(|a| a.to_string()));
    if has_norm_key(tab) {
        sources.extend(row_norms(tab));
    }
    sources.iter().flat_map(|t| extract_std_refs(t).0).collect()
}

fn match_tables<'a>(query: &str, tables: &[&'a Value], columns: &[String]) -> Vec<&'a Value> {
    let q_raw = query.trim();
    if q_raw.is_empty() {
        return Vec::new();
    }
    let (q_low, q_comp) = (q_raw.to_lowercase(), compact(q_raw));
    let exact_id: Vec<&Value> = tables.iter().copied().filter(|e| s(e, "id").to_lowercase() == q_low).collect();
    if !exact_id.is_empty() {
        return exact_id;
    }

    let (q_refs, q_rest) = extract_std_refs(q_raw);
    let rest_tokens = word_tokens(&q_rest);
    let exact_norm: Vec<&Value> = tables.iter().copied().filter(|e| compact(s(&e["tabelle"], "norm")) == q_comp).collect();
    let matched: Vec<&Value> = tables
        .iter()
        .copied()
        .filter(|e| {
            let tab = &e["tabelle"];
            let hay = word_tokens(&format!(
                "{} {} {} {}",
                s(e, "id").replace('_', " "),
                s(tab, "norm"),
                s(tab, "kurzname"),
                strs(arr(tab, "alias")).join(" ")
            ));
            if q_refs.is_empty() {
                let q_tokens = word_tokens(q_raw);
                return !q_tokens.is_empty() && tokens_present(&q_tokens, &hay);
            }
            let t_refs = entry_std_refs(e);
            q_refs.iter().all(|q| t_refs.iter().any(|t| std_ref_matches(q, t))) && tokens_present(&rest_tokens, &hay)
        })
        .collect();

    let with_columns = |list: &[&'a Value]| -> Vec<&'a Value> {
        list.iter().copied().filter(|e| table_has_all_columns(e, columns)).collect()
    };
    if !exact_norm.is_empty() {
        if !columns.is_empty() {
            let own = with_columns(&exact_norm);
            let narrowed = if own.is_empty() { with_columns(&matched) } else { own };
            if narrowed.len() == 1 {
                return narrowed;
            }
        }
        return exact_norm;
    }
    if matched.len() > 1 && !columns.is_empty() {
        let narrowed = with_columns(&matched);
        if narrowed.len() == 1 {
            return narrowed;
        }
    }
    matched
}

/// The key column a caller's name means. Symbols are case-sensitive; shaft, bore and groove stay apart.
fn resolve_key_name(raw_key: &str, key_defs: &[Value]) -> (Option<String>, Option<String>) {
    let raw = raw_key.trim();
    let k_comp = compact(raw);
    let found = |k: &Value| (Some(s(k, "spalte").to_string()), None);
    if let Some(k) = key_defs.iter().find(|k| s(k, "spalte") == raw) {
        return found(k);
    }
    if let Some(k) = key_defs.iter().find(|k| s(k, "name").trim() == raw) {
        return found(k);
    }
    if let Some(k) = key_defs.iter().find(|k| s(k, "spalte").to_lowercase() == raw.to_lowercase()) {
        let col = s(k, "spalte");
        if col.len() >= 4 && col.chars().all(|c| c.is_ascii_lowercase() || c == '_') {
            return found(k); // a word ("norm"), not a symbol: D and d are two sizes, Norm and norm are not
        }
        return (
            None,
            Some(format!(
                "{} unterscheidet sich nur in der Groß-/Kleinschreibung von Schlüssel {} ({}) und wird nicht still gleichgesetzt",
                py::str_repr(raw),
                py::str_repr(col),
                s(k, "name")
            )),
        );
    }
    if let Some(k) = key_defs.iter().find(|k| compact(s(k, "name")) == k_comp) {
        return found(k);
    }
    for (canonical, aliases) in KEY_ALIASES {
        if (aliases.contains(&k_comp.as_str()) || k_comp == *canonical)
            && let Some(k) = key_defs.iter().find(|k| s(k, "spalte") == *canonical)
        {
            return found(k);
        }
    }
    let named = |word: &str| -> Vec<&Value> { key_defs.iter().filter(|k| norm_text(s(k, "name")).contains(word)).collect() };
    let cands = match k_comp.as_str() {
        "wellendurchmesser" | "shaftdiameter" => named("wellendurchmesser"),
        "bohrungsdurchmesser" | "borediameter" => named("bohrungsdurchmesser"),
        "nutdurchmesser" | "groovediameter" => named("nutdurchmesser"),
        "innendurchmesser" | "minordiameter" => named("innendurchmesser"),
        "durchmesser" | "diameter" | "nenndurchmesser" | "nominaldiameter" => named("durchmesser")
            .into_iter()
            .filter(|k| {
                let name = norm_text(s(k, "name"));
                ["d", "d1"].contains(&s(k, "spalte")) && !name.contains("nutdurchmesser") && !name.contains("innendurchmesser")
            })
            .collect(),
        _ => Vec::new(),
    };
    if cands.len() == 1 { found(cands[0]) } else { (None, None) }
}

fn auto_bind_norm_key(table_query: &str, tab: &Value, bound: &mut Obj) {
    if bound.contains_key("norm") || !has_norm_key(tab) {
        return;
    }
    let norms = row_norms(tab);
    let (q_refs, _) = extract_std_refs(table_query);
    let [q] = q_refs.as_slice() else { return };
    let name = compact(&format!("{}{}", q.bodies.concat(), q.number));
    if let Some((_, eq)) = NORM_EQUIVALENTS.iter().find(|(k, _)| *k == name)
        && norms.iter().any(|n| n == eq)
    {
        bound.insert("norm".into(), json!(eq));
        return;
    }
    let matches: Vec<&String> = norms.iter().filter(|n| extract_std_refs(n).0.iter().any(|t| std_ref_matches(q, t))).collect();
    if let [one] = matches.as_slice() {
        bound.insert("norm".into(), json!(one));
    }
}

fn key_matches_row(kdef: &Value, parsed: &Value, row_val: &Value) -> bool {
    if s(kdef, "art") == "bereich" {
        return parsed.as_f64().is_some_and(|x| in_range(x, row_val));
    }
    if let Some(r) = row_val.as_f64() {
        return parsed.as_f64().is_some_and(|x| (x - r).abs() <= 1e-12);
    }
    let col = s(kdef, "spalte");
    norm_exact_str(parsed, col).to_lowercase() == norm_exact_str(row_val, col).to_lowercase()
}

fn format_row(tab: &Value, row: &Value) -> Value {
    let unit = |col: &str| arr(tab, "schluessel").iter().find(|k| s(k, "spalte") == col).map_or("", |k| s(k, "einheit"));
    let mut out = Obj::new();
    for (k, v) in row.as_object().into_iter().flatten().filter(|(k, _)| *k != "hinweis") {
        let mut v = v.clone();
        if v.is_object() {
            let text = fmt_range(&v, unit(k));
            v["text"] = json!(text);
        }
        out.insert(k.clone(), v);
    }
    Value::Object(out)
}

fn neighbours_for_key(kdef: &Value, parsed: &Value, rows: &[&Value]) -> Value {
    let (col, unit) = (s(kdef, "spalte"), s(kdef, "einheit"));
    let mut out = Obj::new();
    if s(kdef, "art") == "bereich" {
        let x = parsed.as_f64().unwrap_or(f64::NAN);
        let ranges: Vec<&Value> = rows.iter().map(|r| &r[col]).collect();
        let below: Vec<&Value> = ranges
            .iter()
            .copied()
            .filter(|r| {
                let (_, _, hi, inc) = range_bounds(r);
                hi < x || (hi == x && !inc)
            })
            .collect();
        let above: Vec<&Value> = ranges
            .iter()
            .copied()
            .filter(|r| {
                let (lo, inc, _, _) = range_bounds(r);
                lo > x || (lo == x && !inc)
            })
            .collect();
        for (name, best) in
            [("kleiner", first_max(&below, |r| range_bounds(r).2)), ("groesser", first_min(&above, |r| range_bounds(r).0))]
        {
            if let Some(r) = best {
                out.insert(name.into(), json!({col: r, "text": fmt_range(r, unit)}));
            }
        }
        return Value::Object(out);
    }

    let mut distinct: Vec<&Value> = Vec::new();
    for v in rows.iter().map(|r| &r[col]) {
        let same = |w: &&Value| match (v.as_f64(), w.as_f64()) {
            (Some(a), Some(b)) => a == b,
            (None, None) => py::text(v).to_lowercase() == py::text(w).to_lowercase(),
            _ => false,
        };
        if !distinct.iter().any(same) {
            distinct.push(v);
        }
    }
    let target = sort_key_for_exact(parsed);
    let number = |v: &Value| sort_key_for_exact(v).1;
    let comparable: Vec<&Value> = distinct.iter().copied().filter(|v| target.0 < 2 && sort_key_for_exact(v).0 == target.0).collect();
    if comparable.is_empty() {
        distinct.sort_by(|a, b| by_sort_key(a, b));
        out.insert("vorhandene_werte".into(), json!(first(distinct.into_iter().cloned().collect())));
        return Value::Object(out);
    }
    let below: Vec<&Value> = comparable.iter().copied().filter(|v| number(v) < target.1).collect();
    let above: Vec<&Value> = comparable.iter().copied().filter(|v| number(v) > target.1).collect();
    for (name, best) in [("kleiner", first_max(&below, number)), ("groesser", first_min(&above, number))] {
        if let Some(v) = best {
            let mut item = obj(json!({col: v}));
            if !unit.is_empty() {
                item.insert("einheit".into(), json!(unit));
            }
            out.insert(name.into(), Value::Object(item));
        }
    }
    Value::Object(out)
}

/// An answer about one table: `status`, the table, then `rest`.
fn about_table(status: &str, entry: &Value, rest: Value) -> Value {
    let mut out = obj(json!({"status": status}));
    out.extend(head(entry));
    out.extend(obj(rest));
    Value::Object(out)
}

fn lookup_table(table: &str, keys: Option<&Value>, columns: &[String], entries: &[Value]) -> Value {
    let tables: Vec<&Value> = entries.iter().filter(|e| e["tabelle"].is_object()).collect();
    let matched = match_tables(table, &tables, columns);
    let quoted = py::str_repr(table);
    let entry = match matched.as_slice() {
        [] => {
            return json!({
                "status": "unknown_table", "gesucht": table,
                "hinweis": format!("Keine Tabelle zu {quoted} gefunden. Verfügbare Tabellen mit ihren Schlüsseln:"),
                "tabellen": tables.iter().map(|e| table_summary(e, true)).collect::<Vec<_>>(),
            });
        }
        [one] => *one,
        many => {
            return json!({
                "status": "ambiguous_table", "gesucht": table,
                "hinweis": format!("{quoted} passt auf {} Tabellen. Bitte eindeutige Norm, Kurzname oder entry_id angeben:", many.len()),
                "tabellen": many.iter().map(|e| table_summary(e, false)).collect::<Vec<_>>(),
            });
        }
    };
    let tab = &entry["tabelle"];
    let key_defs = arr(tab, "schluessel");
    let rows: Vec<&Value> = arr(tab, "zeilen").iter().collect();
    let key_def = |col: &str| key_defs.iter().find(|k| s(k, "spalte") == col).expect("a key column");

    let (mut selected, unknown_cols) = resolve_columns(tab, columns);
    if !unknown_cols.is_empty() {
        return about_table("unknown_column", entry, json!({
            "unbekannte_spalten": unknown_cols,
            "hinweis": format!("Unbekannte Spalte(n): {}. Verfügbare Wertspalten dieser Tabelle:", unknown_cols.join(", ")),
            "vorhandene_spalten": arr(tab, "spalten").iter().map(|c| pick(c, &["spalte", "name", "einheit"])).collect::<Vec<_>>(),
        }));
    }
    if columns.is_empty() {
        selected = arr(tab, "spalten").iter().collect();
    }

    let mut sources: Vec<(String, Vec<(&String, &Value)>)> = Vec::new();
    let (mut unknown_keys, mut reasons) = (Vec::new(), Vec::new());
    for (k, v) in keys.and_then(Value::as_object).into_iter().flatten() {
        if v.is_null() || v.as_str().is_some_and(|t| t.trim().is_empty()) {
            continue;
        }
        match resolve_key_name(k, key_defs) {
            (None, reason) => {
                unknown_keys.push(k.clone());
                reasons.extend(reason);
            }
            (Some(col), _) => match sources.iter_mut().find(|(c, _)| *c == col) {
                Some((_, items)) => items.push((k, v)),
                None => sources.push((col, vec![(k, v)])),
            },
        }
    }
    if !unknown_keys.is_empty() {
        let detail = if reasons.is_empty() { String::new() } else { format!(" {}.", reasons.join("; ")) };
        return about_table("unknown_key", entry, json!({
            "unbekannte_schluessel": unknown_keys,
            "hinweis": format!("Unbekannte(r) Schlüssel: {}.{detail} Erwartete Schlüsselspalten dieser Tabelle:", unknown_keys.join(", ")),
            "erwartete_schluessel": key_defs.iter().map(|k| pick(k, &["spalte", "name", "einheit", "art"])).collect::<Vec<_>>(),
        }));
    }

    let mut parsed = Obj::new();
    let mut conflicts = Obj::new();
    for (col, items) in &sources {
        let kdef = key_def(col);
        let mut samples = rows.iter().filter_map(|r| r.get(col)).peekable();
        let numeric = s(kdef, "art") == "bereich" || (samples.peek().is_some() && samples.all(Value::is_number));
        let mut vals = Vec::new();
        for (_, raw) in items {
            vals.push(if numeric {
                match parse_numeric_input(raw, s(kdef, "einheit")) {
                    Ok(x) => json!(x),
                    Err(e) => {
                        return about_table("invalid_key", entry, json!({
                            "schluessel": col,
                            "hinweis": format!("Ungültiger Schlüsselwert für {}: {e}.", py::str_repr(col)),
                        }));
                    }
                }
            } else {
                json!(norm_exact_str(raw, col))
            });
        }
        let differs = |v: &Value| match (v.as_f64(), vals[0].as_f64()) {
            (Some(a), Some(b)) => (a - b).abs() > 1e-12,
            _ => py::text(v).to_lowercase() != py::text(&vals[0]).to_lowercase(),
        };
        if vals[1..].iter().any(differs) {
            conflicts.insert(col.clone(), Value::Object(items.iter().map(|(k, v)| (k.to_string(), (*v).clone())).collect()));
        } else {
            parsed.insert(col.clone(), vals.swap_remove(0));
        }
    }
    if !conflicts.is_empty() {
        let desc: Vec<String> = conflicts.iter().map(|(c, vals)| format!("{c}: {}", py::repr(vals))).collect();
        return about_table("conflicting_keys", entry, json!({
            "konflikte": conflicts,
            "hinweis": format!("Widersprüchliche Angaben für denselben Schlüssel ({}). Bitte eindeutig angeben.", desc.join("; ")),
        }));
    }

    auto_bind_norm_key(table, tab, &mut parsed);
    let fits = |r: &Value, skip: &str| parsed.iter().all(|(c, v)| c == skip || key_matches_row(key_def(c), v, &r[c.as_str()]));

    let missing: Vec<&Value> = key_defs.iter().filter(|k| !parsed.contains_key(s(k, "spalte"))).collect();
    if !missing.is_empty() {
        let filtered: Vec<&Value> = rows.iter().copied().filter(|r| fits(r, "")).collect();
        if !parsed.is_empty() && filtered.is_empty() {
            let (col, val) = parsed
                .iter()
                .find(|(c, v)| !rows.iter().any(|r| key_matches_row(key_def(c), v, &r[c.as_str()])))
                .or_else(|| parsed.iter().next())
                .expect("a key was given");
            return about_table("not_found", entry, json!({
                "gesuchte_schluessel": parsed,
                "hinweis": format!(
                    "Keine Tabellenzeile für {col} = {} vorhanden (zusätzlich fehlt: {}). \
                     Nachbargrößen dienen nur zur Orientierung — nie interpolieren oder runden.",
                    py::repr(val),
                    missing.iter().map(|k| s(k, "spalte")).collect::<Vec<_>>().join(", ")
                ),
                "nachbarn": neighbours_for_key(key_def(col), val, &rows),
                "geltungsbereich": scope(entry),
            }));
        }
        let mut lacking = Vec::new();
        for k in &missing {
            let col = s(k, "spalte");
            let mut vals: Vec<Value> = Vec::new();
            let mut seen = HashSet::new();
            for r in &filtered {
                let v = if s(k, "art") == "bereich" { json!(fmt_range(&r[col], s(k, "einheit"))) } else { r[col].clone() };
                if seen.insert(v.as_f64().map_or_else(|| v.to_string(), |x| format!("n{x}"))) {
                    vals.push(v);
                }
            }
            if s(k, "art") != "bereich" {
                vals.sort_by(by_sort_key);
            }
            let mut item = obj(pick(k, &["spalte", "name", "einheit", "art"]));
            item.insert("moegliche_werte".into(), json!(first(vals)));
            lacking.push(item);
        }
        let names: Vec<String> = missing.iter().map(|k| format!("{} ({})", s(k, "spalte"), s(k, "name"))).collect();
        return about_table("missing_keys", entry, json!({
            "angegebene_schluessel": parsed,
            "hinweis": format!("Fehlende(r) Schlüssel: {}. Bitte angeben (es wird kein Wert automatisch ausgewählt).", names.join(", ")),
            "fehlende_schluessel": lacking,
        }));
    }

    let Some(row) = rows.iter().copied().find(|r| fits(r, "")) else {
        let mut near = Obj::new();
        for k in key_defs {
            let col = s(k, "spalte");
            let mut pool: Vec<&Value> = rows.iter().copied().filter(|r| fits(r, col)).collect();
            if pool.is_empty() {
                pool = rows.clone();
            }
            if !pool.iter().any(|r| key_matches_row(k, &parsed[col], &r[col])) {
                near.insert(col.into(), neighbours_for_key(k, &parsed[col], &pool));
            }
        }
        let desc: Vec<String> = key_defs
            .iter()
            .map(|k| {
                let unit = s(k, "einheit");
                let sep = if unit.is_empty() { "" } else { " " };
                format!("{} = {}{sep}{unit}", s(k, "spalte"), py::text(&parsed[s(k, "spalte")]))
            })
            .collect();
        let near = if near.len() == 1 { near.values().next().cloned().unwrap() } else { Value::Object(near) };
        let mut out = about_table("not_found", entry, json!({
            "gesuchte_schluessel": parsed,
            "hinweis": format!(
                "Größe nicht in der Tabelle ({}). Kein Wert zurückgegeben. \
                 Die aufgeführten Nachbargrößen sind ausdrücklich Nachbarn, nicht die gefragte Größe — nie interpolieren oder runden.",
                desc.join(", ")
            ),
            "nachbarn": near,
            "geltungsbereich": scope(entry),
        }));
        add_source(&mut out, entry);
        return out;
    };

    let (mut values, mut empty) = (Obj::new(), Vec::new());
    for c in selected {
        let col = s(c, "spalte");
        match row.get(col) {
            Some(v) => {
                let kind = if v.is_array() { "bereich" } else { "wert" };
                values.insert(col.into(), json!({"name": c["name"], "einheit": c["einheit"], kind: v}));
            }
            None if !columns.is_empty() => empty.push(col),
            None => {}
        }
    }
    let status = if values.is_empty() { "no_value" } else { "ok" };
    let mut out = about_table(status, entry, json!({
        "werte": values, "zeile": format_row(tab, row), "geltungsbereich": scope(entry), "pruefstatus": entry["pruefstatus"],
    }));
    add_exceptions(&mut out, entry);
    let mut notes: Vec<String> = Vec::new();
    if truthy(row.get("hinweis")) {
        notes.push(py::text(&row["hinweis"]));
    }
    if !empty.is_empty() {
        out["fehlende_spalten_in_zeile"] = json!(empty);
        notes.push(format!("Für diese Zeile sind im Katalog keine Werte für {} hinterlegt.", empty.join(", ")));
    }
    if !notes.is_empty() {
        out["hinweis"] = json!(notes.join(" "));
    }
    add_source(&mut out, entry);
    out
}

// ---------------------------------------------------------------- shared parts of an answer

pub fn scope(entry: &Value) -> Value {
    Value::Object(
        entry["geltungsbereich"]
            .as_object()
            .into_iter()
            .flatten()
            .filter(|(_, v)| v.as_array().is_some_and(|a| !a.is_empty()))
            .map(|(k, v)| (k.clone(), v.clone()))
            .collect(),
    )
}

/// The first source, without a quote. The build keeps only sources with a public address.
pub fn source(entry: &Value) -> Option<Value> {
    arr(entry, "quellen").iter().find_map(|q| {
        let src: Obj = ["url", "werk", "auflage", "stelle"]
            .iter()
            .filter(|k| truthy(q.get(**k)))
            .map(|k| (k.to_string(), json!(py::text(&q[*k]))))
            .collect();
        (!src.is_empty()).then_some(Value::Object(src))
    })
}

fn add_source(out: &mut Value, entry: &Value) {
    if let Some(src) = source(entry) {
        out["quelle"] = src;
    }
    if crate::answer::private(entry) {
        out["privat"] = json!(true);
    }
}

fn add_exceptions(out: &mut Value, entry: &Value) {
    if truthy(entry.get("ausnahmen")) {
        out["ausnahmen"] = entry["ausnahmen"].clone();
    }
}

/// One row of `dickenbereiche`: "blech up to 50 mm: R_p02_min 460, R_m_min 530 (DIN EN 485-2)".
pub fn thickness(d: &Value) -> String {
    let vals: Vec<String> = d
        .as_object()
        .into_iter()
        .flatten()
        .filter(|(k, v)| !["form", "bis_mm", "ueber_mm", "norm", "quelle"].contains(&k.as_str()) && !v.is_null())
        .map(|(k, v)| format!("{k} {}", py::text(v)))
        .collect();
    let over = bound(d, "ueber_mm").map_or(String::new(), |x| format!("over {} ", py::g(x)));
    let upto = match bound(d, "bis_mm") {
        Some(x) => format!("up to {} mm", py::g(x)),
        None if !over.is_empty() => "mm".into(),
        None => "any thickness".into(),
    };
    format!("{} {over}{upto}: {} ({})", s(d, "form"), vals.join(", "), s(d, "norm")).trim().to_string()
}

// ---------------------------------------------------------------- materials

fn generic(word: &str) -> bool {
    GENERIC_MATERIALS.contains(&word)
}

fn material_entries(entries: &[Value]) -> Vec<&Value> {
    let by_area: Vec<&Value> = entries.iter().filter(|e| s(e, "_area") == "werkstoffe").collect();
    if !by_area.is_empty() {
        return by_area;
    }
    entries.iter().filter(|e| !scope_list(e, "werkstoff").is_empty() && !truthy(e.get("tabelle"))).collect()
}

/// The names and numbers that mean this entry's material and no other, each with the catalog's spelling.
fn specific_designations(entry: &Value) -> Vec<(String, String)> {
    let mut out: Vec<(String, String)> = Vec::new();
    for raw in strs(scope_list(entry, "werkstoff")) {
        let c = compact(raw);
        if c.is_empty() || generic(&c) {
            continue;
        }
        let mut names = vec![c];
        let dotted = compact_keep_dot(raw);
        if !dotted.is_empty() {
            names.push(dotted);
        }
        let norm = norm_text(raw);
        if let Some(m) = EN_ALLOY.captures(&norm) {
            names.extend([m[2].to_string(), format!("{}{}", &m[1], &m[2]), format!("al{}", &m[2])]);
        }
        if let Some(m) = AISI.captures(&norm) {
            names.push(m[1].to_string());
        }
        if let Some(m) = GJL.captures(&norm) {
            names.push(compact(&m[1]));
        }
        for n in names {
            match out.iter_mut().find(|(k, _)| *k == n) {
                Some((_, v)) => *v = raw.to_string(),
                None => out.push((n, raw.to_string())),
            }
        }
    }
    out
}

/// Known designations standing as a word of their own in the query ("Edelstahl 1.4301").
fn named_designations(query: &str, entries: &[&Value]) -> Vec<String> {
    if query.ends_with('+') {
        return Vec::new();
    }
    let words: HashSet<String> = query
        .split(|c: char| c.is_whitespace() || "()/,;".contains(c))
        .map(|w| {
            let c = compact(w);
            match c.strip_prefix("aa") {
                Some(r) if r.len() >= 4 && r.bytes().take(4).all(|b| b.is_ascii_digit()) => r.to_string(),
                _ => c,
            }
        })
        .collect();
    let mut out: Vec<String> = Vec::new();
    for e in entries {
        for (key, raw) in specific_designations(e) {
            if key.len() >= 4 && words.contains(&key) && !out.contains(&raw) {
                out.push(raw);
            }
        }
    }
    out
}

fn material_summary(entry: &Value, brief: bool) -> Value {
    let names = scope_list(entry, "werkstoff");
    if !brief {
        return json!({
            "entry_id": entry["id"], "werkstoff": names,
            "zustand": scope_list(entry, "festigkeitsklasse"), "massgrenzen": scope_list(entry, "groesse"),
        });
    }
    let mut short: Vec<&Value> = names.iter().filter(|w| !generic(&compact(&py::text(w)))).collect();
    if short.is_empty() {
        short = names.iter().collect();
    }
    short.truncate(2);
    json!({"entry_id": entry["id"], "werkstoff": short})
}

/// Separate a trailing temper, condition or grade ("6082 T6", "6082T6", "S355J2+N", "Ti-6Al-4V Grade 5").
fn split_material_temper(query: &str) -> (String, Option<String>) {
    let q = query.trim();
    for pat in TEMPERS.iter() {
        let Some(m) = pat.captures(q) else { continue };
        let (base, temper) = (m[1].trim(), m[2].trim());
        if !base.is_empty() && !["en", "enaw", "enac", "aisi", "din", "sae", "pa", "tpu", "cu", "al"].contains(&compact(base).as_str()) {
            return (base.to_string(), Some(temper.to_string()));
        }
    }
    (q.to_string(), None)
}

fn matched_condition(entry: &Value, temper: &str) -> Option<String> {
    let t = compact(temper);
    strs(scope_list(entry, "festigkeitsklasse")).into_iter().find(|fk| compact(fk) == t).map(str::to_string)
}

fn detect_named_condition(query: &str, entry: &Value) -> Option<String> {
    let q = norm_text(query);
    let hits: Vec<&str> =
        strs(scope_list(entry, "festigkeitsklasse")).into_iter().filter(|fk| stands_alone(&norm_text(fk), &q)).collect();
    first_max(&hits, |h| h.chars().count() as f64).map(str::to_string)
}

fn value_name(w: &Value) -> String {
    w.get("name").map(py::text).unwrap_or_default()
}

/// With a named grade or condition, drop the values that belong to another one.
fn filter_by_condition<'a>(values: Vec<&'a Value>, entry: &Value, chosen: Option<&str>) -> Vec<&'a Value> {
    let all = strs(scope_list(entry, "festigkeitsklasse"));
    let Some(chosen) = chosen.filter(|_| all.len() >= 2).map(norm_text) else {
        return values;
    };
    let others: Vec<String> = all.iter().map(|fk| norm_text(fk)).filter(|fk| *fk != chosen).collect();
    values
        .into_iter()
        .filter(|w| {
            let name = norm_text(&value_name(w));
            stands_alone(&chosen, &name) || !others.iter().any(|o| stands_alone(o, &name))
        })
        .collect()
}

fn match_material_property<'a>(query: &str, values: &[&'a Value]) -> (Vec<&'a Value>, bool) {
    let (q_norm, q_comp) = (norm_text(query), compact(query));
    let q_clean: String =
        q_norm.chars().filter(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || ".,%+/-".contains(*c) || c.is_whitespace()).collect();
    let q_clean = q_clean.trim();
    let title_of = |name: &str| name.split('(').next().unwrap_or("").to_string();

    for spec in PROPERTY_SPECS {
        if !spec.aliases.iter().any(|a| q_clean == norm_text(a) || q_comp == compact(a)) {
            continue;
        }
        let patterns: Vec<Regex> = spec.patterns.iter().map(|p| re(p)).collect();
        let excludes: Vec<Regex> = spec.excludes.iter().map(|p| re(p)).collect();
        let scale = HARDNESS_SCALES.iter().find(|(_, words)| words.iter().any(|w| q_norm.contains(w))).map(|(k, _)| *k);
        let surface = ["rand", "oberflaeche", "surface"].iter().any(|x| q_norm.contains(x));
        let hits = values
            .iter()
            .copied()
            .filter(|w| {
                let name = value_name(w);
                let (title, full) = (norm_text(&title_of(&name)), norm_text(&name));
                if excludes.iter().any(|x| x.is_match(&title) || x.is_match(&full)) || !patterns.iter().any(|p| p.is_match(&title)) {
                    return false;
                }
                if spec.id != "hardness" {
                    return true;
                }
                let unit = norm_text(s(w, "einheit"));
                scale.is_none_or(|k| unit.starts_with(k)) && (!surface || title.contains("rand") || title.contains("oberflaeche"))
            })
            .collect();
        return (hits, spec.strength);
    }

    let hits = values
        .iter()
        .copied()
        .filter(|w| {
            let name = value_name(w);
            !q_comp.is_empty() && (compact(&name) == q_comp || compact(&title_of(&name)) == q_comp)
        })
        .collect();
    (hits, ["festigkeit", "grenze", "strength", "yield", "tensile"].iter().any(|k| q_norm.contains(k)))
}

fn format_material_value(w: &Value) -> Value {
    let mut item = obj(json!({"name": w["name"], "einheit": s(w, "einheit")}));
    for k in ["wert", "bereich"] {
        if let Some(v) = w.get(k) {
            item.insert(k.into(), v.clone());
        }
    }
    Value::Object(item)
}

fn lookup_material(material: &str, property: Option<&str>, entries: &[Value]) -> Value {
    let mats = material_entries(entries);
    let (q_raw, q_comp) = (material.trim(), compact(material));
    let quoted = py::str_repr(q_raw);
    let family = |test: &dyn Fn(&str) -> bool| -> Vec<Value> {
        mats.iter().filter(|e| strs(scope_list(e, "werkstoff")).iter().any(|w| test(w))).map(|e| material_summary(e, true)).collect()
    };
    let everything = || mats.iter().map(|e| material_summary(e, true)).collect::<Vec<_>>();

    if q_comp.is_empty() || generic(&q_comp) {
        let mut list = Vec::new();
        if !q_comp.is_empty() {
            let q_norm = norm_text(q_raw);
            list = family(&|w| compact(w).contains(&q_comp) || norm_text(w).contains(&q_norm));
        }
        if list.is_empty()
            && let Some((_, de)) = EN_GENERIC_TO_DE.iter().find(|(en, _)| *en == q_comp)
        {
            list = family(&|w| compact(w).contains(de));
        }
        return json!({
            "status": "generic_material", "gesucht": q_raw,
            "hinweis": format!(
                "{quoted} ist eine allgemeine Werkstoffbezeichnung und kein exakter Werkstofftreffer. \
                 Bitte konkrete Bezeichnung oder Werkstoffnummer angeben (z. B. EN AW-6082, 1.4301, AISI 304)."
            ),
            "werkstoffe": if list.is_empty() { everything() } else { list },
        });
    }

    let (base, temper) = split_material_temper(q_raw);
    let known_as = |text: &str| -> Vec<&Value> {
        let keys = [compact(text), compact_keep_dot(text)];
        mats.iter().copied().filter(|e| specific_designations(e).iter().any(|(k, _)| keys.contains(k))).collect()
    };
    // "PLA+" is a modified material, not PLA
    let mut matched = if q_raw.ends_with('+') { Vec::new() } else { known_as(q_raw) };
    let mut used_temper: Option<String> = None;
    if matched.is_empty()
        && let Some(t) = temper
        && !generic(&compact(&base))
    {
        matched = known_as(&base);
        if !matched.is_empty() {
            used_temper = Some(t);
        }
    }

    if matched.is_empty() {
        let named = named_designations(q_raw, &mats);
        let hint = if named.is_empty() {
            format!(
                "Werkstoff {quoted} ist im Katalog nicht vorhanden. Kein Wert zurückgegeben — \
                 nie Kennwerte eines verwandten Werkstoffs übernehmen."
            )
        } else {
            format!(
                "Werkstoff {quoted} ist unter dieser Schreibweise nicht im Katalog. Kein Wert zurückgegeben. \
                 Der Text enthält {}: Ist das gemeint, nur mit dieser Bezeichnung (und dem Zustand) fragen.",
                named.join(", ")
            )
        };
        let mut out = json!({"status": "not_found", "gesucht": q_raw, "hinweis": hint});
        if !named.is_empty() {
            out["enthaltene_bezeichnungen"] = json!(named);
        }
        out["werkstoffe"] = json!(everything());
        return out;
    }
    if matched.len() > 1
        && let Some(t) = &used_temper
    {
        let by_temper: Vec<&Value> = matched.iter().copied().filter(|e| matched_condition(e, t).is_some()).collect();
        if by_temper.len() == 1 {
            matched = by_temper;
        }
    }
    if matched.len() > 1 {
        return json!({
            "status": "ambiguous_material", "gesucht": q_raw,
            "hinweis": format!("Bezeichnung {quoted} passt auf mehrere Werkstoffe. Bitte eindeutige Bezeichnung oder Werkstoffnummer angeben:"),
            "werkstoffe": matched.iter().map(|e| material_summary(e, false)).collect::<Vec<_>>(),
        });
    }

    let entry = matched[0];
    let conditions = strs(scope_list(entry, "festigkeitsklasse"));
    let about = json!({
        "werkstoff": scope_list(entry, "werkstoff"), "zustand": conditions, "massgrenzen": scope_list(entry, "groesse"),
    });
    let chosen = match &used_temper {
        None => detect_named_condition(q_raw, entry),
        Some(t) => match matched_condition(entry, t) {
            Some(c) => Some(c),
            None => {
                let (base, t) = (py::str_repr(&base), py::str_repr(t));
                let hint = if conditions.is_empty() {
                    format!("Für Werkstoff {base} ist im Katalog kein Zustand {t} hinterlegt. Kein Wert zurückgegeben.")
                } else {
                    format!(
                        "Werkstoff {base} ist im Katalog nur im Zustand {} hinterlegt, nicht im gefragten Zustand {t}. Kein Wert zurückgegeben.",
                        conditions.join(", ")
                    )
                };
                let mut out = obj(json!({"status": "not_found", "entry_id": entry["id"], "gesucht": q_raw}));
                out.extend(obj(about));
                out.insert("hinweis".into(), json!(hint));
                return Value::Object(out);
            }
        },
    };

    let values = filter_by_condition(arr(entry, "werte").iter().collect(), entry, chosen.as_deref());
    let property = property.map(str::trim).filter(|p| !p.is_empty());
    let (hits, strength) = match property {
        Some(p) => match_material_property(p, &values),
        None => (values.clone(), true),
    };
    if let Some(p) = property.filter(|_| hits.is_empty()) {
        let mut out = obj(json!({"status": "property_not_found", "entry_id": entry["id"]}));
        out.extend(obj(about));
        out.extend(obj(json!({
            "gesuchte_eigenschaft": p,
            "hinweis": format!(
                "Eigenschaft {} ist für {} im Katalog nicht vorhanden. Nie den Wert eines verwandten Werkstoffs übernehmen.",
                py::str_repr(p), s(entry, "id")
            ),
            "vorhandene_eigenschaften": values.iter().map(|w| &w["name"]).collect::<Vec<_>>(),
        })));
        return Value::Object(out);
    }

    let mut out = obj(json!({"status": "ok", "entry_id": entry["id"]}));
    out.extend(obj(about));
    out.extend(obj(json!({
        "werte": hits.iter().map(|w| format_material_value(w)).collect::<Vec<_>>(),
        "geltungsbereich": scope(entry), "pruefstatus": entry["pruefstatus"],
    })));
    let mut out = Value::Object(out);
    let ranges = arr(entry, "dickenbereiche");
    if !ranges.is_empty() && strength {
        out["dickenbereiche"] = ranges.iter().map(|d| json!(thickness(d))).collect();
        if conditions.len() > 1 {
            out["dickenbereiche_hinweis"] = json!(format!(
                "Die Dickenbereiche nennen keinen Zustand ({}). Vor Gebrauch in der genannten Norm prüfen, für welchen Zustand sie gelten.",
                conditions.join(", ")
            ));
        }
    }
    if let Some(c) = chosen.filter(|_| conditions.len() > 1 && strength) {
        let open: Vec<String> = hits.iter().map(|w| value_name(w)).filter(|n| !stands_alone(&norm_text(&c), &norm_text(n))).collect();
        if !open.is_empty() {
            out["hinweis"] = json!(format!("Nicht nach Zustand {c} aufgeschlüsselt: {}.", open.join("; ")));
        }
    }
    add_exceptions(&mut out, entry);
    add_source(&mut out, entry);
    out
}

// ---------------------------------------------------------------- entry point

pub fn lookup(params: &Value, entries: &[Value]) -> Value {
    let text = |k: &str| params.get(k).filter(|v| truthy(Some(v))).map(py::text).filter(|t| !t.trim().is_empty());
    let columns: Vec<String> = match params.get("columns") {
        Some(Value::String(c)) => vec![c.trim().to_string()],
        Some(Value::Array(a)) => a.iter().filter(|v| !v.is_null()).map(|v| py::text(v).trim().to_string()).collect(),
        _ => Vec::new(),
    };
    let columns: Vec<String> = columns.into_iter().filter(|c| !c.is_empty()).collect();
    match (text("table"), text("material")) {
        (Some(_), Some(_)) => json!({
            "status": "error",
            "hinweis": "Bitte entweder `table` (Normtabelle) oder `material` (Werkstoffkennwert) angeben, nicht beides zusammen.",
        }),
        (None, Some(m)) => lookup_material(&m, text("property").as_deref(), entries),
        (Some(t), None) => lookup_table(&t, params.get("keys"), &columns, entries),
        (None, None) => json!({
            "status": "overview",
            "hinweis": "Bitte `table` (mit `keys`) für Normtabellen oder `material` (mit optional `property`) für Werkstoffkennwerte angeben.",
            "tabellen": entries.iter().filter(|e| e["tabelle"].is_object()).map(|e| table_summary(e, true)).collect::<Vec<_>>(),
            "werkstoffe": material_entries(entries).iter().map(|e| material_summary(e, true)).collect::<Vec<_>>(),
        }),
    }
}

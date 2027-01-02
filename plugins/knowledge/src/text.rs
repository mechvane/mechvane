//! Normalizing and splitting text as `mechvane/katalog_suche.py` does. Used by `build.rs` for the index and the glossary and
//! at run time for the question, so both sides see the same words.

use crate::words::STOP;
use regex_lite::{Captures, Regex};
use std::sync::LazyLock;

pub fn re(p: &str) -> Regex {
    Regex::new(p).unwrap()
}

static STANDARD: LazyLock<Regex> = LazyLock::new(|| re(r"\b(din|iso|en|vdi|astm|sae)\s+(\d)"));
static PH_STEEL: LazyLock<Regex> = LazyLock::new(|| re(r"\b(\d{2})-(\d)\s?ph\b"));
static DIE_TOOL: LazyLock<Regex> = LazyLock::new(|| re(r"\bdie (width|opening|casting|cast)\b"));
static HYPHENED: LazyLock<Regex> = LazyLock::new(|| re(r"\b[a-z0-9]+(?:-[a-z0-9]+)+\b"));
pub static TOKEN: LazyLock<Regex> = LazyLock::new(|| re(r"[a-z]+\d+(?:x\d+(?:\.\d+)?)?|\d+(?:[.,]\d+)*|[a-z][a-z0-9]*"));

/// Python's `\b`, `\w` and `\s` know Unicode, `regex-lite` only ASCII. A letter or digit outside ASCII (ø, µ, ²) becomes `_`:
/// still part of a word, still in none of the patterns' classes.
pub fn ascii_words(text: &str) -> String {
    text.chars()
        .map(|c| match c {
            c if c.is_ascii() => c,
            c if c.is_alphanumeric() => '_',
            c if c.is_whitespace() => ' ',
            c => c,
        })
        .collect()
}

/// `replace_all`, skipped when no match is possible: `regex-lite` is slow, and the user's own tables can be megabytes of text
/// that is split while a question waits.
fn replace_where(possible: bool, pattern: &Regex, text: String, with: &str) -> String {
    if possible { pattern.replace_all(&text, with).into_owned() } else { text }
}

pub fn normalize(text: &str) -> String {
    let t = text.to_lowercase().replace('ß', "ss").replace('ä', "ae").replace('ö', "oe").replace('ü', "ue");
    let t = ascii_words(&t);
    let standard = ["din ", "iso ", "en ", "vdi ", "astm ", "sae "].iter().any(|w| t.contains(w)) || t.contains(|c: char| c != ' ' && c.is_ascii_whitespace() || c == '\u{b}');
    let t = replace_where(standard, &STANDARD, t, "$1$2"); // din 912 -> din912
    let t = replace_where(t.contains("ph"), &PH_STEEL, t, "ph${1}x${2}"); // 17-4PH is one name
    replace_where(t.contains("die "), &DIE_TOOL, t, "die$1") // the tool, not the German article
}

fn join_hyphens(text: &str) -> String {
    if !text.contains('-') {
        return text.to_string();
    }
    HYPHENED
        .replace_all(text, |m: &Captures| {
            let spaced = m[0].replace('-', " ");
            if m[0].starts_with(|c: char| c.is_ascii_digit()) { spaced } else { format!("{} {spaced}", m[0].replace('-', "")) }
        })
        .into_owned()
}

/// All words of a text, stop words included.
pub fn all_tokens(text: &str) -> Vec<String> {
    TOKEN.find_iter(&join_hyphens(&normalize(text))).map(|m| m.as_str().replace(',', ".")).collect()
}

pub fn is_stop(word: &str) -> bool {
    STOP.binary_search(&word).is_ok()
}

/// A word of one or two letters. It counts only inside a glossary key ("o ring", "ip rating").
pub fn is_short(word: &str) -> bool {
    word.len() < 3 && is_alpha(word)
}

pub fn is_alpha(word: &str) -> bool {
    !word.is_empty() && word.bytes().all(|b| b.is_ascii_alphabetic())
}

pub fn is_digits(word: &str) -> bool {
    !word.is_empty() && word.bytes().all(|b| b.is_ascii_digit())
}

/// "48" or "0.14".
pub fn is_plain_number(word: &str) -> bool {
    match word.split_once('.') {
        Some((a, b)) => is_digits(a) && is_digits(b),
        None => is_digits(word),
    }
}

pub fn raw_tokens(text: &str) -> Vec<String> {
    all_tokens(text).into_iter().filter(|t| !is_stop(t)).collect()
}

pub fn tokens(text: &str) -> Vec<String> {
    raw_tokens(text).into_iter().filter(|t| !is_short(t)).collect()
}

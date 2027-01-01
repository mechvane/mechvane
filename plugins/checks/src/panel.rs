// The findings panel (#345): `all-rules` lists its findings in a docked table, a click on a row selects the face, edge or
// body the finding is about and frames it in the 3D view. The JSON that `all-rules` returns is not touched; the panel is a
// side effect of the run, and every host call here is best-effort (a headless `plugin.run`, the gate and MCP agents work
// without a panel, and a refused call must never break their result).
//
// Not possible in SolidCraft 0.66 (docs/research/2026-12-14-plugin-ausgabe.md): coloured badges, links, 3D overlays,
// clipboard. The status therefore is the text FAIL / OK in the first column.

use crate::common::{self, Design};
use crate::craft::plugin::types::{Datum, PluginError, Value as Cell};
use crate::craft::plugin::ui::{self, Column, Declarations, DockZone, Layout, Node, PanelSpec, SelectionMode, TableSpec, Widget};
use crate::craft::plugin::commands;
use serde_json::{Value, json};
use std::collections::HashMap;

pub const PANEL: &str = "findings";
pub const SELECT_ENTRY: &str = "select-finding";

/// The panel as `runtime.ui` in plugin.json declares it (the two must stay equal; `plugin check` compares them).
pub fn describe() -> Declarations {
    let column = |key: &str, label: &str| Column { key: key.into(), label: label.into(), unit: None };
    let table = TableSpec {
        bind: "/findings".into(),
        row_id: "id".into(),
        columns: vec![
            column("status", "Status"),
            column("rule", "Rule"),
            column("where", "Part / face"),
            column("value", "Actual"),
            column("threshold", "Limit"),
            column("message", "Finding"),
            column("source", "Source"),
            column("quote", "Quote"),
        ],
        select: SelectionMode::Single,
        on_select: Some(SELECT_ENTRY.into()),
        on_edit: None,
    };
    let nodes = vec![Node { widget: Widget::Table(table) }];
    let panel = PanelSpec {
        id: PANEL.into(),
        title: "Mechvane findings".into(),
        zones: vec![DockZone::Bottom, DockZone::Right],
        layout: Layout { root: 0, nodes },
    };
    Declarations { ui_version: 1, panels: vec![panel], workspaces: vec![] }
}

/// A face or edge name to the (body, index) pairs that carry it.
type Names<'a> = HashMap<&'a str, Vec<(&'a str, u64)>>;

/// The faces and edges the rows name, of every body with their index, as `model.faces` / `model.edges` report them. Only those: all names of a
/// large part are more than a megabyte.
fn name_index<'a>(design: &'a Design, rows: &[(&str, &'a Value)]) -> (Names<'a>, Names<'a>) {
    let named = |key: &str| rows.iter().filter_map(|(_, f)| Some((f["location"][key].as_str()?, Vec::new()))).collect::<Names<'a>>();
    let (mut faces, mut edges) = (named("face"), named("edge"));
    for (body, ex) in &design.bodies {
        let Some(b) = body["name"].as_str() else { continue };
        for (list, map) in [(&ex.faces, &mut faces), (&ex.edges, &mut edges)] {
            for f in list {
                if let (Some(n), Some(i)) = (f["name"].as_str(), f["index"].as_u64()) {
                    if let Some(of) = map.get_mut(n) { of.push((b, i)) }
                }
            }
        }
    }
    (faces, edges)
}

/// Whether the point lies in the body's bounding box (a small margin for points on the surface).
fn in_bbox(body: &Value, point: &Value) -> bool {
    let (Some(lo), Some(hi), Some(p)) = (common::v(&body["bbox"]["min"]), common::v(&body["bbox"]["max"]), common::v(point)) else { return false };
    (0..3).all(|i| p[i] >= lo[i] - 0.01 && p[i] <= hi[i] + 0.01)
}

/// What a click on the finding selects: `{"t": "face"|"edge"|"body", "b": body, "i": index, "n": name}`, or null. A name that several
/// bodies carry goes to the body the finding names (`location.body`), else to the one whose bounding box holds its point.
fn target(loc: &Value, design: &Design, faces: &Names, edges: &Names) -> Value {
    let pick = |names: &Names, n: &str, t: &str| {
        let cands = names.get(n)?;
        let by_name = loc["body"].as_str().and_then(|b| cands.iter().find(|(c, _)| *c == b));
        let by_point = || cands.iter().find(|(c, _)| design.bodies.iter().any(|(b, _)| b["name"] == *c && in_bbox(b, &loc["point"])));
        by_name.or_else(by_point).or(cands.first()).map(|(b, i)| json!({"t": t, "b": b, "i": i, "n": n}))
    };
    if let Some(n) = loc["face"].as_str() { if let Some(t) = pick(faces, n, "face") { return t } }
    if let Some(n) = loc["edge"].as_str() { if let Some(t) = pick(edges, n, "edge") { return t } }
    if let Some(b) = loc["body"].as_str() { return json!({"t": "body", "b": b}) }
    Value::Null
}

/// A number as plain text, without trailing zeros (`6`, `0.8`).
fn num(x: &Value, unit: &str) -> String {
    match x.as_f64() {
        Some(v) => format!("{}{unit}", common::py_float(v).trim_end_matches(".0")),
        None => "-".into(),
    }
}

/// Every finding with a value is a length in mm except `hole_depth_ratio` (a ratio); overhang and undercut findings carry no value.
fn unit_of(rule: &str) -> &'static str { if rule == "hole_depth_ratio" { " ×" } else { " mm" } }

fn text(path: String, s: impl Into<String>) -> Datum { Datum { path, value: Cell::Text(s.into()) } }

/// A panel holds 1 MiB of data and 100,000 rows; a row is about 0.9 KB, so a large part would lose its whole panel
/// (the data call fails after the old rows are cleared). The panel therefore shows this many rows, failures first.
const MAX_ROWS: usize = 300;
/// Longest text of a cell (messages and quotes); the JSON result has the full text.
const MAX_CELL: usize = 300;

fn clip(s: &str) -> String {
    if s.chars().count() <= MAX_CELL { return s.to_string() }
    format!("{}…", s.chars().take(MAX_CELL - 1).collect::<String>())
}

/// Fill the panel from the result of `all-rules` and show it. Errors are the caller's to ignore.
pub fn publish(result: &Value, design: &Design) -> Result<(), PluginError> {
    let mut rows: Vec<(&str, &Value)> = Vec::new(); // no copies: a large part has thousands, and a run 16 MiB
    for (rule, r) in result.as_object().into_iter().flatten() {
        for f in r["findings"].as_array().into_iter().flatten() { rows.push((rule, f)) }
    }
    // failures first, then warnings, then the rest; the order of the rules is kept within each
    let rank = |r: &(&str, &Value)| match r.1["status"].as_str() { Some("fail") => 0, Some("warn") => 1, _ => 2 };
    rows.sort_by_key(rank);
    let hidden = rows.len().saturating_sub(MAX_ROWS);
    rows.truncate(MAX_ROWS);
    let (faces, edges) = name_index(design, &rows);
    let mut cells = Vec::new();
    for (n, &(rule, f)) in rows.iter().enumerate() {
        let loc = &f["location"];
        let t = target(loc, design, &faces, &edges);
        let at = loc["face"].as_str().or(loc["edge"].as_str()).or(loc["body"].as_str()).unwrap_or("-");
        let p = |k: &str| format!("/findings/{n}/{k}");
        let src = &f["source"];
        let unit = unit_of(rule);
        cells.push(text(p("id"), format!("{n}:{t}")));
        cells.push(text(p("status"), f["status"].as_str().unwrap_or("?").to_uppercase()));
        cells.push(text(p("rule"), rule));
        cells.push(text(p("where"), at));
        cells.push(text(p("value"), num(&f["value"], unit)));
        cells.push(text(p("threshold"), num(&f["threshold"], unit)));
        cells.push(text(p("message"), clip(f["message"].as_str().unwrap_or(""))));
        cells.push(text(p("source"), src["entry"].as_str().unwrap_or("-")));
        cells.push(text(p("quote"), clip(src["zitat"].as_str().unwrap_or("-"))));
    }
    if hidden > 0 {
        let p = |k: &str| format!("/findings/{}/{k}", rows.len());
        cells.push(text(p("id"), format!("{}:null", rows.len())));
        cells.push(text(p("status"), "INFO"));
        cells.push(text(p("message"), format!("{hidden} more findings not shown (the JSON result has them, beyond 1 MiB only the number of those that passed)")));
    }
    ui::clear_data(PANEL)?;
    ui::set_data(PANEL, &cells)?;
    ui::show_panel(PANEL, true)
}

/// The `select.set` item for a row (`<n>:<target json>`), or why there is none.
fn item_of(row: &str) -> Result<(Value, Value), &'static str> {
    let t: Value = row.split_once(':').and_then(|(_, j)| serde_json::from_str(j).ok()).unwrap_or(Value::Null);
    match (t["t"].as_str(), t["b"].as_str()) {
        (Some("body"), Some(b)) => Ok((json!({"type": "body", "name": b}), t.clone())),
        (Some(k @ ("face" | "edge")), Some(b)) if t["i"].is_u64() => Ok((json!({"type": k, "body": b, "index": t["i"]}), t.clone())),
        _ => Err("this finding has no face or body to select"),
    }
}

/// Whether the face or edge at the target's index still carries the name the check saw (the design may have changed since).
fn still_there(t: &Value) -> bool {
    let (cmd, key) = match t["t"].as_str() { Some("face") => ("model.faces", "faces"), Some("edge") => ("model.edges", "edges"), _ => return true };
    let Ok(r) = common::run(cmd, json!({"body": t["b"]})) else { return false };
    r[key].as_array().into_iter().flatten().any(|f| f["index"] == t["i"] && f["name"] == t["n"])
}

/// The entry behind a click on a row: select the finding's face, edge or body and frame it.
/// A stale row (the design changed since the check) gives a readable message, not an error, and selects nothing.
pub fn select(params: &Value) -> Value {
    let Some(row) = params["row"].as_str() else { return json!({"selected": false, "message": "select a finding in the table first"}) };
    let (item, t) = match item_of(row) { Ok(x) => x, Err(m) => return json!({"selected": false, "message": m}) };
    if !still_there(&t) { return json!({"selected": false, "message": "the design changed since the check, run it again"}) }
    let run = |cmd: &str, args: Value| commands::run(cmd, &args.to_string());
    if let Err(e) = run("select.set", json!({"items": [item]})) {
        return json!({"selected": false, "message": format!("the design changed since the check, run it again ({e:?})")});
    }
    // framing is a courtesy: the selection stays when it fails
    let _ = run("view.fit", json!({}));
    json!({"selected": true, "target": t})
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn number_text_drops_trailing_zero() {
        assert_eq!(num(&json!(6.0), " mm"), "6 mm");
        assert_eq!(num(&json!(0.8), " mm"), "0.8 mm");
        assert_eq!(num(&json!(null), " mm"), "-");
    }

    #[test]
    fn clip_keeps_short_and_cuts_long_text() {
        assert_eq!(clip("short"), "short");
        let c = clip(&"x".repeat(1000));
        assert_eq!(c.chars().count(), MAX_CELL);
        assert!(c.ends_with('…'));
    }

    #[test]
    fn row_to_select_item() {
        let (item, _) = item_of(r#"3:{"t":"face","b":"A","i":7,"n":"F2:bore:side:0"}"#).unwrap();
        assert_eq!(item, json!({"type": "face", "body": "A", "index": 7}));
        let (item, _) = item_of(r#"0:{"t":"body","b":"A"}"#).unwrap();
        assert_eq!(item, json!({"type": "body", "name": "A"}));
        assert!(item_of("5:null").is_err());
        assert!(item_of("garbage").is_err());
        assert!(item_of(r#"1:{"t":"face","b":"A"}"#).is_err());
    }

    #[test]
    fn a_row_finds_its_face() {
        // two bodies, 100 mm apart, with a face of the same name
        let mut design = common::load_design().unwrap();
        let (mut other, ex) = common::load_design().unwrap().bodies.remove(0);
        other["name"] = json!("Copy");
        other["bbox"] = json!({"min": [100, 0, 0], "max": [120, 20, 5]});
        design.bodies.push((other, ex));
        for (k, (_, ex)) in design.bodies.iter_mut().enumerate() { ex.faces[0]["index"] = json!(4 + k) }
        let face = |b: &str, i: usize| json!({"t": "face", "b": b, "i": i, "n": "F1:side:0"});
        for (loc, want) in [(json!({"face": "F1:side:0", "point": [1, 1, 1]}), face("Plate", 4)), (json!({"face": "F1:side:0", "point": [101, 1, 1]}), face("Copy", 5)),
                            (json!({"face": "F1:side:0", "body": "Copy"}), face("Copy", 5)), (json!({"face": "F1:side:0"}), face("Plate", 4)),
                            (json!({"face": "gone", "body": "Plate"}), json!({"t": "body", "b": "Plate"})), (json!({"edge": "gone"}), json!(null))] {
            let finding = json!({"location": loc});
            let (faces, edges) = name_index(&design, &[("undercut", &finding)]);
            assert_eq!(target(&finding["location"], &design, &faces, &edges), want, "{finding}");
        }
    }

    #[test]
    fn point_in_bbox() {
        let body = json!({"bbox": {"min": [0, 0, 0], "max": [10, 10, 10]}});
        assert!(in_bbox(&body, &json!([5, 5, 5])));
        assert!(in_bbox(&body, &json!([10.005, 5, 0])));
        assert!(!in_bbox(&body, &json!([11, 5, 5])));
        assert!(!in_bbox(&body, &json!(null)));
    }
}

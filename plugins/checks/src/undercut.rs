// Rule `undercut`: CNC faces that look down above the part's bottom and so cannot be reached from the tool direction
// in 3-axis milling (design_rules.py `_check_body` rule 8).

use crate::PluginError;
use crate::common::*;
use serde_json::{Value, json};

/// Faces of holes have their own rules.
fn of_hole(ex: &Extracted, name: &str) -> bool {
    ex.is_hole_face(name) || [":bore:", ":cbore:", ":csink:"].iter().any(|k| name.contains(k))
}

/// design_rules._slit: the faces of holes that are open along their length (a round groove with a narrow mouth): a straight edge along the axis,
/// at least half as long as the hole, leads from the wall to a face that is not part of it.
fn slit_faces(ex: &Extracted) -> Vec<&str> {
    let open = |h: &Hole| h.faces.iter().flat_map(|n| ex.edges_of(n)).any(|e| {
        let (Some(a), Some(b)) = (v(&e["start"]), v(&e["end"])) else { return false };
        let along = sub(b, a);
        if norm(along) < 0.5 * h.length || (norm(along) - e["length"].as_f64().unwrap_or(0.0)).abs() > 1e-6 || !parallel(along, h.axis, 1e-3) { return false }
        let mut t: Vec<String> = e["touches"].as_array().map(|a| a.iter().filter_map(|x| x.as_str().map(str::to_string)).collect()).unwrap_or_default();
        if t.is_empty() { t = edge_base(e["name"].as_str().unwrap_or_default()).split('|').map(str::to_string).collect() }
        t.iter().any(|n| !h.faces.contains(n))
    });
    ex.holes.iter().filter(|h| open(h)).flat_map(|h| h.faces.iter().map(String::as_str)).collect()
}

fn bottom(body: &Value, tool: V) -> f64 { bbox_corners(body).iter().map(|c| dot(*c, tool)).fold(f64::INFINITY, f64::min) }

/// design_rules.SLOW_SPLINES: inspect.overhang.report takes about a second for each free-form face of the body (SolidCraft 0.73).
const SLOW_SPLINES: usize = 3;

/// design_rules._upright_wall: a curved face that runs along the tool, like the wall of an engraved letter: a cylinder by its axis, any other by
/// its edges, of which each is a straight one along the tool or lies at one height, with the same points at every height.
fn upright_wall(f: &Value, ex: &Extracted, tool: V) -> bool {
    if let Some(cyl) = cyl_of(f) { return dot(unit(cyl.axis), tool).abs() > 1.0 - 1e-6 }
    let mut levels: Vec<(f64, Vec<V>)> = Vec::new();
    for e in ex.edges_of(f["name"].as_str().unwrap_or_default()) {
        let (Some(a), Some(m), Some(b)) = (v(&e["start"]), v(&e["mid"]), v(&e["end"])) else { return false };
        let (along, h) = (sub(b, a), dot(a, tool));
        if (norm(along) - e["length"].as_f64().unwrap_or(0.0)).abs() < 1e-6 && norm(along) > 1e-6 && dot(unit(along), tool).abs() > 1.0 - 1e-6 { continue }
        if [m, b].iter().any(|p| (dot(*p, tool) - h).abs() > 1e-4) { return false }
        let flat = [a, m, b].map(|p| sub(p, scale(tool, dot(p, tool))));
        match levels.iter_mut().find(|l| (l.0 - h).abs() < 1e-4) { Some(l) => l.1.extend(flat), None => levels.push((h, flat.to_vec())) }
    }
    let same = |a: &[V], b: &[V]| a.iter().all(|p| b.iter().any(|q| norm(sub(*p, *q)) < 1e-4));
    levels.len() == 2 && same(&levels[0].1, &levels[1].1) && same(&levels[1].1, &levels[0].1)
}

/// design_rules._curved_undercuts: curved faces that look down. A round groove is a finding, an outer round that reaches the part's bottom is open from
/// below, what is left is a note (mechvane/mechvane#2).
fn curved<'a>(body: &Value, ex: &'a Extracted, tool: V) -> &'a (Vec<Value>, Vec<Value>) {
    ex.curved_undercuts.get_or_init(|| {
        let name_of = |f: &Value| f["name"].as_str().unwrap_or_default().to_string();
        let slit = slit_faces(ex);
        let names: Vec<String> = ex.faces.iter().filter(|f| v(&f["plane_normal"]).is_none() && (slit.contains(&name_of(f).as_str()) || !of_hole(ex, &name_of(f)))
                                                            && !upright_wall(f, ex, tool))
            .map(name_of).collect();
        if names.is_empty() { return (Vec::new(), Vec::new()) }
        let splines = ex.faces.iter().filter(|f| f["surface_type"] == "spline").count();
        if splines > SLOW_SPLINES {
            return (Vec::new(), vec![note(body, None, &format!("{} curved face(s): measuring takes too long on a body with {splines} free-form faces", names.len()))])
        }
        measure(body, ex, tool, &names, &slit).unwrap_or_else(|e| (Vec::new(), vec![note(body, None, &format!("the curved faces: {}", reason(&e)))]))
    })
}

fn note(body: &Value, point: Option<&Value>, what: &str) -> Value {
    let mut location = json!({"body": body["name"]});
    if let Some(p) = point { location["point"] = p.clone() }
    json!({"rule": RULE, "location": location, "message": format!("Undercut was not checked on {what}")})
}

fn measure(body: &Value, ex: &Extracted, tool: V, names: &[String], slit: &[&str]) -> Result<(Vec<Value>, Vec<Value>), PluginError> {
    let report = run("inspect.overhang.report", json!({"body": body["name"], "direction": tool, "angle": 0.1f64.asin().to_degrees(), "angle_tolerance_deg": 0.01}))?;
    let names: std::collections::HashSet<&str> = names.iter().map(String::as_str).collect();
    let list = |key: &str| report[key].as_array().into_iter().flatten().filter_map(|o| Some((ex.faces.get(o["face"].as_u64()? as usize)?, o)))
        .filter(|(f, _)| f["name"].as_str().is_some_and(|n| names.contains(n))).collect::<Vec<_>>();
    let (down, left) = (list("faces"), list("unchecked"));
    let mut probes = Vec::new();
    for (f, o) in &down {
        let Some(cyl) = cyl_of(f) else { continue };
        let (Some(p), Some(low)) = (v(&o["steepest_point_mm"]), v(&o["lowest_point_mm"])) else { return Err(crate::invalid("inspect.overhang.report", "a point is missing")) };
        // both sides of the wall in the middle of the part that looks down: the reported points themselves lie on its edges
        let axis = unit(cyl.axis);
        let off_axis = |q: V| { let out = sub(q, cyl.origin); unit(sub(out, scale(axis, dot(out, axis)))) };
        let r = unit(add(off_axis(p), off_axis(low)));
        let along = 0.5 * (dot(sub(p, cyl.origin), axis) + dot(sub(cyl.centroid.unwrap_or(p), cyl.origin), axis));
        let foot = add(cyl.origin, scale(axis, along));
        probes.extend([PROBE, -PROBE].map(|d| add(foot, scale(r, cyl.radius + d))));
    }
    let inside = points_inside(&body["name"], &probes)?;
    let mut sides = inside.chunks(2);
    let (mut found, mut other, min_h) = (Vec::new(), Vec::new(), bottom(body, tool));
    for (f, o) in &down {
        let name = f["name"].as_str().unwrap_or_default();
        let (hollow, outer) = match cyl_of(f).and_then(|_| sides.next()) {
            Some(s) => (s[0] && !s[1], s[1] && !s[0]),
            None => (false, is_blend(name)), // a fillet or a chamfer along the bottom edge
        };
        if hollow && !slit.contains(&name) {
            found.push(json!({
                "rule": RULE, "status": "warn", "location": {"point": o["steepest_point_mm"], "face": name},
                "message": format!("Possible undercut on curved face {name}: {:.0} mm² of it look down and are not directly accessible from above in 3-axis CNC milling (Hubs CNC guide)",
                                   o["area_mm2"].as_f64().unwrap_or(0.0)),
            }));
        } else if !outer || v(&o["lowest_point_mm"]).is_none_or(|p| dot(p, tool) > min_h + 0.1) { other.push((name, &o["steepest_point_mm"])) }
    }
    let mut notes = Vec::new();
    if let Some((name, point)) = other.first() {
        let more = if other.len() > 1 { format!(" and {} more", other.len() - 1) } else { String::new() };
        notes.push(note(body, Some(*point), &format!("curved face {name}{more}: it looks down, and whether a cutter reaches it from another side is not measured")));
    }
    if !left.is_empty() {
        let shown: Vec<&str> = left.iter().take(5).filter_map(|(f, _)| f["name"].as_str()).collect();
        notes.push(note(body, None, &format!("{}{}: SolidCraft could not measure {}", shown.join(", "), if left.len() > 5 { " ..." } else { "" }, if left.len() == 1 { "it" } else { "them" })));
    }
    Ok((found, notes))
}

/// The notes on curved faces for `not_checked`; none when the profile does not check undercuts.
pub fn notes(body: &Value, ex: &Extracted, profile: &Profile) -> Vec<Value> {
    if profile.cfg["check_undercuts"].as_bool() != Some(true) { return Vec::new() }
    curved(body, ex, unit(profile.build_direction)).1.clone()
}

const CATALOG_ENTRY: &str = include_str!("../../../katalog/eintraege/cnc/hinterschnitte_fraesen_hubs.json");
pub const RULE: &str = "undercut";

pub fn check(design: &Design, profile: &Profile) -> Value {
    let src = rule_source(CATALOG_ENTRY);
    let mut findings = Vec::new();
    if profile.cfg["check_undercuts"].as_bool() == Some(true) {
        let tool = unit(profile.build_direction);
        for (body, ex) in &design.bodies {
            let min_h = bottom(body, tool);
            for f in &ex.faces {
                let name = f["name"].as_str().unwrap_or_default();
                if of_hole(ex, name) { continue }
                let Some(n) = v(&f["plane_normal"]) else { continue };
                if dot(n, tool) >= -0.1 { continue }
                let Some(pt) = centroid_or_point(f) else { continue };
                if dot(pt, tool) > min_h + 0.1 {
                    let shown = if v(&f["centroid"]).is_some() { &f["centroid"] } else { &f["point"] };
                    findings.push(finding(json!({
                        "rule": RULE,
                        "status": "warn",
                        "location": {"point": pt, "face": name},
                        "message": format!("Possible undercut on face {name} (normal {}, centroid {}): downward surface is not directly accessible from above in 3-axis CNC milling (Hubs CNC guide)",
                                           py_str(&f["plane_normal"]), py_str(shown)),
                    }), &src));
                }
            }
            findings.extend(curved(body, ex, tool).0.iter().map(|f| finding(f.clone(), &src)));
        }
    }
    rule_result(findings)
}

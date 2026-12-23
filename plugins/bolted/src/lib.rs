// Bolted connection as one step (U4, #222): drills every part of a stack, seats screw, washers and nut from SolidCraft's own
// parts library and joins them. SolidCraft makes one plugin call one undo step and rolls it back when it fails, so every
// refusal below leaves the design as it was.
//
// SolidCraft owns the standard parts, the hole recesses and the seating (`parts.*`, `solid.hole`). This plugin adds what they
// leave to the user: which parts the axis meets, the order of the stack, the screw length for the whole stack, the thread
// engagement by material (the table of `mechvane check`, with its source) and a clash check at the end.
//
// It works on the bodies of the open design. The result does not follow a hole that is moved later (SolidCraft #1221).

wit_bindgen::generate!({ path: "../checks/wit", world: "command-plugin" });

use craft::plugin::commands;
use craft::plugin::types::{FieldFailure, PluginError};
use exports::craft::plugin::entry::Guest;
use serde_json::{Value, json};

mod geom;
mod material;
use geom::*;

type Res<T> = Result<T, PluginError>;

/// Largest gap between two parts of one stack (mm), as `inspect.hole_stacks` counts them as touching.
const TOUCHING: f64 = 0.05;
/// Material left under the drill point of a blind hole (mm).
const FLOOR: f64 = 1.0;
/// Clearance around a cap screw's head in its counterbore (mm per side and below): ISO 4762 M6 gives Ø 11 as DIN 974-1 row 1.
const HEAD_GAP: f64 = 0.5;
/// Material left under a sunk head (mm). Like FLOOR a limit of this plugin, no standard asks for it.
const UNDER_HEAD: f64 = 1.0;
/// Wall left between a new hole and the next edge or hole (mm); below it the call is refused.
const WALL: f64 = 0.5;
/// Edge distance in hole diameters below which the result warns, as `mechvane check` does (hole_edge_distance).
const EDGE: f64 = 1.5;
/// A clash below this volume (mm³) is contact noise.
const CLASH: f64 = 0.01;
/// Holes and picks one call may take: a hole and a picked face or edge cost a host call each, a sketch point two. SolidCraft allows a
/// plugin 256 calls; the rest is for the checks and the fasteners.
const MAX_HOLES: usize = 215;
/// Counterbore diameters for the bare cap head, DIN 974-1 row 1 (mechvane/hole_tables.py DIN_974_1, compared in gate.py).
const COUNTERBORE: [(&str, f64); 7] = [("M3", 6.5), ("M4", 8.0), ("M5", 10.0), ("M6", 11.0), ("M8", 15.0), ("M10", 18.0), ("M12", 20.0)];

struct Plugin;

pub(crate) fn invalid(field: &str, reason: impl ToString) -> PluginError {
    PluginError::InvalidInput(FieldFailure { field: field.into(), reason: reason.to_string() })
}

pub(crate) fn run(cmd: &str, args: Value) -> Res<Value> {
    let out = commands::run(cmd, &args.to_string())?;
    serde_json::from_str(&out).map_err(|e| invalid(cmd, e))
}

/// A length for a command: with its unit, because SolidCraft reads a bare number in the unit of the design (inch, cm).
fn mm(x: f64) -> Value { json!(format!("{} mm", round(x))) }

fn point(v: &Value) -> Option<V> {
    let a = v.as_array()?;
    (a.len() == 3).then_some(())?;
    Some([a[0].as_f64()?, a[1].as_f64()?, a[2].as_f64()?])
}

/// What the user asked for, checked.
struct Ask {
    size: String,
    blind: bool,
    countersunk: bool,
    recess: bool,
    fit: String,
    washer_head: bool,
    washer_nut: bool,
    count: usize,
    circle: f64,
    start_angle: f64,
    grade: Option<String>,
}

impl Ask {
    fn read(p: &Value) -> Res<Self> {
        let word = |k: &str, default: &str, known: &[&str]| -> Res<String> {
            let v = p[k].as_str().unwrap_or(default);
            if known.contains(&v) { Ok(v.to_string()) } else { Err(invalid(k, format!("`{v}` is none of {}", known.join(", ")))) }
        };
        let flag = |k: &str, default: bool| p[k].as_bool().unwrap_or(default);
        let blind = word("connection", "through", &["through", "blind"])? == "blind";
        let countersunk = word("head", "cap", &["cap", "countersunk"])? == "countersunk";
        let recess = flag("recess", true) && !countersunk;
        // a washer has no seat on a cone, and the counterbore is made for the bare head
        let washer_head = flag("washer_head", false);
        if washer_head && countersunk { return Err(invalid("washer_head", "a countersunk screw takes no washer under its head")) }
        if washer_head && recess {
            return Err(invalid("washer_head", "the counterbore is sized for the bare head; turn `recess` off for a washer under the head"));
        }
        let number = |k: &str, default: f64| if p[k].is_null() { Ok(default) } else { p[k].as_f64().ok_or_else(|| invalid(k, "must be a number")) };
        let count = number("count", 1.0)?;
        if !(1.0..=36.0).contains(&count) || count.fract() != 0.0 { return Err(invalid("count", "a whole number from 1 to 36")) }
        let count = count as usize;
        let circle = number("circle_diameter", 0.0)?;
        let grade = p["grade"].as_str().filter(|g| !g.is_empty()).map(str::to_string);
        if blind && matches!(grade.as_deref(), Some("10.9" | "12.9")) {
            return Err(invalid("grade", "the thread engagement table holds for screws up to 8.8; a stronger screw would strip the thread first. Use a through bolt or grade 8.8"));
        }
        if count > 1 && circle <= 0.0 { return Err(invalid("circle_diameter", "needed for more than one bolt: the diameter of the bolt circle around the pick")) }
        if circle < 0.0 { return Err(invalid("circle_diameter", "must not be negative")) }
        Ok(Ask {
            size: p["size"].as_str().unwrap_or("M6").to_string(),
            blind, countersunk, recess, washer_head,
            fit: word("fit", "normal", &["close", "normal", "loose"])?,
            washer_nut: flag("washer_nut", true) && !blind,
            count, circle,
            start_angle: number("start_angle", 0.0)?,
            grade,
        })
    }

    fn screw(&self) -> (&'static str, &'static str) {
        if self.countersunk { ("countersunk_socket_screw", "ISO 10642") } else { ("socket_head_cap_screw", "ISO 4762") }
    }
}

/// The sizes of one library family, looked up by designation, and its standard lengths.
struct Family { row: Value, lengths: Vec<f64> }

fn family(name: &str, size: &str) -> Res<Family> {
    let lib = run("parts.library", json!({"family": name}))?;
    let row = lib["sizes"].as_array().into_iter().flatten().find(|r| r["size"] == size).cloned()
        .ok_or_else(|| invalid("size", format!("SolidCraft's library has no {name} in {size}")))?;
    let lengths = lib["lengths"].as_array().into_iter().flatten().filter_map(Value::as_f64).collect();
    Ok(Family { row, lengths })
}

impl Family {
    fn mm(&self, key: &str) -> Res<f64> {
        self.row[key].as_f64().ok_or_else(|| invalid("size", format!("the parts library gives no `{key}` for {}", self.row["size"])))
    }
}

/// Outward normal of `body` at a point on its surface.
fn normal_at(body: &str, p: V) -> Res<Option<V>> {
    let r = run("inspect.classify_points", json!({"body": body, "points": [p]}))?;
    let r = &r["results"][0];
    Ok(if r["class"] == "on" { point(&r["normal"]).map(unit) } else { None })
}

struct Hit { body: String, t: f64, enters: bool, normal: V }

/// Every shown body each ray meets, nearest first, each with its first crossing.
fn rays(list: &[(V, V)]) -> Res<Vec<Vec<Hit>>> {
    let mut out = Vec::with_capacity(list.len());
    for part in list.chunks(1000) {
        let r = run("view.pick", json!({"rays": part.iter().map(|(o, d)| json!({"origin": o, "dir": d})).collect::<Vec<_>>(), "all": true}))?;
        for (hits, (_, dir)) in r["hits"].as_array().into_iter().flatten().zip(part) {
            out.push(hits.as_array().into_iter().flatten().filter_map(|h| {
                let normal = point(&h["normal"])?;
                Some(Hit { body: h["body"].as_str()?.to_string(), t: h["depth"].as_f64()?, enters: dot(normal, *dir) < 0.0, normal })
            }).collect());
        }
    }
    if out.len() == list.len() { Ok(out) } else { Err(invalid("at", "SolidCraft answered fewer rays than asked")) }
}

fn ray(origin: V, dir: V) -> Res<Vec<Hit>> { Ok(rays(&[(origin, dir)])?.pop().unwrap_or_default()) }

/// The body a placed copy shows: `Body1 (Lid:2)` and `Body1` are one body, a hole in either is a hole in both. A name the user
/// gave (`Lid (new)`, `Part (1)`) is no copy: the bracket of a copy ends in an occurrence, `Name:2`.
fn shared(body: &str) -> &str {
    let copy = |inner: &str| inner.rsplit_once(':').is_some_and(|(n, i)| !n.is_empty() && !i.is_empty() && i.bytes().all(|c| c.is_ascii_digit()));
    body.strip_suffix(')').and_then(|b| b.rsplit_once(" (")).filter(|(base, inner)| !base.is_empty() && copy(inner)).map_or(body, |(b, _)| b)
}

/// The picked place: a point on a flat face, the centre of a circular edge, or a sketch point; with the axis the edge or the
/// sketch gives (sign open).
fn picked(item: &Value, sketches: &mut Vec<(Value, Value)>) -> Res<(V, Option<V>)> {
    let bad = |why: &str| invalid("at", why);
    match item["type"].as_str().unwrap_or_default() {
        "face" => Ok((point(&item["point"]).ok_or_else(|| bad("the face pick has no point"))?, None)),
        "edge" => {
            let body = item["body"].as_str().ok_or_else(|| bad("the edge pick names no body"))?;
            let edges = run("model.edges", json!({"body": body}))?;
            let e = edges["edges"].as_array().into_iter().flatten().find(|e| e["index"] == item["index"])
                .ok_or_else(|| bad("no such edge"))?;
            let (a, m, b) = (point(&e["start"]), point(&e["mid"]), point(&e["end"]));
            let (Some(a), Some(m), Some(b)) = (a, m, b) else { return Err(bad("the edge has no end points")) };
            let r = dist(a, m) / 2.0;
            let len = e["length"].as_f64().unwrap_or(0.0);
            // a full circle closes on itself, its middle lies opposite its start
            if dist(a, b) > 1e-6 || (len - std::f64::consts::TAU * r).abs() > 1e-3 * len.max(1.0) {
                return Err(bad("pick a full circular edge (its centre is used), a flat face or a sketch point"));
            }
            Ok((scale(add(a, m), 0.5), None))
        }
        "external_sketch_point" | "sketch_point" => {
            // each sketch is read once, however many of its points are picked
            if !sketches.iter().any(|(id, _)| *id == item["sketch"]) {
                sketches.push((item["sketch"].clone(), run("sketch.inspect", json!({"sketch": item["sketch"]}))?));
            }
            let s = &sketches.iter().find(|(id, _)| *id == item["sketch"]).expect("just read").1;
            let p = s["points"].as_array().into_iter().flatten().find(|p| p["id"] == item["id"]).and_then(|p| point(&p["world"]))
                .ok_or_else(|| bad("no such sketch point"))?;
            let pl = &s["world_plane"];
            let n = point(&pl["x_dir"]).zip(point(&pl["y_dir"])).map(|(x, y)| unit(cross(x, y)));
            Ok((p, n))
        }
        t => Err(bad(&format!("`{t}` is no place for a bolt: pick a flat face, a circular edge or a sketch point"))),
    }
}

/// The outward normal of the material's surface at `p`: from the picked body, else from the body a sketch lies on.
fn outward(item: &Value, p: V, axis: Option<V>) -> Res<V> {
    if let Some(body) = item["body"].as_str() {
        return normal_at(body, p)?.ok_or_else(|| invalid("at", if item["type"] == "edge" {
            format!("the centre of this edge is open, there is no material to bolt in {body}; for bolts around it give `count` and `circle_diameter`")
        } else {
            format!("[{}] is not on the surface of {body}", show(p))
        }));
    }
    for n in axis.into_iter().flat_map(|n| [n, scale(n, -1.0)]) {
        for h in ray(add(p, n), scale(n, -1.0))? {
            if (h.t - 1.0).abs() < 1e-4 {
                if let Some(m) = normal_at(&h.body, p)? { return Ok(m) }
            }
        }
    }
    Err(invalid("at", format!("no part surface at [{}]", show(p))))
}

#[derive(Clone)]
struct Layer {
    body: String,
    top: f64,
    bottom: f64,
    /// Where the axis enters the same body again further down (the other leg of a channel), if it does.
    again: Option<f64>,
}

impl Layer { fn thick(&self) -> f64 { self.bottom - self.top } }

/// The parts that touch one another along each axis, from the picked face down; distances from the pick. Walks from face to face,
/// so what lies above the pick (the lid of a housing) or beyond a gap does not matter. All axes walk together (one call for all
/// their rays) and must meet the same parts at the same depths, so that one screw length fits all.
fn stack(axes: &[(V, V)]) -> Res<Vec<Layer>> {
    const STEP: f64 = 0.02; // how far beside a face a ray starts
    let all = |at: f64| rays(&axes.iter().map(|(p, d)| (add(*p, scale(*d, at)), *d)).collect::<Vec<_>>());
    let differs = |i: usize| invalid("at", format!("at [{}] the stack differs from the first one; bolt it in a call of its own", show(axes[i].0)));
    let mut out: Vec<Layer> = Vec::new();
    let mut at = 0.0;
    loop {
        let here = all(at - STEP)?;
        if out.is_empty() {
            // a ray that starts inside a body leaves it first: that body lies on the picked place
            if let Some(h) = here.iter().flatten().find(|h| !h.enters && h.t > 1e-6) {
                return Err(invalid("at", format!("{} covers the picked place; pick the outer face of the stack", h.body)));
            }
        }
        // the part whose face is here; those already passed do not count
        let next = |hits: &[Hit]| hits.iter().find(|h| h.enters && h.t - STEP <= TOUCHING && out.iter().all(|l| l.body != h.body)).map(|h| (h.body.clone(), at + h.t - STEP));
        let first = next(&here[0]);
        for (i, hits) in here.iter().enumerate().skip(1) {
            let same = match (&first, next(hits)) { (None, None) => true, (Some(a), Some(b)) => a.0 == b.0 && (a.1 - b.1).abs() < 0.01, _ => false };
            if !same { return Err(differs(i)) }
        }
        let Some((body, top)) = first else {
            if let Some(h) = here[0].iter().find(|h| !h.enters && out.iter().all(|l| l.body != h.body)) {
                return Err(invalid("at", format!("{} and {} overlap on the axis", out.last().map_or("", |l| &l.body), h.body)));
            }
            break
        };
        let far = |hits: &[Hit]| hits.iter().find(|h| h.body == body && !h.enters).map(|h| top + STEP + h.t);
        let inside = all(top + STEP)?;
        let bottom = far(&inside[0]).ok_or_else(|| invalid("at", format!("{body} has no far side on the axis (thinner than {STEP} mm, or no closed solid)")))?;
        if let Some(i) = inside.iter().position(|h| far(h).is_none_or(|b| (b - bottom).abs() >= 0.01)) { return Err(differs(i)) }
        if let Some(other) = inside.iter().flatten().find(|h| h.body != body && top + STEP + h.t < bottom - TOUCHING) {
            return Err(invalid("at", format!("{body} and {} overlap on the axis", other.body)));
        }
        if let Some(twin) = out.iter().find(|l| shared(&l.body) == shared(&body)) {
            return Err(invalid("at", format!("{} and {body} are copies of one part: each hole would appear in both. Make one of them independent first", twin.body)));
        }
        let again = all(bottom + STEP)?.iter().filter_map(|h| h.iter().find(|h| h.body == body && h.enters).map(|h| bottom + STEP + h.t)).min_by(f64::total_cmp);
        at = bottom;
        out.push(Layer { body, top, bottom, again });
    }
    Ok(out)
}

/// `n` directions around an axis.
fn around(dir: V, n: usize) -> Vec<V> {
    let x = perpendicular(dir);
    let y = cross(dir, x);
    (0..n).map(|i| { let a = std::f64::consts::TAU * i as f64 / n as f64; add(scale(x, a.cos()), scale(y, a.sin())) }).collect()
}

/// The face under a head, washer or nut of diameter `d`. Material above the face's plane is refused, and so is a face that holds
/// less than half of the rim (a round or sloping one); a rim that hangs over an edge or a rounding is a warning. `outside` is -1
/// where the outside lies against the bolt's direction (head), 1 where it lies along it (nut); `depth` is the distance from the pick.
fn seat_face(axes: &[(V, V)], depth: f64, outside: f64, d: f64, body: &str, what: &str, warnings: &mut Vec<String>) -> Res<()> {
    const STEP: f64 = 0.02;
    const N: usize = 16;
    let mut list = Vec::new();
    for (p, dir) in axes {
        let (c, into) = (add(*p, scale(*dir, depth)), scale(*dir, -outside));
        for side in around(*dir, N) { list.push((sub(add(c, scale(side, d / 2.0 * 0.98)), scale(into, STEP)), into)) }
    }
    let mut open = false;
    for (rim, at) in rays(&list)?.chunks(N).zip(list.chunks(N)) {
        let mut held = 0;
        for (hits, (_, into)) in rim.iter().zip(at) {
            match hits.iter().find(|h| h.body == body) {
                Some(h) if !h.enters || h.t < STEP - 0.01 => return Err(invalid("at", format!("material of {body} stands where the {what} (Ø {d:.1} mm) goes"))),
                Some(h) if h.t < STEP + 0.01 && dot(h.normal, *into) < -0.99999 => held += 1,
                _ => open = true, // lower down or not at all: an edge, a rounding, a round face
            }
        }
        if held * 2 < N { return Err(invalid("at", format!("the face of {body} under the {what} is not flat and square to the bolt, or too narrow for it"))) }
    }
    if open { warnings.push(format!("the {what} (Ø {d:.1} mm) is not supported all around on {body}")) }
    Ok(())
}

/// Depths from `a` to `b` for rays across the bolt: no more than 2 mm apart where few bolts leave the calls for it.
fn slices(a: f64, b: f64, axes: usize) -> Vec<f64> {
    let n = (((b - a) / 2.0).ceil() as usize).clamp(3, (60 / axes).clamp(3, 20));
    (0..n).map(|i| a + (b - a) * (i as f64 + 0.5) / n as f64).collect()
}

/// Rays from every axis outwards at the given depths, with what they meet.
fn across(axes: &[(V, V)], depths: &[f64], n: usize) -> Res<Vec<Vec<Hit>>> {
    let mut list = Vec::new();
    for (p, dir) in axes {
        for z in depths { for side in around(*dir, n) { list.push((add(*p, scale(*dir, *z)), side)) } }
    }
    rays(&list)
}

/// Smallest distance from the axes to the next wall of `body` between two depths, before drilling: its edge, or a hole beside.
fn edge_distance(axes: &[(V, V)], from: f64, to: f64, body: &str) -> Res<f64> {
    Ok(across(axes, &slices(from, to, axes.len()), 24)?.iter()
        .filter_map(|h| h.iter().find(|h| h.body == body && !h.enters).map(|h| h.t)).fold(f64::INFINITY, f64::min))
}

/// What stands in the room of the screw's head (a cylinder of diameter `d` from depth `from` to `to`; a cone narrows downwards).
/// `own` is the part the head sinks into: its own recess clears it. The clash check cannot tell a head in a wall from the thread
/// below it (SolidCraft calls the whole pair intended), nor may it be asked about the shank (see step 7).
fn head_room(axes: &[(V, V)], from: f64, to: f64, d: f64, cone: bool, own: Option<&str>) -> Res<()> {
    let depths = slices(from, to, axes.len());
    let hits = across(axes, &depths, 24)?;
    for (i, h) in hits.iter().enumerate() {
        let z = depths[i / 24 % depths.len()];
        let r = if cone { d / 2.0 * (to - z) / (to - from) } else { d / 2.0 } - 0.01;
        if let Some(h) = h.iter().find(|h| Some(h.body.as_str()) != own && h.enters && h.t < r) {
            return Err(invalid("at", format!("the screw's head (Ø {d:.1} mm) would run into {}, {:.1} mm from the axis", h.body, h.t)));
        }
    }
    if cone { return Ok(()) } // sunk into its part up to the face
    // along the axis as well, from just above the seat outwards: a roof over the head, a low rim beside it
    let mut list = Vec::new();
    for (p, dir) in axes {
        let c = add(*p, scale(*dir, to - 0.02));
        for (r, n) in [(0.0, 1), (d / 4.0, 8), (d / 2.0 - 0.01, 16)] {
            for side in around(*dir, n) { list.push((add(c, scale(side, r)), scale(*dir, -1.0))) }
        }
    }
    for hits in rays(&list)? {
        // leaving a body means the ray began inside it
        if let Some(h) = hits.iter().find(|h| Some(h.body.as_str()) != own && (!h.enters || h.t < to - from - 0.02)) {
            return Err(invalid("at", format!("the screw's head (Ø {d:.1} mm, {:.1} mm high) would run into {}", to - from, h.body)));
        }
    }
    Ok(())
}

/// Distance between the axes of two bolts over the given length.
fn apart(a: &(V, V), b: &(V, V), length: f64) -> f64 {
    let n = 64;
    let at = |(p, d): &(V, V), i: usize| add(*p, scale(*d, length * i as f64 / n as f64));
    // sampled on one axis, exact on the other
    (0..=n).map(|i| { let q = at(a, i); let t = dot(sub(q, b.0), b.1).clamp(0.0, length); dist(q, add(b.0, scale(b.1, t))) }).fold(f64::INFINITY, f64::min)
}

/// Distance from `c` to the wall around it, along `side`: the radius of the hole there.
fn wall(c: V, side: V, body: &str) -> Res<f64> {
    ray(c, side)?.into_iter().find(|h| h.body == body).map(|h| h.t)
        .ok_or_else(|| invalid("at", format!("no wall around the new hole in {body}")))
}

fn insert(family: &str, ask: &Ask, at: &[V], name: String, extra: Value) -> Res<Value> {
    let mut args = json!({"family": family, "size": ask.size, "at": at, "name": name});
    if let Some(g) = &ask.grade { args["grade"] = json!(g) }
    for (k, v) in extra.as_object().into_iter().flatten() { args[k] = v.clone() }
    run("parts.fastener", args)
}

fn occurrences(r: &Value) -> Vec<i64> { r["occurrences"].as_array().into_iter().flatten().filter_map(Value::as_i64).collect() }

fn bolt(params: &Value) -> Res<Value> {
    let ask = Ask::read(params)?;
    let picks = params["at"].as_array().filter(|a| !a.is_empty()).ok_or_else(|| invalid("at", "pick where the bolt goes"))?;
    let pick_calls: usize = picks.iter().map(|p| if p["sketch"].is_null() { 1 } else { 2 }).sum();
    if picks.len() * 2 + pick_calls > MAX_HOLES { return Err(invalid("at", format!("{} picks are too many for one call; split them", picks.len()))) }
    if ask.count > 1 && picks.len() > 1 { return Err(invalid("at", "a bolt circle takes one pick, its centre")) }

    // 1. the axes
    let mut axes: Vec<(V, V)> = Vec::new(); // (point on the outer face, direction into the material)
    let mut sketches = Vec::new();
    for item in picks {
        let (c, axis) = picked(item, &mut sketches)?;
        if ask.circle > 0.0 {
            // the circle lies in the picked face; the centre itself may be open (the bore of a flange)
            let n = match item["type"].as_str() {
                Some("edge") => normal_of_rim(item, c)?,
                _ => outward(item, c, axis)?,
            };
            let x = perpendicular(n);
            for i in 0..ask.count {
                let a = (ask.start_angle + 360.0 * i as f64 / ask.count as f64).to_radians();
                let r = ask.circle / 2.0;
                axes.push((add(c, add(scale(x, r * a.cos()), scale(cross(n, x), r * a.sin()))), scale(n, -1.0)));
            }
        } else {
            axes.push((c, scale(outward(item, c, axis)?, -1.0)));
        }
    }

    if axes.len() * 2 + pick_calls > MAX_HOLES { return Err(invalid("at", format!("{} bolts are too many for one call; split them", axes.len()))) }

    // 2. the stack: the same parts at every axis, so that one screw length fits all
    let layers = stack(&axes)?;
    if layers.len() < 2 {
        return Err(invalid("at", format!("a bolted connection needs two parts that touch; the axis meets {} (hidden parts do not count, nor do parts already drilled there)",
            layers.first().map_or("none".to_string(), |l| format!("only {}", l.body)))));
    }
    if layers.len() * axes.len() + pick_calls > MAX_HOLES { return Err(invalid("count", format!("{} bolts through {} parts are too many for one call; split them", axes.len(), layers.len()))) }
    let last = &layers[layers.len() - 1];
    let total = last.bottom;

    // 3. the screw length
    let (screw_family, head_norm) = ask.screw();
    let screw = family(screw_family, &ask.size)?;
    let (d, pitch, head_h) = (screw.mm("d")?, screw.mm("pitch")?, screw.mm("head_height")?);
    let washer = if ask.washer_head || ask.washer_nut { Some(family("washer", &ask.size)?) } else { None };
    let washer_h = washer.as_ref().map_or(Ok(0.0), |w| w.mm("thickness"))?;
    // where the head sits, from the outer face: a countersunk screw is measured from the face itself
    let recess = if ask.recess { head_h + HEAD_GAP } else { 0.0 };
    let seat = recess - if ask.washer_head { washer_h } else { 0.0 };
    if ask.recess && recess >= layers[0].thick() - 1e-6 {
        return Err(invalid("recess", format!("the head recess is {recess:.1} mm deep, {} is only {:.1} mm thick; turn `recess` off", layers[0].body, layers[0].thick())));
    }
    if ask.recess && layers[0].thick() - recess < UNDER_HEAD - 1e-9 {
        return Err(invalid("recess", format!("only {:.1} mm of {} would be left under the sunk head ({recess:.1} mm deep), at least {UNDER_HEAD} mm must stay; turn `recess` off", layers[0].thick() - recess, layers[0].body)));
    }
    if ask.countersunk && head_h >= layers[0].thick() - 1e-6 {
        return Err(invalid("head", format!("the countersunk head is {head_h:.1} mm high, {} is only {:.1} mm thick", layers[0].body, layers[0].thick())));
    }
    // the library lists one row of lengths for every size; the standards end near 10 d (ISO 4762: M3 at 30, M6 at 60, M12 at 120)
    let pick_length = |min: f64| screw.lengths.iter().copied().filter(|l| *l >= min - 1e-9 && *l <= 10.0 * d + 1e-9).min_by(f64::total_cmp)
        .ok_or_else(|| invalid("size", format!("the stack needs a screw of {min:.1} mm, {head_norm} {} ends at {:.0} mm; use a larger size", ask.size, 10.0 * d)));
    let mut report = json!({});
    let mut warnings: Vec<String> = Vec::new();
    let (length, blind) = if ask.blind {
        let m = material::engagement(params["material"].as_str(), &last.body)?;
        let need = m.factor * d;
        let grip = last.top - seat;
        let length = pick_length(grip + need)?;
        let engaged = length - grip;
        // the screw must not bottom out (two pitches), the tap needs its overhang (DIN 76-1, e1), the drill its point (118°)
        let thread = engaged + 2.0 * pitch;
        let drill = thread + material::overhang(&ask.size)?;
        let tip = (d - pitch) / 2.0 / 59f64.to_radians().tan();
        if drill + tip + FLOOR > last.thick() + 1e-9 {
            return Err(invalid("connection", format!(
                "{} is {:.1} mm thick, a blind {} hole needs {:.1} mm (engagement {:.1} mm = {} × d in {}, screw {} mm, thread overhang, drill point and {FLOOR} mm floor); use a through bolt or a smaller size",
                last.body, last.thick(), ask.size, drill + tip + FLOOR, need, m.factor, m.name, length)));
        }
        report["engagement"] = json!({"mm": round(engaged), "required_mm": round(need), "factor": m.factor, "material": m.name,
                                      "verified": m.verified, "source": m.source});
        (length, Some((thread, drill)))
    } else {
        let nut = family("hex_nut", &ask.size)?;
        let min = total - seat + if ask.washer_nut { washer_h } else { 0.0 } + nut.mm("height")? + 2.0 * pitch;
        (pick_length(min)?, None)
    };

    // 4. the surroundings, while the parts are still whole: what the head and nut sit on, and what is left beside the holes
    let nut_d = if ask.blind { 0.0 } else { family("hex_nut", &ask.size)?.mm("across_flats")? / 30f64.to_radians().cos() };
    let washer_d = washer.as_ref().map_or(Ok(0.0), |w| w.mm("outer"))?;
    let head_d = if ask.washer_head { washer_d } else { screw.mm("head_diameter")? };
    let counterbore = COUNTERBORE.iter().find(|(s, _)| *s == ask.size).map_or(head_d + 2.0 * HEAD_GAP, |c| c.1);
    if ask.recess {
        if edge_distance(&axes, 0.0, recess, &layers[0].body)? < counterbore / 2.0 { warnings.push(format!("the head recess (Ø {counterbore} mm) is open to the side of {}", layers[0].body)) }
    } else {
        seat_face(&axes, 0.0, -1.0, head_d, &layers[0].body, if ask.washer_head { "washer" } else { "head" }, &mut warnings)?;
    }
    if !ask.blind {
        let (d, what) = if ask.washer_nut { (washer_d, "washer") } else { (nut_d, "nut") };
        seat_face(&axes, total, 1.0, d, &last.body, what, &mut warnings)?;
    }
    // a washer under the head is checked as a body in step 7
    let screw_head = screw.mm("head_diameter")?;
    if ask.countersunk { head_room(&axes, 0.0, head_h, screw_head, true, Some(&layers[0].body))? }
    else { head_room(&axes, seat - head_h, seat, screw_head, false, ask.recess.then_some(layers[0].body.as_str()))? }
    let widest = head_d.max(nut_d).max(if ask.washer_nut { washer_d } else { 0.0 }).max(if ask.recess { counterbore } else { 0.0 });
    for (i, (p, _)) in axes.iter().enumerate() {
        if let Some((q, _)) = axes[..i].iter().find(|(q, _)| dist(*p, *q) < widest) {
            return Err(invalid("at", format!("two bolts {:.1} mm apart at [{}] would run into each other, {} needs {widest:.1} mm", dist(*p, *q), show(*p), ask.size)));
        }
    }
    let bore_d = 1.1 * d; // ISO 273 medium lies between 1.08 d and 1.13 d
    for (i, a) in axes.iter().enumerate() {
        if let Some(b) = axes[..i].iter().find(|b| dot(a.1, b.1) < 0.9999 && apart(a, b, seat + length) < bore_d + WALL) {
            return Err(invalid("at", format!("the bolts at [{}] and [{}] would cross inside the parts", show(b.0), show(a.0))));
        }
    }
    for (k, l) in layers.iter().enumerate() {
        // a blind hole only reaches as deep as it is drilled
        let to = match blind { Some((_, drill)) if k + 1 == layers.len() => l.top + drill, _ => l.bottom };
        let e = edge_distance(&axes, l.top, to, &l.body)?;
        if e < bore_d / 2.0 + WALL { return Err(invalid("at", format!("the hole in {} would leave less than {WALL} mm beside it (next edge or hole {e:.1} mm from the axis)", l.body))) }
        if e < EDGE * bore_d { warnings.push(format!("edge distance {e:.1} mm in {} is below {EDGE} × hole Ø {bore_d:.1} mm", l.body)) }
    }
    if !ask.blind {
        // the screw's tip beyond the nut: the other leg of a channel, a rib of the last part
        let tip = seat + length;
        let list: Vec<(V, V)> = axes.iter().flat_map(|(p, dir)| {
            let c = add(*p, scale(*dir, total + 0.02));
            around(*dir, 8).into_iter().map(move |s| (add(c, scale(s, d / 2.0)), *dir)).chain([(c, *dir)])
        }).collect();
        for hits in rays(&list)? {
            if let Some(h) = hits.iter().find(|h| total + 0.02 + h.t < tip) {
                return Err(invalid("at", format!("the screw ({length} mm) would run into {} {:.1} mm behind the stack", h.body, h.t + 0.02)));
            }
        }
    }
    let before = world_bodies()?;
    for l in &layers {
        let n = before.iter().filter(|b| shared(b) == shared(&l.body)).count();
        if n > 1 { warnings.push(format!("{} is placed {n} times: the holes appear in every copy", shared(&l.body))) }
    }

    // 5. the holes, from the outer face down
    let label = params["name"].as_str().filter(|n| !n.is_empty()).map_or(format!("Bolt {}", ask.size), str::to_string);
    let mut holes = Vec::new();
    for (i, (p, dir)) in axes.iter().enumerate() {
        for (k, l) in layers.iter().enumerate() {
            let name = if axes.len() > 1 { format!("{label} {} hole {}", i + 1, k + 1) } else { format!("{label} hole {}", k + 1) };
            let mut h = json!({"position": add(*p, scale(*dir, l.top)), "direction": dir, "targets": [l.body], "name": name});
            match blind.filter(|_| k + 1 == layers.len()) {
                Some((thread, drill)) => {
                    h["thread"] = json!(ask.size);
                    h["type"] = json!("drilled");
                    h["tip_angle"] = json!("118 deg");
                    h["depth"] = mm(drill);
                    h["thread_depth"] = mm(thread);
                }
                None => {
                    h["clearance"] = json!(ask.size);
                    h["fit"] = json!(ask.fit);
                    // through all, except where the hole would go on into the body's other leg
                    if let Some(again) = l.again { h["depth"] = mm(l.thick() + ((again - l.bottom) / 2.0).min(1.0)) }
                    if k == 0 && (ask.recess || ask.countersunk) {
                        h["head"] = json!(head_norm);
                        h["head_gap"] = mm(if ask.countersunk { 0.0 } else { HEAD_GAP });
                        if ask.recess { h["cb_diameter"] = mm(counterbore) }
                    }
                }
            }
            let r = run("solid.hole", h)?;
            // a hole that changed another number of bodies than its own missed the part or cut a neighbour
            if r["changed_bodies"] != json!([shared(&l.body)]) {
                return Err(invalid("at", format!("the hole in {} changed {}", l.body, r["changed_bodies"])));
            }
            holes.push(json!(name));
        }
    }

    // 6. the fasteners, each seated on the rim of what lies under it
    let side = perpendicular(axes[0].1);
    let rims = |depth: f64, radius: f64| -> Vec<V> {
        axes.iter().map(|(p, dir)| add(add(*p, scale(*dir, depth)), scale(perpendicular(*dir), radius))).collect()
    };
    let mid = |depth: f64| add(axes[0].0, scale(axes[0].1, depth));
    let mut parts = Vec::new();
    let mut add_part = |r: Value| { parts.push(json!({"name": r["name"], "count": occurrences(&r).len()})); warnings.extend(r["warnings"].as_array().into_iter().flatten().filter_map(Value::as_str).map(str::to_string)) };
    let bore = wall(mid((layers[0].bottom + recess.max(if ask.countersunk { head_h } else { 0.0 })) / 2.0), side, &layers[0].body)?;
    if ask.washer_head {
        add_part(insert("washer", &ask, &rims(0.0, bore), format!("{label} head washer"), json!({}))?);
    }
    let screw_at = match (&washer, ask.countersunk) {
        (Some(w), _) if ask.washer_head => rims(seat, w.mm("inner")? / 2.0),
        (_, true) => rims(head_h / 2.0, wall(mid(head_h / 2.0), side, &layers[0].body)?), // on the cone: seats on the axis
        _ => rims(recess, bore),
    };
    let so_far = world_bodies()?;
    let placed = insert(screw_family, &ask, &screw_at, format!("{label} {head_norm} {}x{length}", ask.size), json!({"length": length}))?;
    add_part(placed);
    let screw_bodies: Vec<String> = world_bodies()?.into_iter().filter(|b| !so_far.contains(b)).collect();
    if !ask.blind {
        let exit_bore = wall(mid((last.top + last.bottom) / 2.0), side, &last.body)?;
        let nut_at = match (&washer, ask.washer_nut) {
            (Some(w), true) => {
                add_part(insert("washer", &ask, &rims(total, exit_bore), format!("{label} nut washer"), json!({}))?);
                rims(total + washer_h, w.mm("inner")? / 2.0)
            }
            _ => rims(total, exit_bore),
        };
        add_part(insert("hex_nut", &ask, &nut_at, format!("{label} nut"), json!({}))?);
    }

    // 7. nothing of ours may cut into anything else. Among themselves the fasteners sit where SolidCraft seats them (gate.py checks
    // that). A shank in its clearance hole is left out as well: the hole is ours, and the check takes over a second for each such
    // pair (0.68: 60 s for 36 bolts, 8 s without them); what the tip meets behind the stack is checked above.
    let ours: Vec<String> = world_bodies()?.into_iter().filter(|b| !before.contains(b)).collect();
    let clear = if ask.blind { &layers[1..layers.len() - 1] } else { &layers[1..] };
    // left out by name and only where every screw is one of ours: in a subassembly placed twice each screw appears again, in the
    // other copy, where nothing is drilled for it
    let skip: Vec<Value> = if screw_bodies.len() == axes.len() {
        screw_bodies.iter().flat_map(|o| clear.iter().map(move |l| json!([o, l.body]))).collect()
    } else { Vec::new() };
    let clash = run("inspect.interference", json!({"bodies": ours, "against": before, "exclude_pairs": skip}))?;
    if clash["budget_exceeded"] == true || clash["truncated"] == true {
        return Err(invalid("at", "the clash check did not finish on this design"));
    }
    for c in clash["interferences"].as_array().into_iter().flatten() {
        let v = c["volume_mm3"].as_f64().unwrap_or(0.0);
        // a thread in its hole is meant to
        if v > CLASH && !c["intent"].as_str().unwrap_or("").starts_with("intended") {
            return Err(invalid("at", format!("{} and {} would overlap by {v:.1} mm³; nothing was built", part(&c["a_part"], &c["a"]), part(&c["b_part"], &c["b"]))));
        }
    }
    let unchecked = clash["unchecked"].as_array().map_or(0, Vec::len);
    if unchecked > 0 { warnings.push(format!("{unchecked} pairs could not be checked for clashes (mesh bodies)")) }

    report["size"] = json!(ask.size);
    report["connection"] = json!(if ask.blind { "blind" } else { "through" });
    report["screw"] = json!(format!("{head_norm} {}x{length}", ask.size));
    report["screw_length_mm"] = json!(length);
    report["grip_mm"] = json!(round(if ask.blind { last.top } else { total } - recess));
    report["bolts"] = json!(axes.len());
    report["stack"] = json!(layers.iter().map(|l| json!({"body": l.body, "thickness_mm": round(l.thick())})).collect::<Vec<_>>());
    report["parts"] = json!(parts);
    report["holes"] = json!(holes);
    if !warnings.is_empty() { report["warnings"] = json!(warnings) }
    if let Some((thread, drill)) = blind { report["blind_hole"] = json!({"thread_depth_mm": round(thread), "drill_depth_mm": round(drill)}) }
    Ok(report)
}

/// Names of all bodies as placed in the design.
fn world_bodies() -> Res<Vec<String>> {
    Ok(run("inspect.measure", json!({}))?["bodies"].as_array().into_iter().flatten().filter_map(|b| b["name"].as_str()).map(str::to_string).collect())
}

fn part(p: &Value, body: &Value) -> String {
    p["component"].as_str().filter(|s| !s.is_empty()).or(body.as_str()).unwrap_or("a part").to_string()
}

/// The outward normal of the flat face beside a circular rim. The rim's centre and two of its points lie on one line, so a face
/// that holds them may still stand across the rim (a slot through the centre): a quarter turn further the rim must be there too.
fn normal_of_rim(item: &Value, c: V) -> Res<V> {
    let body = item["body"].as_str().unwrap_or_default();
    let edges = run("model.edges", json!({"body": body}))?;
    let rim = edges["edges"].as_array().into_iter().flatten().find(|e| e["index"] == item["index"]).and_then(|e| point(&e["start"]))
        .ok_or_else(|| invalid("at", "no such edge"))?;
    let faces = run("model.faces", json!({"body": body}))?;
    for f in faces["faces"].as_array().into_iter().flatten() {
        let (Some(n), Some(q)) = (point(&f["plane_normal"]), point(&f["point"])) else { continue };
        let n = unit(n);
        if dot(sub(q, c), n).abs() > 1e-3 || dot(sub(q, rim), n).abs() > 1e-3 { continue }
        if normal_at(body, add(c, cross(n, sub(rim, c))))?.is_some() { return Ok(n) }
    }
    Err(invalid("at", "the circular edge borders no flat face"))
}

impl Guest for Plugin {
    fn execute(entry: String, params: String) -> Result<String, PluginError> {
        let params: Value = serde_json::from_str(&params).map_err(|e| invalid("params", e))?;
        match entry.as_str() {
            "bolted-connection" => Ok(bolt(&params)?.to_string()),
            _ => Err(invalid("entry", format!("no entry `{entry}`"))),
        }
    }
}

export!(Plugin);

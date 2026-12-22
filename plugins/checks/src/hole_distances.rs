// The distances every hole has to the part's walls: the shared part of design_rules.py `_check_body` rule 1 (hole edge
// distance) and the wall thickness to the edge that follows it in the same loop (rule `min_wall_thickness`).

use crate::common::*;
use serde_json::{Value, json};

/// Axial range along `axis` of the edges bordering `faces`, else centre ± length/2.
pub fn axial_range(edges: &[Value], faces: &[String], axis: V, center: V, length: f64) -> (f64, f64) {
    let mut lo = f64::INFINITY;
    let mut hi = f64::NEG_INFINITY;
    for e in edges {
        let en = e["name"].as_str().unwrap_or("");
        if !faces.iter().any(|f| edge_touches(en, f)) { continue }
        for p in [v(&e["start"]), v(&e["end"])].into_iter().flatten() {
            let t = dot(p, axis);
            lo = lo.min(t);
            hi = hi.max(t);
        }
    }
    if lo.is_finite() { (lo, hi) } else { let c = dot(center, axis); (c - length / 2.0, c + length / 2.0) }
}

/// design_rules._longest_run: how much of a hole one lug holds where it crosses separate lugs, None if it is in one piece. Pieces
/// with material beside the gap on two opposite sides (a channel crossing the hole, not the web of a fork) belong together, without
/// the gap.
pub fn longest_run(body: &Value, h: &Hole, edges: &[Value], span: Option<(f64, f64)>) -> Option<f64> {
    let axis = h.axis;
    let mut ranges: Vec<(f64, f64)> = Vec::new();
    for f in &h.faces {
        let ts: Vec<f64> = edge_points(edges, f).iter().map(|p| dot(*p, axis)).collect();
        if ts.is_empty() { return None }
        ranges.push((ts.iter().copied().fold(f64::INFINITY, f64::min), ts.iter().copied().fold(f64::NEG_INFINITY, f64::max)));
    }
    ranges.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let mut runs: Vec<(f64, f64)> = Vec::new();
    for (lo, hi) in ranges {
        match runs.last_mut() {
            Some(last) if lo <= last.1 + 0.05 => last.1 = last.1.max(hi),
            _ => runs.push((lo, hi)),
        }
    }
    if runs.len() < 2 { return None }
    let u = unit(cross(axis, if axis[0].abs() < 0.9 { [1.0, 0.0, 0.0] } else { [0.0, 1.0, 0.0] }));
    let w = cross(axis, u);
    let base = sub(h.center, scale(axis, dot(h.center, axis)));
    // in the middle of each gap, eight points around the hole at one, two and three diameters off its axis
    let probes: Vec<V> = runs.windows(2).flat_map(|p| {
        let mid = add(base, scale(axis, (p[0].1 + p[1].0) / 2.0));
        (0..24).map(move |k| {
            let (off, a) = ((k / 8 + 1) as f64 * h.diameter(), (k % 8) as f64 * std::f64::consts::FRAC_PI_4);
            add(mid, add(scale(u, off * a.cos()), scale(w, off * a.sin())))
        })
    }).collect();
    let inside: Vec<bool> = run("inspect.classify_points", json!({"body": body["name"], "points": probes})).ok()
        .and_then(|r| r["results"].as_array().map(|a| a.iter().map(|x| x["class"] == "inside").collect())).unwrap_or_default();
    let length = |&(lo, hi): &(f64, f64)| match span {
        Some((a, b)) => hi.min(a.max(b)) - lo.max(a.min(b)),
        None => hi - lo,
    }.max(0.0);
    let mut held = vec![length(&runs[0])];
    for (i, r) in runs[1..].iter().enumerate() {
        let at = |k: usize| inside.get(24 * i + k).copied().unwrap_or(false);
        if (0..3).any(|m| (0..4).any(|k| at(8 * m + k) && at(8 * m + k + 4))) { *held.last_mut()? += length(r) } else { held.push(length(r)) }
    }
    Some(held.into_iter().fold(0.0, f64::max))
}

pub fn edge_points(edges: &[Value], face: &str) -> Vec<V> {
    edges.iter().filter(|e| edge_touches(e["name"].as_str().unwrap_or(""), face))
        .flat_map(|e| [v(&e["start"]), v(&e["end"])]).flatten().collect()
}


/// What the loop finds for one hole or open round.
pub struct Distances {
    /// axial range of the hole along its axis (`h["t_range"]`)
    pub t_range: (f64, f64),
    /// None: an open round with no wall in reach of the check (Python `continue`s the hole)
    pub dist: Option<Dist>,
}

pub struct Dist {
    pub nearest: String,
    /// infinite in a tube or bush without a flat face beside the hole: only its wall counts
    pub edge_dist: f64,
    /// wall thickness to the edge: the distance minus the radius, narrowed by hollow cylinders (domes)
    pub w_edge: f64,
    #[allow(dead_code)] pub w_face: String,
}

/// The loop over `holes + open_rounds`, in that order, one entry per hole.
pub fn distances(body: &Value, ex: &Extracted) -> Vec<Distances> {
    let Extracted { faces, edges, holes, open_rounds, ext, .. } = ex;
    let (bmin, bmax) = (v(&body["bbox"]["min"]).unwrap_or_default(), v(&body["bbox"]["max"]).unwrap_or_default());
    let side_faces: Vec<&Value> = faces.iter().filter(|f| v(&f["plane_normal"]).is_some()).collect();
    let mut out = Vec::new();
    for h in holes.iter().chain(open_rounds.iter()) {
        let (c, r, axis) = (h.center, h.radius, h.axis);
        let closed = h.closed_side;
        let towards_wall = |dir: V| closed.is_none_or(|cs| dot(dir, cs) > 0.1);
        let (th_min, th_max) = axial_range(&edges, &h.faces, axis, c, h.length);

        let mut dist_faces: Vec<(f64, String)> = Vec::new();
        let mut corners: Vec<(V, String)> = Vec::new(); // edges beside the hole: vector from the hole across its axis, face
        for sf in &side_faces {
            let Some(n) = v(&sf["plane_normal"]) else { continue };
            if dot(n, axis).abs() >= 0.1 { continue }
            let Some(p) = v(&sf["point"]) else { continue };
            let signed = dot(sub(p, c), n);
            // the face must look away from the hole, not into it as an inner step or pocket does
            if signed < -1e-4 || !towards_wall(n) { continue }
            let sname = sf["name"].as_str().unwrap_or_default();
            let sp = edge_points(&edges, sname);
            if !sp.is_empty() {
                let ts_min = sp.iter().map(|p| dot(*p, axis)).fold(f64::INFINITY, f64::min);
                let ts_max = sp.iter().map(|p| dot(*p, axis)).fold(f64::NEG_INFINITY, f64::max);
                if ts_max.min(th_max) - ts_min.max(th_min) < 1e-3 { continue } // no overlap along the axis
                let u = unit(cross(axis, n));
                let uh = dot(c, u);
                let us_min = sp.iter().map(|p| dot(*p, u)).fold(f64::INFINITY, f64::min);
                let us_max = sp.iter().map(|p| dot(*p, u)).fold(f64::NEG_INFINITY, f64::max);
                if uh < us_min - r - 1e-4 || uh > us_max + r + 1e-4 { // beside the hole: the face's nearest edge counts
                    let aside = if uh < us_min { us_min - uh } else { us_max - uh };
                    corners.push((add(scale(n, signed), scale(u, aside)), sname.to_string()));
                    continue
                }
            }
            dist_faces.push((signed.abs(), sname.to_string()));
        }

        let mut around: f64 = 0.0; // the widest outer cylinder on the same axis: a tube, a bush, a boss
        let mut own_round = false; // such a round, also where it does not go all the way round (a boss in a corner, a lug)
        // non-coaxial external cylinder walls (bosses, fillet and shell rounds)
        for ec in ext.iter() {
            if !parallel(axis, ec.axis, 1e-3) { continue }
            let d_axes = dist_to_line(c, ec.origin, ec.axis);
            if d_axes < 0.05 { // coaxial: a wall thickness matter, not an edge distance
                let (te_min, te_max) = axial_range(&edges, &ec.faces, axis, ec.center, ec.length);
                // not a pin standing in the hole
                if ec.radius > r + 1e-4 && te_max.min(th_max) - te_min.max(th_min) >= 1e-3 {
                    own_round = true;
                    if ec.arcs.is_none() { around = around.max(ec.radius) }
                }
                continue;
            }
            let facing = arcs_face(&ec.arcs, c, ec.origin, ec.axis);
            let to = sub(ec.center, c);
            if facing && !towards_wall(unit(sub(to, scale(axis, dot(to, axis))))) { continue }
            let (te_min, te_max) = axial_range(&edges, &ec.faces, axis, ec.center, ec.length);
            if te_max.min(th_max) - te_min.max(th_min) < 1e-3 { continue }
            if !facing { // the round looks away from the hole: its ends count
                for p in ec.faces.iter().flat_map(|f| edge_points(edges, f)) {
                    let to = sub(p, c);
                    corners.push((sub(to, scale(axis, dot(to, axis))), ec.faces[0].clone()));
                }
                continue
            }
            let dist = if d_axes + r <= ec.radius + 1e-4 { ec.radius - d_axes } else { d_axes - ec.radius };
            dist_faces.push((dist, ec.faces[0].clone()));
        }

        // a hole in a boss or lug is judged by its round and the flat faces; where that round meets a wall is no edge beside it
        for (p, name) in corners {
            if !own_round && norm(p) > r + 1e-3 && towards_wall(unit(p)) { dist_faces.push((norm(p), name)) }
        }

        // bounding box, only across the axis
        let mut d_box = f64::INFINITY;
        for i in 0..3 {
            if axis[i].abs() >= 0.5 { continue }
            let mut e = [0.0; 3];
            e[i] = 1.0;
            let mut sides = f64::INFINITY;
            if towards_wall(scale(e, -1.0)) { sides = sides.min((c[i] - bmin[i]).abs()) }
            if towards_wall(e) { sides = sides.min((c[i] - bmax[i]).abs()) }
            d_box = d_box.min(sides);
        }

        // a tube, bush or boss: the bounding box touches the round itself or, across a tilted axis, means nothing. The round is no
        // edge a screw could break out to, only its wall counts; flat faces count as ever
        let tilted = axis.iter().fold(0.0_f64, |m, x| m.max(x.abs())) < 0.9999;
        let tube = around > 0.0 && (d_box <= around + 1e-3 || tilted);
        if tube { d_box = around }
        let face_dist = dist_faces.iter().fold(f64::INFINITY, |m, x| m.min(x.0));

        // Python's min() keeps the first of equal distances
        let (min_dist, nearest) = match dist_faces.iter().fold(None::<&(f64, String)>, |best, x| match best {
            Some(b) if b.0 <= x.0 => Some(b),
            _ => Some(x),
        }) {
            Some((dist, f)) => (dist.min(d_box), f.clone()),
            None => (d_box, "bbox".to_string()),
        };
        if min_dist.is_infinite() { out.push(Distances { t_range: (th_min, th_max), dist: None }); continue }

        // wall thickness to the edge, narrowed by hollow cylinders (a dome: outer radius minus the hole radius)
        let mut w_edge = (min_dist - r).max(0.0);
        let mut w_face = nearest.clone();
        for ec in ext.iter() {
            if !parallel(axis, ec.axis, 1e-3) { continue }
            let d_axes = dist_to_line(c, ec.origin, ec.axis);
            let (te_min, te_max) = axial_range(&edges, &ec.faces, axis, ec.center, ec.length);
            if te_max.min(th_max) - te_min.max(th_min) < 1e-3 { continue }
            if d_axes >= 0.05 {
                if !arcs_face(&ec.arcs, c, ec.origin, ec.axis) { continue }
                let to = sub(ec.center, c);
                if !towards_wall(unit(sub(to, scale(axis, dot(to, axis))))) { continue }
            }
            if d_axes < 0.05 && ec.radius <= r + 1e-4 { continue } // a pin standing in the hole
            let w_cyl = if d_axes < 0.05 { (ec.radius - r).max(0.0) }
                else if d_axes + r <= ec.radius + 1e-4 { (ec.radius - d_axes - r).max(0.0) }
                else { (d_axes - ec.radius - r).max(0.0) };
            if w_cyl < w_edge { w_edge = w_cyl; w_face = ec.faces[0].clone(); }
        }
        out.push(Distances { t_range: (th_min, th_max), dist: Some(Dist { edge_dist: if tube { face_dist } else { min_dist }, nearest, w_edge, w_face }) });
    }
    out
}

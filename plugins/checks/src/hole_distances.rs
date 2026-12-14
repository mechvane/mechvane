// The distances every hole has to the part's walls: the shared part of design_rules.py `_check_body` rule 1 (hole edge
// distance) and the wall thickness to the edge that follows it in the same loop (rule `min_wall_thickness`).

use crate::common::*;
use serde_json::Value;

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
    pub min_dist: f64,
    pub nearest: String,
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
                if uh < us_min - r - 1e-4 || uh > us_max + r + 1e-4 { continue } // does not cover the hole
            }
            dist_faces.push((signed.abs(), sname.to_string()));
        }

        // non-coaxial external cylinder walls (bosses, fillet and shell rounds)
        for ec in ext.iter() {
            if !parallel(axis, ec.axis, 1e-3) { continue }
            let d_axes = dist_to_line(c, ec.origin, ec.axis);
            if d_axes < 0.05 { continue } // coaxial: a wall thickness matter, not an edge distance
            let to = sub(ec.center, c);
            if !towards_wall(unit(sub(to, scale(axis, dot(to, axis))))) { continue }
            let (te_min, te_max) = axial_range(&edges, &ec.faces, axis, ec.center, ec.length);
            if te_max.min(th_max) - te_min.max(th_min) < 1e-3 { continue }
            let dist = if d_axes + r <= ec.radius + 1e-4 { ec.radius - d_axes } else { d_axes - ec.radius };
            dist_faces.push((dist, ec.faces[0].clone()));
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
                let to = sub(ec.center, c);
                if !towards_wall(unit(sub(to, scale(axis, dot(to, axis))))) { continue }
            }
            let w_cyl = if d_axes < 0.05 { (ec.radius - r).max(0.0) }
                else if d_axes + r <= ec.radius + 1e-4 { (ec.radius - d_axes - r).max(0.0) }
                else { (d_axes - ec.radius - r).max(0.0) };
            if w_cyl < w_edge { w_edge = w_cyl; w_face = ec.faces[0].clone(); }
        }
        out.push(Distances { t_range: (th_min, th_max), dist: Some(Dist { min_dist, nearest, w_edge, w_face }) });
    }
    out
}

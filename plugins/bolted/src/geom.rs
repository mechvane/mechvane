// Small vector helpers (mm, world coordinates).

pub type V = [f64; 3];

pub fn add(a: V, b: V) -> V { [a[0] + b[0], a[1] + b[1], a[2] + b[2]] }
pub fn sub(a: V, b: V) -> V { [a[0] - b[0], a[1] - b[1], a[2] - b[2]] }
pub fn scale(a: V, f: f64) -> V { [a[0] * f, a[1] * f, a[2] * f] }
pub fn dot(a: V, b: V) -> f64 { a[0] * b[0] + a[1] * b[1] + a[2] * b[2] }
pub fn cross(a: V, b: V) -> V { [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]] }
pub fn dist(a: V, b: V) -> f64 { dot(sub(a, b), sub(a, b)).sqrt() }
pub fn unit(a: V) -> V { scale(a, 1.0 / dot(a, a).sqrt()) }

/// The world X axis laid into the plane square to `n` (Y where X runs along `n`): angle 0 of a bolt circle.
pub fn perpendicular(n: V) -> V {
    let x = if n[0].abs() < 0.9 { [1.0, 0.0, 0.0] } else { [0.0, 1.0, 0.0] };
    unit(sub(x, scale(n, dot(x, n))))
}

pub fn round(x: f64) -> f64 { (x * 1000.0).round() / 1000.0 }
pub fn show(p: V) -> String { format!("{:.2}, {:.2}, {:.2}", p[0], p[1], p[2]) }

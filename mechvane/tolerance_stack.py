"""1-D linear tolerance stack-up: worst-case, RSS and Monte-Carlo (#312).

Pure calculation using only the Python standard library and `iso286` (no SolidCraft).
Knowledge basis: catalog entries `toleranzketten_worst_case_statistisch`,
`toleranz_verteilung_rechteck_dreieck_normal_standardabweichung` and
`toleranzkette_schliessmass_standardabweichung_quadratisch`.
"""

import bisect
import math
import random

from . import iso286

SOURCE_ID = "toleranzketten_worst_case_statistisch"
ASSUMPTIONS = (
    "1-D linear stack; assumes statistically independent dimensions centered at their tolerance midpoints. "
    "Worst case holds only for parts inside their tolerances; the normal and Monte-Carlo scrap rates of links with "
    "distribution 'normal' also count parts outside them. With 'uniform' or 'triangular' links use the Monte-Carlo rate."
)
FEW_LINKS_WARNING = (
    "Fewer than 4 links: RSS assumes normally distributed, centered, capable processes (Cp >= 1.0, Cpk >= 1.0)."
)

RSS_WARNING = (
    "The RSS range covers less than 99.73 % here: it assumes normally distributed links with cp >= 1.0, not so for: "
)

LINK_KEYS = frozenset({"name", "nominal", "direction", "tol", "upper", "lower", "fit", "distribution", "cp"})
SPEC_KEYS = frozenset({"min", "max"})
DISTRIBUTIONS = ("normal", "uniform", "triangular")
MIN_SAMPLES = 1000
MAX_SAMPLES = 1000000
MAX_DRAWS = 10000000  # links x samples: a few seconds, during which the server answers nothing else
MAX_MM = 1e6
_EPS = 1e-9  # mm; sums of dimensions of some metres are only that exact
_SQRT2 = math.sqrt(2.0)
_SQRT3 = math.sqrt(3.0)
_SQRT6 = math.sqrt(6.0)


def _r6(value: float) -> float:
    v = round(value, 6)
    return 0.0 if v == 0.0 else v


def _r4(value: float) -> float:
    v = round(value, 4)
    return 0.0 if v == 0.0 else v


def _require_finite(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or (isinstance(value, float) and not math.isfinite(value)):
        raise ValueError(f"{label} must be a finite number, got {value!r}")
    if abs(value) > MAX_MM:
        raise ValueError(f"{label} must be within ±{MAX_MM:g}")
    return float(value)


def _parse_links(links: object, zero: bool = False) -> list[dict]:
    if not isinstance(links, (list, tuple)) or len(links) == 0:
        raise ValueError("links must be a non-empty list")

    parsed: list[dict] = []
    seen_names: set[str] = set()

    for idx, item in enumerate(links):
        if not isinstance(item, dict):
            raise ValueError(f"link #{idx + 1}: must be a dict")
        given, item = set(item), {k: v for k, v in item.items() if v is not None}  # an agent may send empty fields along

        raw_name = item.get("name")
        if not isinstance(raw_name, str) or not raw_name.strip():
            raise ValueError(f"link #{idx + 1}: missing or empty 'name'")
        name = raw_name
        if name in seen_names:
            raise ValueError(f"link {name!r}: duplicate link name")
        seen_names.add(name)

        unknown = sorted(map(str, given - LINK_KEYS))
        if unknown:
            raise ValueError(f"link {name!r}: unknown key(s): {', '.join(unknown)}")

        if "nominal" not in item:
            raise ValueError(f"link {name!r}: missing 'nominal'")
        nominal = _require_finite(item["nominal"], f"link {name!r}: 'nominal'")
        if nominal < 0.0 or (nominal == 0.0 and not zero):
            raise ValueError(f"link {name!r}: 'nominal' must be > 0, got {nominal}")

        if "direction" in item:
            raw_dir = item["direction"]
            if (isinstance(raw_dir, bool) or not isinstance(raw_dir, (int, float))
                    or not math.isfinite(raw_dir) or raw_dir not in (1, -1)):
                raise ValueError(f"link {name!r}: 'direction' must be 1 or -1, got {raw_dir!r}")
            direction = int(raw_dir)
        else:
            direction = 1

        has_tol = "tol" in item
        has_upper = "upper" in item
        has_lower = "lower" in item
        has_fit = "fit" in item
        has_bounds = has_upper or has_lower
        modes = int(has_tol) + int(has_bounds) + int(has_fit)
        if modes == 0:
            raise ValueError(f"link {name!r}: specify exactly one of 'tol', 'upper'/'lower', or 'fit'")
        if modes > 1:
            raise ValueError(f"link {name!r}: specify only one of 'tol', 'upper'/'lower', or 'fit'")
        if has_bounds and not (has_upper and has_lower):
            missing = "lower" if has_upper else "upper"
            present = "upper" if has_upper else "lower"
            raise ValueError(f"link {name!r}: '{present}' requires '{missing}'")

        fit_label: str | None = None
        if has_tol:
            tol = _require_finite(item["tol"], f"link {name!r}: 'tol'")
            if tol < 0.0:
                raise ValueError(f"link {name!r}: 'tol' must be >= 0, got {tol}")
            lower, upper = -tol, tol
        elif has_bounds:
            lower = _require_finite(item["lower"], f"link {name!r}: 'lower'")
            upper = _require_finite(item["upper"], f"link {name!r}: 'upper'")
            if lower > upper:
                raise ValueError(f"link {name!r}: 'lower' ({lower}) must be <= 'upper' ({upper})")
        else:
            raw_fit = item["fit"]
            if not isinstance(raw_fit, str) or not raw_fit.strip():
                raise ValueError(f"link {name!r}: 'fit' must be a non-empty ISO 286 class string, got {raw_fit!r}")
            try:
                lim = iso286.limits(nominal, raw_fit)
            except ValueError as exc:
                raise ValueError(f"link {name!r}: {exc}") from exc
            fit_label = lim["tolerance"]
            lower = lim["lower_um"] / 1000.0
            upper = lim["upper_um"] / 1000.0

        dist = item.get("distribution", "normal") if "distribution" in item else "normal"
        if not isinstance(dist, str) or dist not in DISTRIBUTIONS:
            raise ValueError(
                f"link {name!r}: 'distribution' must be one of {', '.join(DISTRIBUTIONS)}, got {dist!r}"
            )

        cp: float | None = None
        if "cp" in item:
            if dist != "normal":
                raise ValueError(f"link {name!r}: 'cp' is only allowed with distribution 'normal', not {dist!r}")
            cp = _require_finite(item["cp"], f"link {name!r}: 'cp'")
            if cp <= 0.0:
                raise ValueError(f"link {name!r}: 'cp' must be > 0, got {cp}")
            if cp < 0.01:
                raise ValueError(f"link {name!r}: 'cp' must be at least 0.01, got {cp}")
        elif dist == "normal":
            cp = 1.0

        shift = 0.5 * (lower + upper)
        half_tol = 0.5 * (upper - lower)
        if dist == "normal":
            sigma = half_tol / (3.0 * cp)  # type: ignore[operator]
        elif dist == "uniform":
            sigma = half_tol / _SQRT3
        else:
            sigma = half_tol / _SQRT6

        parsed.append({
            "name": name,
            "nominal": nominal,
            "direction": direction,
            "lower": lower,
            "upper": upper,
            "shift": shift,
            "midpoint": nominal + shift,
            "half_tol": half_tol,
            "distribution": dist,
            "cp": cp,
            "fit": fit_label,
            "sigma": sigma,
        })

    return parsed


def _parse_spec(spec: object) -> tuple[float | None, float | None] | None:
    if spec is None:
        return None
    if not isinstance(spec, dict):
        raise ValueError(f"spec must be a dict with 'min' and/or 'max', got {type(spec).__name__}")
    unknown = sorted(map(str, set(spec) - SPEC_KEYS))
    if unknown:
        raise ValueError(f"spec: unknown key(s): {', '.join(unknown)}")
    spec_min = _require_finite(spec["min"], "spec['min']") if spec.get("min") is not None else None
    spec_max = _require_finite(spec["max"], "spec['max']") if spec.get("max") is not None else None
    if spec_min is None and spec_max is None:
        raise ValueError("spec must provide at least 'min' or 'max'")
    if spec_min is not None and spec_max is not None and spec_min > spec_max:
        raise ValueError(f"spec: 'min' ({spec_min}) must be <= 'max' ({spec_max})")
    return spec_min, spec_max


def _quantile(sorted_vals: list[float], p: float) -> float:
    pos = p * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _within_spec(value: float, spec_min: float | None, spec_max: float | None) -> bool:
    if spec_min is not None and value < spec_min - _EPS:
        return False
    if spec_max is not None and value > spec_max + _EPS:
        return False
    return True


def _normal_scrap_pct(midpoint: float, sigma: float, spec_min: float | None, spec_max: float | None) -> float:
    if sigma == 0.0:
        return 0.0 if _within_spec(midpoint, spec_min, spec_max) else 100.0
    denom = sigma * _SQRT2
    p_out = 0.0
    if spec_min is not None:
        p_out += 0.5 * math.erfc((midpoint - spec_min) / denom)
    if spec_max is not None:
        p_out += 0.5 * math.erfc((spec_max - midpoint) / denom)
    return min(1.0, max(0.0, p_out)) * 100.0


def _monte_carlo(
    parsed: list[dict],
    midpoint: float,
    samples: int,
    seed: int,
    spec_bounds: tuple[float | None, float | None] | None,
) -> tuple[dict, float | None]:
    active = [ln for ln in parsed if ln["half_tol"] > 0.0]
    if not active:
        mc_scrap = None
        if spec_bounds is not None:
            mc_scrap = 0.0 if _within_spec(midpoint, spec_bounds[0], spec_bounds[1]) else 100.0
        mc = {
            "samples": samples,
            "seed": seed,
            "mean": _r6(midpoint),
            "sigma": 0.0,
            "q0_135": _r6(midpoint),
            "q99_865": _r6(midpoint),
        }
        if mc_scrap is not None:
            mc["scrap_pct"] = _r4(mc_scrap)
        return mc, mc_scrap

    rng = random.Random(seed)
    gauss = rng.gauss
    uniform = rng.uniform
    triangular = rng.triangular

    vals = [midpoint] * samples
    for ln in active:
        d = ln["direction"]
        dist = ln["distribution"]
        if dist == "normal":
            s = ln["sigma"]
            if d == 1:
                for i in range(samples):
                    vals[i] += gauss(0.0, s)
            else:
                for i in range(samples):
                    vals[i] -= gauss(0.0, s)
        elif dist == "uniform":
            t = ln["half_tol"]
            if d == 1:
                for i in range(samples):
                    vals[i] += uniform(-t, t)
            else:
                for i in range(samples):
                    vals[i] -= uniform(-t, t)
        else:
            t = ln["half_tol"]
            if d == 1:
                for i in range(samples):
                    vals[i] += triangular(-t, t, 0.0)
            else:
                for i in range(samples):
                    vals[i] -= triangular(-t, t, 0.0)

    mean = math.fsum(vals) / samples
    sigma = math.sqrt(math.fsum((x - mean) ** 2 for x in vals) / (samples - 1))
    vals.sort()
    q_lo = _quantile(vals, 0.00135)
    q_hi = _quantile(vals, 0.99865)

    mc_scrap: float | None = None
    if spec_bounds is not None:
        spec_min, spec_max = spec_bounds
        out_of_spec = 0
        if spec_min is not None:
            out_of_spec += bisect.bisect_left(vals, spec_min)
        if spec_max is not None:
            out_of_spec += samples - bisect.bisect_right(vals, spec_max)
        mc_scrap = 100.0 * out_of_spec / samples

    mc = {
        "samples": samples,
        "seed": seed,
        "mean": _r6(mean),
        "sigma": _r6(sigma),
        "q0_135": _r6(q_lo),
        "q99_865": _r6(q_hi),
    }
    if mc_scrap is not None:
        mc["scrap_pct"] = _r4(mc_scrap)
    return mc, mc_scrap


def analyze(
    links: list[dict],
    spec: dict | None = None,
    samples: int = 100000,
    seed: int = 1,
    zero: bool = False,
) -> dict:
    """Compute 1-D linear tolerance stack-up (worst-case, RSS, Monte-Carlo). `zero` allows links of nominal 0, such as the play of a
    pin in its hole (#463)."""
    if isinstance(samples, bool) or not isinstance(samples, int):
        raise ValueError(f"samples must be an integer between {MIN_SAMPLES} and {MAX_SAMPLES}, got {samples!r}")
    if not MIN_SAMPLES <= samples <= MAX_SAMPLES:
        raise ValueError(f"samples must be between {MIN_SAMPLES} and {MAX_SAMPLES}, got {samples}")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError(f"seed must be an integer, got {seed!r}")

    parsed = _parse_links(links, zero)
    spec_bounds = _parse_spec(spec)
    if len(parsed) * samples > MAX_DRAWS:
        raise ValueError(f"{len(parsed)} links x {samples} samples is too much, use at most {MAX_DRAWS // len(parsed)} samples")

    # Separate nominal sum and deviation shift sum to avoid cancellation on large nominals.
    nominal_sum = math.fsum(ln["direction"] * ln["nominal"] for ln in parsed)
    shift_sum = math.fsum(ln["direction"] * ln["shift"] for ln in parsed)
    midpoint = nominal_sum + shift_sum

    wc_half = math.fsum(ln["half_tol"] for ln in parsed)
    rss_half = math.sqrt(math.fsum(ln["half_tol"] ** 2 for ln in parsed))
    wc_min = midpoint - wc_half
    wc_max = midpoint + wc_half
    rss_min = midpoint - rss_half
    rss_max = midpoint + rss_half

    variances = [ln["sigma"] ** 2 for ln in parsed]
    total_var = math.fsum(variances)
    sigma = math.sqrt(total_var)

    # Variance share per link, sorted descending (stable tie-break preserves input order).
    ranked = sorted(
        zip(parsed, variances),
        key=lambda pair: pair[1],
        reverse=True,
    )
    contributions = []
    for ln, var in ranked:
        share_pct = (100.0 * var / total_var) if total_var > 0.0 else 0.0
        entry = {
            "name": ln["name"],
            "direction": ln["direction"],
            "nominal": _r6(ln["nominal"]),
            "midpoint": _r6(ln["midpoint"]),
            "lower": _r6(ln["lower"]),
            "upper": _r6(ln["upper"]),
            "half_tol": _r6(ln["half_tol"]),
            "distribution": ln["distribution"],
            "sigma": _r6(ln["sigma"]),
            "variance_pct": _r4(share_pct),
        }
        if ln["cp"] is not None:
            entry["cp"] = _r6(ln["cp"])
        if ln["fit"] is not None:
            entry["fit"] = ln["fit"]
        contributions.append(entry)

    mc, mc_scrap = _monte_carlo(parsed, midpoint, samples, seed, spec_bounds)

    out: dict = {
        "unit": "mm",
        "nominal": _r6(nominal_sum),
        "midpoint": _r6(midpoint),
        "worst_case": {
            "min": _r6(wc_min),
            "max": _r6(wc_max),
            "half_tol": _r6(wc_half),
        },
        "rss": {
            "min": _r6(rss_min),
            "max": _r6(rss_max),
            "half_tol": _r6(rss_half),
        },
        "sigma": _r6(sigma),
        "monte_carlo": mc,
        "contributions": contributions,
        "source": SOURCE_ID,
        "assumptions": ASSUMPTIONS,
    }

    if spec_bounds is not None:
        spec_min, spec_max = spec_bounds
        wc_ok = (
            (spec_min is None or wc_min >= spec_min - _EPS)
            and (spec_max is None or wc_max <= spec_max + _EPS)
        )
        normal_scrap = _normal_scrap_pct(midpoint, sigma, spec_min, spec_max)
        spec_out: dict = {}
        if spec_min is not None:
            spec_out["min"] = _r6(spec_min)
        if spec_max is not None:
            spec_out["max"] = _r6(spec_max)
        spec_out["worst_case_ok"] = wc_ok
        spec_out["normal_scrap_pct"] = _r4(normal_scrap)
        spec_out["monte_carlo_scrap_pct"] = _r4(mc_scrap)  # type: ignore[arg-type]
        out["spec"] = spec_out

    warnings = [FEW_LINKS_WARNING] if len(parsed) < 4 else []
    wide = [ln["name"] for ln in parsed if ln["half_tol"] > 0.0 and (ln["distribution"] != "normal" or ln["cp"] < 1.0)]
    if wide:
        warnings.append(RSS_WARNING + ", ".join(wide))
    if warnings:
        out["warnings"] = warnings

    return out

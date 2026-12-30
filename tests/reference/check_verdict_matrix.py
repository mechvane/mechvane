#!/usr/bin/env python3
"""Verdict matrix for design_rules.check against analytically computed expected values.

Builds parametric test parts with SolidCraft commands inside a single headless session,
runs design_rules.check(..., profile="cnc_alu", verbose=True), and compares both the
verdict ("ok"/"fail") and the measured value (mm) against formula-derived expectations.

Known bugs are listed in KNOWN with their issue number (none at present)
and do not count as failures; if an active KNOWN case passes, it is reported as an error
("aus KNOWN entfernen").

Usage:
    python3 tests/reference/check_verdict_matrix.py [series ...]
Exit code 0 when all non-KNOWN cases pass and all active KNOWN cases fail, 1 otherwise.
"""

import argparse
import math
import sys
import time
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
sys.path.insert(0, str(REPO_ROOT))

from mechvane import design_rules  # noqa: E402
from mechvane.solidcraft import Session  # noqa: E402

PROFILE = "cnc_alu"
VAL_TOL = 0.02  # mm tolerance between formula and reported value

_CFG = design_rules.PROFILES[PROFILE]
MIN_WALL = float(_CFG["min_wall_thickness"])             # 1.0 mm
EDGE_FACTOR = float(_CFG["hole_edge_distance_factor"])   # 1.5 x d
THREAD_FACTOR = float(_CFG["thread_depth_factor"])       # 1.5 x d_nom


@dataclass(frozen=True)
class Case:
    """Single verdict-matrix test case with formula-derived expectation."""
    case_id: str
    series: str
    rule: str
    expected_value: float
    threshold: float
    commands: list[dict]
    note: str = ""

    @property
    def expected_verdict(self) -> str:
        return "ok" if self.expected_value >= self.threshold - 1e-9 else "fail"


# Known open bugs that are expected to fail until fixed.
# An entry with `min_engine` only applies from that SolidCraft engine version onward.
# If an active entry passes, the script fails with "aus KNOWN entfernen".
# `actual` is the wrong result today: a known case that gets worse (a false fail turning into a false ok) fails as well.
KNOWN: dict[str, dict] = {}


def _cmd(command: str, **params) -> dict:
    return {"command": command, "params": params}


def _rot(body: str, deg: float, axis: tuple[float, float, float] = (0.0, 0.0, 1.0)) -> dict:
    return _cmd("solid.move", bodies=[body], axis=list(axis), angle=f"{deg} deg", origin=[0, 0, 0])


# ---------------------------------------------------------------------------
# Series 1: Hole in plate (straight edge, inner corner, slanted side)
# ---------------------------------------------------------------------------

def _series_plate_edge() -> list[Case]:
    """Hole Ø 6 mm in 60 x 40 x 10 mm plate at distance e from x = 0.

    Formula:
      - Edge distance = e (required: EDGE_FACTOR * d = 1.5 * 6 = 9.0 mm).
      - Wall thickness = e - d / 2 = e - 3.0 mm (required: MIN_WALL = 1.0 mm, i.e. e >= 4.0 mm).
    """
    d = 6.0
    r = d / 2.0
    req_edge = EDGE_FACTOR * d

    def build(e: float, rot_deg: float = 0.0) -> list[dict]:
        cmds = [
            _cmd("solid.box", length=60, width=40, height=10, corner=[0, 0, 0], body_name="B"),
            _cmd("solid.hole", position=[e, 20, 10], direction=[0, 0, -1], diameter=d),
        ]
        if rot_deg:
            cmds.append(_rot("B", rot_deg))
        return cmds

    return [
        # e = 14.0 mm -> edge = 14.0 >= 9.0 (ok)
        Case("plate_edge_far", "plate_edge", "hole_edge_distance", 14.0, req_edge, build(14.0)),
        # e = 9.2 mm -> just above 9.0 mm (ok)
        Case("plate_edge_above", "plate_edge", "hole_edge_distance", 9.2, req_edge, build(9.2)),
        # e = 8.8 mm -> just below 9.0 mm (fail)
        Case("plate_edge_below", "plate_edge", "hole_edge_distance", 8.8, req_edge, build(8.8)),
        # e = 4.2 mm -> wall = 4.2 - 3.0 = 1.2 mm >= 1.0 mm (ok)
        Case("plate_edge_wall_above", "plate_edge", "min_wall_thickness", 4.2 - r, MIN_WALL, build(4.2)),
        # e = 3.8 mm -> wall = 3.8 - 3.0 = 0.8 mm < 1.0 mm (fail)
        Case("plate_edge_wall_below", "plate_edge", "min_wall_thickness", 3.8 - r, MIN_WALL, build(3.8)),
        # e = 8.8 mm rotated 30 deg around Z -> edge = 8.8 < 9.0 (fail)
        Case("plate_edge_rot30_below", "plate_edge", "hole_edge_distance", 8.8, req_edge, build(8.8, rot_deg=30)),
    ]


def _series_plate_corner() -> list[Case]:
    """Hole Ø 6 mm in 60 x 40 x 10 mm plate with 20 x 15 mm corner notch at (20, 15).

    Hole center is at (20 + s, 15 + s); outer edges are >= 20 + s (x) and >= 15 + s (y),
    so the nearest boundary is the inner notch corner at (20, 15).
    Formula:
      - Distance to corner = hypot(s, s) = s * sqrt(2) (required: 1.5 * 6 = 9.0 mm, critical s = 6.3640 mm).
      - Wall to corner = s * sqrt(2) - r = s * sqrt(2) - 3.0 mm (required: 1.0 mm, critical s = 2.8284 mm).
    """
    d = 6.0
    r = d / 2.0
    req_edge = EDGE_FACTOR * d

    def build(s: float, rot_deg: float = 0.0) -> list[dict]:
        cmds = [
            _cmd("solid.box", length=60, width=40, height=10, corner=[0, 0, 0], body_name="B"),
            _cmd("solid.box", length=20, width=15, height=12, corner=[0, 0, -1], operation="cut"),
            _cmd("solid.hole", position=[20 + s, 15 + s, 10], direction=[0, 0, -1], diameter=d),
        ]
        if rot_deg:
            cmds.append(_rot("B", rot_deg))
        return cmds

    return [
        # s = 8.0 -> dist = 8.0 * sqrt(2) = 11.3137 mm >= 9.0 (ok)
        Case("plate_corner_far", "plate_corner", "hole_edge_distance", 8.0 * math.sqrt(2.0), req_edge, build(8.0)),
        # s = 6.6 -> dist = 6.6 * sqrt(2) = 9.3338 mm >= 9.0 (just above, ok)
        Case("plate_corner_above", "plate_corner", "hole_edge_distance", 6.6 * math.sqrt(2.0), req_edge, build(6.6)),
        # s = 6.2 -> dist = 6.2 * sqrt(2) = 8.7681 mm < 9.0 (just below, fail)
        Case("plate_corner_below", "plate_corner", "hole_edge_distance", 6.2 * math.sqrt(2.0), req_edge, build(6.2)),
        # s = 2.9 -> dist = 2.9 * sqrt(2) = 4.1012 mm, wall = 1.1012 mm >= 1.0 (just above wall limit, ok)
        Case("plate_corner_wall_above", "plate_corner", "min_wall_thickness", 2.9 * math.sqrt(2.0) - r, MIN_WALL, build(2.9)),
        # s = 2.7 -> dist = 2.7 * sqrt(2) = 3.8184 mm, wall = 0.8184 mm < 1.0 (just below wall limit, fail)
        Case("plate_corner_wall_below", "plate_corner", "min_wall_thickness", 2.7 * math.sqrt(2.0) - r, MIN_WALL, build(2.7)),
        # s = 6.2 rotated 30 deg -> dist = 8.7681 mm < 9.0 (fail)
        Case("plate_corner_rot30_below", "plate_corner", "hole_edge_distance", 6.2 * math.sqrt(2.0), req_edge, build(6.2, rot_deg=30)),
    ]


def _series_plate_slope() -> list[Case]:
    """Hole Ø 6 mm near a slanted side: 45 deg XY bevel and 20 deg YZ drafted side.

    Formulas:
      - 45 deg XY bevel along x + y = 10, hole at (p, p):
          perpendicular distance = (2 * p - 10) / sqrt(2)
          (required: 9.0 mm -> critical p = 11.3640 mm).
      - 20 deg YZ drafted side from (y=0, z=0) to (y=y_top, z=10) with y_top = 10 * tan(20 deg):
          hole at y = y_top + e; closest horizontal distance along the hole is at z = 10:
          edge distance = e, wall = e - r = e - 3.0 mm.
    """
    d = 6.0
    r = d / 2.0
    req_edge = EDGE_FACTOR * d
    y_top = 10.0 * math.tan(math.radians(20.0))

    def build_bevel(p: float, rot_deg: float = 0.0) -> list[dict]:
        cmds = [
            _cmd("sketch.create", plane="XY", name="SkBevel"),
            _cmd("sketch.line", points=[[10, 0], [60, 0], [60, 40], [0, 40], [0, 10]], closed=True),
            _cmd("sketch.finish"),
            _cmd("solid.extrude", sketch="SkBevel", distance=10, operation="new", body_name="B"),
            _cmd("solid.hole", position=[p, p, 10], direction=[0, 0, -1], diameter=d),
        ]
        if rot_deg:
            cmds.append(_rot("B", rot_deg))
        return cmds

    def build_draft(e: float, rot_deg: float = 0.0) -> list[dict]:
        cmds = [
            _cmd("sketch.create", plane="YZ", name="SkDraft"),
            _cmd("sketch.line", points=[[0, 0], [50, 0], [50, 10], [y_top, 10]], closed=True),
            _cmd("sketch.finish"),
            _cmd("solid.extrude", sketch="SkDraft", distance=60, operation="new", body_name="B"),
            _cmd("solid.hole", position=[30, y_top + e, 10], direction=[0, 0, -1], diameter=d),
        ]
        if rot_deg:
            cmds.append(_rot("B", rot_deg))
        return cmds

    return [
        # p = 11.6 -> (2*11.6 - 10)/sqrt(2) = 9.3338 mm >= 9.0 (just above, ok)
        Case("plate_bevel_above", "plate_slope", "hole_edge_distance", (2 * 11.6 - 10.0) / math.sqrt(2.0), req_edge, build_bevel(11.6)),
        # p = 11.2 -> (2*11.2 - 10)/sqrt(2) = 8.7681 mm < 9.0 (just below, fail)
        Case("plate_bevel_below", "plate_slope", "hole_edge_distance", (2 * 11.2 - 10.0) / math.sqrt(2.0), req_edge, build_bevel(11.2)),
        # 20 deg draft, e = 9.2 mm -> just above 9.0 mm (ok)
        Case("plate_draft_above", "plate_slope", "hole_edge_distance", 9.2, req_edge, build_draft(9.2)),
        # 20 deg draft, e = 8.8 mm -> just below 9.0 mm (fail)
        Case("plate_draft_below", "plate_slope", "hole_edge_distance", 8.8, req_edge, build_draft(8.8)),
        # 20 deg draft, e = 3.8 mm -> wall = 3.8 - 3.0 = 0.8 mm < 1.0 mm (fail)
        Case("plate_draft_wall_below", "plate_slope", "min_wall_thickness", 3.8 - r, MIN_WALL, build_draft(3.8)),
        # 20 deg draft, e = 8.8 mm rotated 30 deg around Z -> edge = 8.8 < 9.0 (fail)
        Case("plate_draft_rot30_below", "plate_slope", "hole_edge_distance", 8.8, req_edge, build_draft(8.8, rot_deg=30)),
    ]


# ---------------------------------------------------------------------------
# Series 2: Hole in round rod (axial, transverse, off-center)
# ---------------------------------------------------------------------------

def _series_rod_axial() -> list[Case]:
    """Coaxial through-hole Ø 6 mm in round rod Ø D, length 30 mm.

    Formula:
      - Radial wall thickness = D / 2 - d / 2 = D / 2 - 3.0 mm
        (required: MIN_WALL = 1.0 mm -> critical D = 8.0 mm).
    """
    d = 6.0
    r = d / 2.0

    def build(D: float, rot_deg: float = 0.0) -> list[dict]:
        cmds = [
            _cmd("solid.cylinder", base=[0, 0, 0], axis=[0, 0, 1], diameter=D, height=30, body_name="B"),
            _cmd("solid.hole", position=[0, 0, 30], direction=[0, 0, -1], diameter=d),
        ]
        if rot_deg:
            cmds.append(_rot("B", rot_deg, axis=(0.0, 1.0, 0.0)))
        return cmds

    return [
        # D = 12.0 -> wall = 6.0 - 3.0 = 3.0 mm >= 1.0 (ok)
        Case("rod_axial_thick", "rod_axial", "min_wall_thickness", 12.0 / 2.0 - r, MIN_WALL, build(12.0)),
        # D = 8.4 -> wall = 4.2 - 3.0 = 1.2 mm >= 1.0 (just above, ok)
        Case("rod_axial_above", "rod_axial", "min_wall_thickness", 8.4 / 2.0 - r, MIN_WALL, build(8.4)),
        # D = 7.6 -> wall = 3.8 - 3.0 = 0.8 mm < 1.0 (just below, fail)
        Case("rod_axial_below", "rod_axial", "min_wall_thickness", 7.6 / 2.0 - r, MIN_WALL, build(7.6)),
        # D = 7.6 rotated 30 deg around Y -> wall = 0.8 mm < 1.0 (fail)
        Case("rod_axial_rot30_below", "rod_axial", "min_wall_thickness", 7.6 / 2.0 - r, MIN_WALL, build(7.6, rot_deg=30)),
    ]


def _series_rod_cross() -> list[Case]:
    """Transverse through-hole Ø 6 mm through center of horizontal round rod Ø D (along X, L = 60 mm).

    Formulas:
      - Uncut rod: at widest plane z = 0, edge distance = D / 2 (required: 1.5 * 6 = 9.0 mm -> critical D = 18.0 mm),
        wall thickness = D / 2 - 3.0 mm (required: 1.0 mm -> critical D = 8.0 mm).
      - Leaning top cut (#514): rod D = 16 mm (R = 8), bottom flat at z = 1.0, top flat leaning across the rod
        by alpha = 20 deg: z = 5.8 + y * tan(20 deg).
        Intersection of plane with cylinder y^2 + z^2 = R^2 on the +y side satisfies:
          (1 + tan^2(alpha)) * y^2 + 2 * z0 * tan(alpha) * y + (z0^2 - R^2) = 0
        With R = 8, z0 = 5.8, alpha = 20 deg: y_rim = 3.6389 mm -> wall = y_rim - 3.0 = 0.6389 mm < 1.0 mm (fail).
    """
    d = 6.0
    r = d / 2.0
    req_edge = EDGE_FACTOR * d

    def build(D: float, rot_deg: float = 0.0) -> list[dict]:
        cmds = [
            _cmd("solid.cylinder", base=[0, 0, 0], axis=[1, 0, 0], diameter=D, height=60, body_name="B"),
            _cmd("solid.hole", position=[30, 0, D / 2.0], direction=[0, 0, -1], diameter=d),
        ]
        if rot_deg:
            cmds.append(_rot("B", rot_deg))
        return cmds

    # Leaning cut across rod D = 16 (R = 8), bottom flat z = 1.0, top flat z = 5.8 + y * tan(20 deg)
    R_lean, z0_lean, alpha = 8.0, 5.8, math.radians(20.0)
    t_a = math.tan(alpha)
    qa = 1.0 + t_a * t_a
    qb = 2.0 * z0_lean * t_a
    qc = z0_lean * z0_lean - R_lean * R_lean
    y_rim = (-qb + math.sqrt(qb * qb - 4.0 * qa * qc)) / (2.0 * qa)  # 3.6389 mm
    lean_cmds = [
        _cmd("solid.cylinder", base=[0, 0, 0], axis=[1, 0, 0], diameter=2 * R_lean, height=60, body_name="B"),
        _cmd("solid.box", length=80, width=40, height=30, corner=[-10, -20, -29.0], operation="cut"),
        _rot("B", -20.0, axis=(1.0, 0.0, 0.0)),
        _cmd("solid.box", length=80, width=40, height=30, corner=[-10, -20, z0_lean * math.cos(alpha)], operation="cut"),
        _rot("B", 20.0, axis=(1.0, 0.0, 0.0)),
        _cmd("solid.hole", position=[30, 0, z0_lean], direction=[0, 0, -1], diameter=d),
    ]

    return [
        # D = 18.4 -> edge = 9.2 mm >= 9.0 (just above, ok)
        Case("rod_cross_edge_above", "rod_cross", "hole_edge_distance", 18.4 / 2.0, req_edge, build(18.4)),
        # D = 17.6 -> edge = 8.8 mm < 9.0 (just below, fail)
        Case("rod_cross_edge_below", "rod_cross", "hole_edge_distance", 17.6 / 2.0, req_edge, build(17.6)),
        # D = 8.4 -> wall = 4.2 - 3.0 = 1.2 mm >= 1.0 (just above, ok)
        Case("rod_cross_wall_above", "rod_cross", "min_wall_thickness", 8.4 / 2.0 - r, MIN_WALL, build(8.4)),
        # D = 7.6 -> wall = 3.8 - 3.0 = 0.8 mm < 1.0 (just below, fail)
        Case("rod_cross_wall_below", "rod_cross", "min_wall_thickness", 7.6 / 2.0 - r, MIN_WALL, build(7.6)),
        # D = 17.6 rotated 30 deg -> edge = 8.8 mm < 9.0 (fail)
        Case("rod_cross_rot30_below", "rod_cross", "hole_edge_distance", 17.6 / 2.0, req_edge, build(17.6, rot_deg=30)),
        # Leaning top cut across rod: wall = y_rim - 3.0 = 0.6389 mm < 1.0 (fail, #514)
        Case("rod_cross_lean_cut_wall", "rod_cross", "min_wall_thickness", y_rim - r, MIN_WALL, lean_cmds),
    ]


def _series_rod_eccentric() -> list[Case]:
    """Off-center hole Ø 6 mm in round rod Ø 30 mm (R = 15 mm), axial and transverse.

    Formula:
      - Offset e_off from rod centerline:
          edge distance to outer cylinder = R - e_off = 15.0 - e_off
          (required: 9.0 mm -> critical e_off = 6.0 mm).
          wall thickness (axial) = R - e_off - r = 12.0 - e_off
          (required: 1.0 mm -> critical e_off = 11.0 mm).
      - For transverse hole at y = e_off, entry point on cylinder surface is z = sqrt(R^2 - e_off^2).
    """
    R = 15.0
    d = 6.0
    r = d / 2.0
    req_edge = EDGE_FACTOR * d

    def build_axial(e_off: float, rot_deg: float = 0.0) -> list[dict]:
        cmds = [
            _cmd("solid.cylinder", base=[0, 0, 0], axis=[0, 0, 1], diameter=2 * R, height=30, body_name="B"),
            _cmd("solid.hole", position=[e_off, 0, 30], direction=[0, 0, -1], diameter=d),
        ]
        if rot_deg:
            cmds.append(_rot("B", rot_deg, axis=(0.0, 1.0, 0.0)))
        return cmds

    def build_cross(y_off: float, rot_deg: float = 0.0) -> list[dict]:
        z_surf = math.sqrt(R * R - y_off * y_off)
        cmds = [
            _cmd("solid.cylinder", base=[0, 0, 0], axis=[1, 0, 0], diameter=2 * R, height=60, body_name="B"),
            _cmd("solid.hole", position=[30, y_off, z_surf], direction=[0, 0, -1], diameter=d),
        ]
        if rot_deg:
            cmds.append(_rot("B", rot_deg))
        return cmds

    return [
        # Axial offset 5.8 -> edge = 15.0 - 5.8 = 9.2 mm >= 9.0 (just above, ok)
        Case("rod_ecc_axial_above", "rod_eccentric", "hole_edge_distance", R - 5.8, req_edge, build_axial(5.8)),
        # Axial offset 6.2 -> edge = 15.0 - 6.2 = 8.8 mm < 9.0 (just below, fail)
        Case("rod_ecc_axial_below", "rod_eccentric", "hole_edge_distance", R - 6.2, req_edge, build_axial(6.2)),
        # Axial offset 11.2 -> wall = 15.0 - 11.2 - 3.0 = 0.8 mm < 1.0 (fail)
        Case("rod_ecc_axial_wall_below", "rod_eccentric", "min_wall_thickness", R - 11.2 - r, MIN_WALL, build_axial(11.2)),
        # Transverse offset 5.8 -> edge = 15.0 - 5.8 = 9.2 mm >= 9.0 (just above, ok)
        Case("rod_ecc_cross_above", "rod_eccentric", "hole_edge_distance", R - 5.8, req_edge, build_cross(5.8)),
        # Transverse offset 6.2 -> edge = 15.0 - 6.2 = 8.8 mm < 9.0 (just below, fail)
        Case("rod_ecc_cross_below", "rod_eccentric", "hole_edge_distance", R - 6.2, req_edge, build_cross(6.2)),
        # Transverse offset 6.2 rotated 30 deg -> edge = 8.8 mm < 9.0 (fail)
        Case("rod_ecc_cross_rot30_below", "rod_eccentric", "hole_edge_distance", R - 6.2, req_edge, build_cross(6.2, rot_deg=30)),
    ]


# ---------------------------------------------------------------------------
# Series 3: Countersink without and with remaining cylindrical bore
# ---------------------------------------------------------------------------

def _series_csink_bare() -> list[Case]:
    """Countersink without remaining bore: Ø 4.5 mm hole, 90 deg cs_diameter = 10.5 mm in 2.5 mm plate.

    Cone depth = (10.5 - 4.5) / (2 * tan(45 deg)) = 3.0 mm > plate thickness 2.5 mm, so only the cone remains.
    Formula:
      - Top cone radius r_cs = 10.5 / 2 = 5.25 mm.
      - Edge distance = e (required: EDGE_FACTOR * 4.5 = 6.75 mm).
      - Minimum wall thickness (at top of cone) = e - r_cs = e - 5.25 mm (required: 1.0 mm -> critical e = 6.25 mm).
    """
    d = 4.5
    cs_d = 10.5
    r_cs = cs_d / 2.0
    req_edge = EDGE_FACTOR * d  # 6.75 mm

    def build(e: float, rot_deg: float = 0.0) -> list[dict]:
        cmds = [
            _cmd("solid.box", length=60, width=40, height=2.5, corner=[0, 0, 0], body_name="B"),
            _cmd("solid.hole", position=[e, 20, 2.5], direction=[0, 0, -1],
                 diameter=d, type="countersink", cs_diameter=cs_d, cs_angle=90),
        ]
        if rot_deg:
            cmds.append(_rot("B", rot_deg))
        return cmds

    return [
        # e = 7.0 -> edge = 7.0 >= 6.75 (just above, ok)
        Case("csink_bare_edge_above", "csink_bare", "hole_edge_distance", 7.0, req_edge, build(7.0)),
        # e = 6.5 -> edge = 6.5 < 6.75 (just below, fail)
        Case("csink_bare_edge_below", "csink_bare", "hole_edge_distance", 6.5, req_edge, build(6.5)),
        # e = 6.4 -> wall at cone top = 6.4 - 5.25 = 1.15 mm >= 1.0 (just above, ok)
        Case("csink_bare_wall_above", "csink_bare", "min_wall_thickness", 6.4 - r_cs, MIN_WALL, build(6.4)),
        # e = 6.0 -> wall at cone top = 6.0 - 5.25 = 0.75 mm < 1.0 (just below, fail)
        Case("csink_bare_wall_below", "csink_bare", "min_wall_thickness", 6.0 - r_cs, MIN_WALL, build(6.0)),
        # e = 6.0 rotated 30 deg -> wall = 0.75 mm < 1.0 (fail)
        Case("csink_bare_rot30_wall_below", "csink_bare", "min_wall_thickness", 6.0 - r_cs, MIN_WALL, build(6.0, rot_deg=30)),
    ]


def _series_csink_bore() -> list[Case]:
    """Countersink WITH remaining cylindrical bore: Ø 4.5 mm hole, 90 deg countersink.

    Two geometries:
      - Edge-distance cases: cs_diameter = 10.5 mm (cone depth 3.0 mm) in 6.0 mm plate (3.0 mm bore left).
        Edge distance = e (required: 1.5 * 4.5 = 6.75 mm).
      - Wall-thickness cases (#510): cs_diameter = 14.4 mm (r_cs = 7.2 mm, cone depth 4.95 mm) in 8.0 mm plate
        (3.05 mm bore left). Edge distance e >= 8.0 > 6.75 is ok, while true minimum wall at top of cone is
        e - r_cs = e - 7.2 mm (required: 1.0 mm -> critical e = 8.2 mm).
    """
    d = 4.5
    req_edge = EDGE_FACTOR * d  # 6.75 mm

    def build(e: float, cs_d: float, H: float, rot_deg: float = 0.0) -> list[dict]:
        cmds = [
            _cmd("solid.box", length=60, width=40, height=H, corner=[0, 0, 0], body_name="B"),
            _cmd("solid.hole", position=[e, 20, H], direction=[0, 0, -1],
                 diameter=d, type="countersink", cs_diameter=cs_d, cs_angle=90),
        ]
        if rot_deg:
            cmds.append(_rot("B", rot_deg))
        return cmds

    r_cs_wide = 14.4 / 2.0  # 7.2 mm
    return [
        # e = 7.0 -> edge = 7.0 >= 6.75 (just above, ok)
        Case("csink_bore_edge_above", "csink_bore", "hole_edge_distance", 7.0, req_edge, build(7.0, 10.5, 6.0)),
        # e = 6.5 -> edge = 6.5 < 6.75 (just below, fail)
        Case("csink_bore_edge_below", "csink_bore", "hole_edge_distance", 6.5, req_edge, build(6.5, 10.5, 6.0)),
        # e = 8.4 -> wall at cone top = 8.4 - 7.2 = 1.2 mm >= 1.0 (just above, ok)
        Case("csink_bore_wall_above", "csink_bore", "min_wall_thickness", 8.4 - r_cs_wide, MIN_WALL, build(8.4, 14.4, 8.0)),
        # e = 8.0 -> wall at cone top = 8.0 - 7.2 = 0.8 mm < 1.0 (just below, fail)
        Case("csink_bore_wall_below", "csink_bore", "min_wall_thickness", 8.0 - r_cs_wide, MIN_WALL, build(8.0, 14.4, 8.0)),
        # e = 8.0 rotated 30 deg -> wall = 0.8 mm < 1.0 (fail)
        Case("csink_bore_rot30_wall_below", "csink_bore", "min_wall_thickness", 8.0 - r_cs_wide, MIN_WALL, build(8.0, 14.4, 8.0, rot_deg=30)),
    ]


# ---------------------------------------------------------------------------
# Series 4: Boss and lug with rib (sharp, fillet, chamfer)
# ---------------------------------------------------------------------------

def _series_boss_rib() -> list[Case]:
    """Boss Ø D on 60 x 60 x 4 mm base plate (centered at 0,0) with radial rib along +X (length 30 mm).

    Hole Ø 6 mm through boss center (0, 0).
    Formulas:
      - Boss wall thickness = D / 2 - d / 2 = D / 2 - 3.0 mm (required: 1.0 mm -> critical D = 8.0 mm).
      - Hole edge distance = 30.0 mm (to base plate / rib far edge; seam, fillet or chamfer at boss-rib
        junction is not a breakout edge; required: 1.5 * 6 = 9.0 mm).
    """
    d = 6.0
    r = d / 2.0
    req_edge = EDGE_FACTOR * d  # 9.0 mm

    def build(D: float, rw: float, seam: str, blend: float = 0.0, rot_deg: float = 0.0) -> list[dict]:
        R = D / 2.0
        sx = math.sqrt(R * R - (rw / 2.0) ** 2)
        cmds = [
            _cmd("solid.box", length=60, width=60, height=4, corner=[-30, -30, 0], body_name="B"),
            _cmd("solid.cylinder", base=[0, 0, 4], diameter=D, height=12, operation="join"),
            _cmd("solid.box", length=30, width=rw, height=12, corner=[0, -rw / 2.0, 4], operation="join"),
        ]
        if seam == "fillet":
            cmds.append(_cmd("solid.fillet", edges=[[sx, rw / 2.0, 10], [sx, -rw / 2.0, 10]], radius=blend))
        elif seam == "chamfer":
            cmds.append(_cmd("solid.chamfer", edges=[[sx, rw / 2.0, 10], [sx, -rw / 2.0, 10]], distance=blend))
        cmds.append(_cmd("solid.hole", position=[0, 0, 16], direction=[0, 0, -1], diameter=d))
        if rot_deg:
            cmds.append(_rot("B", rot_deg))
        return cmds

    return [
        # Sharp rib, D = 8.4 -> wall = 4.2 - 3.0 = 1.2 mm >= 1.0 (just above, ok)
        Case("boss_rib_sharp_wall_above", "boss_rib", "min_wall_thickness", 8.4 / 2.0 - r, MIN_WALL, build(8.4, 3.0, "sharp")),
        # Sharp rib, D = 7.6 -> wall = 3.8 - 3.0 = 0.8 mm < 1.0 (just below, fail)
        Case("boss_rib_sharp_wall_below", "boss_rib", "min_wall_thickness", 7.6 / 2.0 - r, MIN_WALL, build(7.6, 3.0, "sharp")),
        # Filleted rib, D = 12, rw = 4, R = 1.5 -> edge = 30.0 mm >= 9.0 (ok)
        Case("boss_rib_fillet_edge", "boss_rib", "hole_edge_distance", 30.0, req_edge, build(12.0, 4.0, "fillet", 1.5)),
        # Chamfered rib, D = 12, rw = 4, c = 1.5 -> edge = 30.0 mm >= 9.0 (ok; #518)
        Case("boss_rib_chamfer_edge", "boss_rib", "hole_edge_distance", 30.0, req_edge, build(12.0, 4.0, "chamfer", 1.5)),
        # Narrow chamfered rib, D = 12, rw = 3, c = 1.0 -> edge = 30.0 mm >= 9.0 (ok)
        Case("boss_rib_narrow_chamfer_edge", "boss_rib", "hole_edge_distance", 30.0, req_edge, build(12.0, 3.0, "chamfer", 1.0)),
        # Filleted rib, D = 7.6, rw = 3, R = 1.0, rotated 30 deg -> wall = 0.8 mm < 1.0 (fail)
        Case("boss_rib_fillet_rot30_wall_below", "boss_rib", "min_wall_thickness", 7.6 / 2.0 - r, MIN_WALL, build(7.6, 3.0, "fillet", 1.0, rot_deg=30)),
    ]


def _series_lug_rib() -> list[Case]:
    """Lug/eye Ø D (height 10 mm) with arm/rib of length 35 mm along +X, hole Ø 8 mm at (0, 0).

    Formulas:
      - Eye wall thickness = D / 2 - d / 2 = D / 2 - 4.0 mm (required: 1.0 mm -> critical D = 10.0 mm).
      - Hole edge distance = 35.0 mm (far end of arm; eye-arm junction is not a breakout edge;
        required: 1.5 * 8 = 12.0 mm).
    """
    d = 8.0
    r = d / 2.0
    req_edge = EDGE_FACTOR * d  # 12.0 mm

    def build(D: float, rw: float, seam: str, blend: float = 0.0, rot_deg: float = 0.0) -> list[dict]:
        R = D / 2.0
        sx = math.sqrt(R * R - (rw / 2.0) ** 2)
        cmds = [
            _cmd("solid.cylinder", base=[0, 0, 0], diameter=D, height=10, body_name="B"),
            _cmd("solid.box", length=35, width=rw, height=10, corner=[0, -rw / 2.0, 0], operation="join"),
        ]
        if seam == "fillet":
            cmds.append(_cmd("solid.fillet", edges=[[sx, rw / 2.0, 5], [sx, -rw / 2.0, 5]], radius=blend))
        elif seam == "chamfer":
            cmds.append(_cmd("solid.chamfer", edges=[[sx, rw / 2.0, 5], [sx, -rw / 2.0, 5]], distance=blend))
        cmds.append(_cmd("solid.hole", position=[0, 0, 10], direction=[0, 0, -1], diameter=d))
        if rot_deg:
            cmds.append(_rot("B", rot_deg))
        return cmds

    return [
        # Sharp arm, D = 10.4 -> wall = 5.2 - 4.0 = 1.2 mm >= 1.0 (just above, ok)
        Case("lug_rib_sharp_wall_above", "lug_rib", "min_wall_thickness", 10.4 / 2.0 - r, MIN_WALL, build(10.4, 6.0, "sharp")),
        # Sharp arm, D = 9.6 -> wall = 4.8 - 4.0 = 0.8 mm < 1.0 (just below, fail)
        Case("lug_rib_sharp_wall_below", "lug_rib", "min_wall_thickness", 9.6 / 2.0 - r, MIN_WALL, build(9.6, 6.0, "sharp")),
        # Filleted arm, D = 16, rw = 8, R = 2.0 -> edge = 35.0 mm >= 12.0 (ok)
        Case("lug_rib_fillet_edge", "lug_rib", "hole_edge_distance", 35.0, req_edge, build(16.0, 8.0, "fillet", 2.0)),
        # Chamfered arm, D = 16, rw = 8, c = 2.0 -> edge = 35.0 mm >= 12.0 (ok; #518)
        Case("lug_rib_chamfer_edge", "lug_rib", "hole_edge_distance", 35.0, req_edge, build(16.0, 8.0, "chamfer", 2.0)),
        # Filleted arm, D = 9.6, rw = 6, R = 1.0 -> wall = 4.8 - 4.0 = 0.8 mm < 1.0 (fail)
        Case("lug_rib_fillet_wall_below", "lug_rib", "min_wall_thickness", 9.6 / 2.0 - r, MIN_WALL, build(9.6, 6.0, "fillet", 1.0)),
        # Chamfered arm rotated 30 deg, D = 16, rw = 8, c = 2.0 -> edge = 35.0 mm >= 12.0 (ok; #518)
        Case("lug_rib_chamfer_rot30_edge", "lug_rib", "hole_edge_distance", 35.0, req_edge, build(16.0, 8.0, "chamfer", 2.0, rot_deg=30)),
    ]


# ---------------------------------------------------------------------------
# Series 5: Groove beside hole (straight groove in plate + hub keyway)
# ---------------------------------------------------------------------------

def _series_groove() -> list[Case]:
    """Groove beside a hole: blind groove in 60 x 40 x 10 mm plate + hub with keyway.

    Formulas:
      - Plate groove: through-hole Ø 6 mm (r = 3.0) at (30, 20); straight blind groove (6 x 24 x 6 mm)
        with near side wall at x = 30 + e:
          edge distance = e (required: 1.5 * 6 = 9.0 mm).
          wall thickness between hole and groove = e - r = e - 3.0 mm (required: 1.0 mm -> critical e = 4.0 mm).
      - Hub keyway: hub Ø 20 mm (R = 10.0), bore Ø 12 mm (r = 6.0), keyway width 4 mm milled to x = 9.2 mm:
          thinnest wall at the keyway's corners (9.2, +-2) = R - hypot(9.2, 2) = 0.585 mm < 1.0 mm (fail).
    """
    d = 6.0
    r = d / 2.0
    req_edge = EDGE_FACTOR * d  # 9.0 mm

    def build_plate(e: float, rot_deg: float = 0.0) -> list[dict]:
        cmds = [
            _cmd("solid.box", length=60, width=40, height=10, corner=[0, 0, 0], body_name="B"),
            _cmd("solid.box", length=6, width=24, height=6, corner=[30 + e, 8, 4], operation="cut"),
            _cmd("solid.hole", position=[30, 20, 10], direction=[0, 0, -1], diameter=d),
        ]
        if rot_deg:
            cmds.append(_rot("B", rot_deg))
        return cmds

    hub_keyway_cmds = [
        _cmd("solid.cylinder", base=[0, 0, 0], axis=[0, 0, 1], diameter=20, height=20, body_name="B"),
        _cmd("solid.hole", position=[0, 0, 20], direction=[0, 0, -1], diameter=12),
        _cmd("solid.box", length=5.2, width=4, height=22, corner=[4.0, -2, -1], operation="cut"),
    ]

    return [
        # e = 9.2 -> edge = 9.2 mm >= 9.0 (just above, ok)
        Case("groove_plate_edge_above", "groove", "hole_edge_distance", 9.2, req_edge, build_plate(9.2)),
        # e = 8.8 -> edge = 8.8 mm < 9.0 (just below, fail)
        Case("groove_plate_edge_below", "groove", "hole_edge_distance", 8.8, req_edge, build_plate(8.8)),
        # e = 4.2 -> wall = 4.2 - 3.0 = 1.2 mm >= 1.0 (just above, ok)
        Case("groove_plate_wall_above", "groove", "min_wall_thickness", 4.2 - r, MIN_WALL, build_plate(4.2)),
        # e = 3.8 -> wall = 3.8 - 3.0 = 0.8 mm < 1.0 (just below, fail)
        Case("groove_plate_wall_below", "groove", "min_wall_thickness", 3.8 - r, MIN_WALL, build_plate(3.8)),
        # e = 3.8 rotated 30 deg -> wall = 0.8 mm < 1.0 (fail)
        Case("groove_plate_rot30_wall_below", "groove", "min_wall_thickness", 3.8 - r, MIN_WALL, build_plate(3.8, rot_deg=30)),
        # Hub D = 20 (R = 10), bore d = 12, keyway floor at x = 9.2, corners at y = +-2 -> wall = 10.0 - hypot(9.2, 2.0) = 0.585 mm < 1.0 (fail)
        Case("groove_hub_keyway_wall_below", "groove", "min_wall_thickness", 10.0 - math.hypot(9.2, 2.0), MIN_WALL, hub_keyway_cmds),
    ]


# ---------------------------------------------------------------------------
# Series 6: Threaded hole milled down afterwards
# ---------------------------------------------------------------------------

def _series_thread_milled() -> list[Case]:
    """M8 threaded hole (tap drill 6.8 mm, required engagement 1.5 * 8 = 12.0 mm) milled afterwards.

    Formulas:
      - Blind M8 drilled depth0 = 18.0 mm from z = 25 down into a 40 x 40 x 25 mm block;
        top milled off by `cut` mm:
          remaining thread depth = depth0 - cut = 18.0 - cut mm (critical cut = 6.0 mm).
      - Through M8 in 40 x 40 x 16 mm block, bottom milled off by 4.5 mm:
          remaining thread depth = 16.0 - 4.5 = 11.5 mm < 12.0 mm (fail).
    """
    d_nom = 8.0
    tap_d = 6.8
    req_depth = THREAD_FACTOR * d_nom  # 12.0 mm
    depth0 = 18.0

    def build_top_milled(cut: float, rot_deg: float = 0.0) -> list[dict]:
        cmds = [
            _cmd("solid.box", length=40, width=40, height=25, corner=[0, 0, 0], body_name="B"),
            _cmd("solid.hole", position=[20, 20, 25], direction=[0, 0, -1], diameter=tap_d, depth=depth0, thread="M8"),
            _cmd("solid.box", length=44, width=44, height=cut + 1.0, corner=[-2, -2, 25.0 - cut], operation="cut"),
        ]
        if rot_deg:
            cmds.append(_rot("B", rot_deg, axis=(1.0, 0.0, 0.0)))
        return cmds

    bottom_milled = [
        _cmd("solid.box", length=40, width=40, height=16, corner=[0, 0, 0], body_name="B"),
        _cmd("solid.hole", position=[20, 20, 16], direction=[0, 0, -1], diameter=tap_d, thread="M8"),
        _cmd("solid.box", length=44, width=44, height=5.5, corner=[-2, -2, -1.0], operation="cut"),
    ]

    return [
        # cut = 2.0 -> rem = 16.0 mm >= 12.0 (ok)
        Case("thread_milled_far_above", "thread_milled", "thread_depth", depth0 - 2.0, req_depth, build_top_milled(2.0)),
        # cut = 5.5 -> rem = 12.5 mm >= 12.0 (just above, ok)
        Case("thread_milled_above", "thread_milled", "thread_depth", depth0 - 5.5, req_depth, build_top_milled(5.5)),
        # cut = 6.5 -> rem = 11.5 mm < 12.0 (just below, fail)
        Case("thread_milled_below", "thread_milled", "thread_depth", depth0 - 6.5, req_depth, build_top_milled(6.5)),
        # cut = 10.0 -> rem = 8.0 mm < 12.0 (fail)
        Case("thread_milled_shallow", "thread_milled", "thread_depth", depth0 - 10.0, req_depth, build_top_milled(10.0)),
        # through 16 mm minus 4.5 mm from bottom -> rem = 11.5 mm < 12.0 (fail)
        Case("thread_milled_bottom_below", "thread_milled", "thread_depth", 16.0 - 4.5, req_depth, bottom_milled),
        # cut = 6.5 rotated 30 deg -> rem = 11.5 mm < 12.0 (fail)
        Case("thread_milled_rot30_below", "thread_milled", "thread_depth", depth0 - 6.5, req_depth, build_top_milled(6.5, rot_deg=30)),
    ]


SERIES_BUILDERS = {
    "plate_edge": _series_plate_edge,
    "plate_corner": _series_plate_corner,
    "plate_slope": _series_plate_slope,
    "rod_axial": _series_rod_axial,
    "rod_cross": _series_rod_cross,
    "rod_eccentric": _series_rod_eccentric,
    "csink_bare": _series_csink_bare,
    "csink_bore": _series_csink_bore,
    "boss_rib": _series_boss_rib,
    "lug_rib": _series_lug_rib,
    "groove": _series_groove,
    "thread_milled": _series_thread_milled,
}


def all_cases(selected_series: list[str] | None = None) -> list[Case]:
    names = selected_series or list(SERIES_BUILDERS)
    cases: list[Case] = []
    for name in names:
        cases.extend(SERIES_BUILDERS[name]())
    return cases


def _known_entry(case_id: str, engine_version: tuple | None) -> dict | None:
    entry = KNOWN.get(case_id)
    if entry is None:
        return None
    min_eng = entry.get("min_engine")
    if min_eng is not None:
        if engine_version is None or engine_version < min_eng:
            return None
    return entry


def _extract_actual(result: dict, rule: str) -> tuple[str, float | None]:
    rule_data = result["rules"][rule]
    status = rule_data["status"]
    vals = [float(f["value"]) for f in rule_data.get("findings", []) if f.get("value") is not None]
    actual_val = min(vals) if vals else None
    return status, actual_val


def _fmt_val(val: float | None, verdict: str) -> str:
    if val is None:
        return f"{'-':>7} ({verdict:4})"
    return f"{val:7.2f} ({verdict:4})"


def run_cases(cases: list[Case]) -> int:
    known_ids = {c.case_id for c in all_cases()}
    stale_known = sorted(set(KNOWN) - known_ids)
    if stale_known:
        print(f"ERROR: KNOWN references unknown case(s): {', '.join(stale_known)}", file=sys.stderr)
        return 1

    t0 = time.monotonic()
    ok_count = 0
    known_count = 0
    fail_count = 0
    engine_version = None

    print(f"{'Case':34} {'Rule':19} {'Soll':14} {'Ist':14} Urteil")
    print("-" * 102)

    with Session() as session:
        engine_version = session.engine_version
        for case in cases:
            cp = session.cmd("edit.checkpoint", {})["checkpoint"]
            try:
                session.batch(case.commands)
                result = design_rules.check(session, profile=PROFILE, verbose=True)
                act_verdict, act_val = _extract_actual(result, case.rule)
            finally:
                session.cmd("edit.restore_checkpoint", {"checkpoint": cp})

            exp_verdict = case.expected_verdict
            verdict_ok = act_verdict == exp_verdict
            value_ok = act_val is not None and abs(act_val - case.expected_value) <= VAL_TOL
            matched = verdict_ok and value_ok

            known = _known_entry(case.case_id, engine_version)
            if known is not None:
                if matched:
                    urteil = f"FAIL (aus KNOWN entfernen: {known['issue']})"
                    fail_count += 1
                elif act_verdict != known["actual"][1] or act_val is None or abs(act_val - known["actual"][0]) > VAL_TOL:
                    urteil = f"FAIL (known {known['issue']} changed, was {known['actual'][0]} {known['actual'][1]})"
                    fail_count += 1
                else:
                    urteil = f"known ({known['issue']})"
                    known_count += 1
            elif matched:
                urteil = "ok"
                ok_count += 1
            else:
                reasons = []
                if not verdict_ok:
                    reasons.append(f"verdict {act_verdict}!={exp_verdict}")
                if not value_ok:
                    reasons.append(f"val {act_val}!={case.expected_value:.2f}")
                urteil = "FAIL (" + ", ".join(reasons) + ")"
                fail_count += 1

            print(
                f"{case.case_id:34} {case.rule:19} "
                f"{_fmt_val(case.expected_value, exp_verdict):14} "
                f"{_fmt_val(act_val, act_verdict):14} {urteil}"
            )

    elapsed = time.monotonic() - t0
    eng_str = ".".join(map(str, engine_version)) if engine_version else "unknown"
    print("-" * 102)
    print(
        f"Total: {len(cases)} cases | {ok_count} ok, {known_count} known, {fail_count} FAIL "
        f"| SolidCraft {eng_str} | {elapsed:.2f} s"
    )
    return 0 if fail_count == 0 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check design_rules.check verdicts and values against formula-computed expectations."
    )
    parser.add_argument(
        "series",
        nargs="*",
        help=f"Series to run (default: all). Available: {', '.join(SERIES_BUILDERS)}",
    )
    args = parser.parse_args(argv)

    unknown = [s for s in args.series if s not in SERIES_BUILDERS]
    if unknown:
        print(
            f"Unknown series: {', '.join(unknown)}. Available: {', '.join(SERIES_BUILDERS)}",
            file=sys.stderr,
        )
        return 1

    return run_cases(all_cases(args.series or None))


if __name__ == "__main__":
    sys.exit(main())

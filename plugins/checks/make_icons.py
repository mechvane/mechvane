#!/usr/bin/env python3
"""Generate the ribbon icons of the checks plugin (#362) into mechvane-checks/icons/.

SolidCraft's icon subset (docs/plugins.md, "Icons and pictures"): viewBox 0 0 64 64, absolute M L C Q A Z paths,
colours only from the icon palette (`source` values) or currentColor, no text/raster/transform/style. The style
follows SolidCraft's own model icons (ink outline 2.55, grey passive faces, blue accent for the measured thing).
  python3 plugins/checks/make_icons.py          # write the SVGs and validate them
  python3 plugins/checks/make_icons.py --check  # validate the committed SVGs only (the tests import validate())
"""
import math, re, sys
import xml.etree.ElementTree as ET
from pathlib import Path

OUT = Path(__file__).resolve().parent / "mechvane-checks" / "icons"
INK, P1, P2, P3 = "#34465b", "#e2e8ef", "#b8c3cf", "#8e9faf"
A1, A2, A3, GAP = "#b9ddf8", "#328bd3", "#236ead", "#ffffff"
PALETTE = {INK, P1, P2, P3, A1, A2, A3, GAP, "#6f879c"}
SW = 'stroke-width="2.55" stroke-linejoin="round" stroke-linecap="round"'


def shape(d, fill, stroke=INK, w=None):
    s = f' stroke="{stroke}" {SW}' if stroke else ""
    if w and stroke:
        s = s.replace("2.55", str(w))
    return f'  <path d="{d}" fill="{fill}"{s}/>'


def line(d, stroke=INK, w=None):
    return shape(d, "none", stroke, w)


def circle_path(cx, cy, r):
    return f"M{cx - r} {cy}A{r} {r} 0 1 0 {cx + r} {cy}A{r} {r} 0 1 0 {cx - r} {cy}Z"


def dim_h(x1, x2, y, tick=4):
    """Blue dimension: line with end ticks."""
    return [line(f"M{x1} {y}L{x2} {y}", A3), line(f"M{x1} {y - tick}L{x1} {y + tick}", A3), line(f"M{x2} {y - tick}L{x2} {y + tick}", A3)]


def dim_v(x, y1, y2, tick=4):
    return [line(f"M{x} {y1}L{x} {y2}", A3), line(f"M{x - tick} {y1}L{x + tick} {y1}", A3), line(f"M{x - tick} {y2}L{x + tick} {y2}", A3)]


def gear(cx, cy, r_out, r_in, teeth):
    pts = []
    for i in range(teeth):
        a0 = 2 * math.pi * i / teeth
        step = 2 * math.pi / teeth
        for frac, r in ((0.0, r_in), (0.18, r_in), (0.30, r_out), (0.62, r_out), (0.74, r_in)):
            a = a0 + frac * step
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return "M" + "L".join(f"{x:.2f} {y:.2f}" for x, y in pts) + "Z"


ICONS = {}

# hole near the edge of a plate (top view) with the distance to the edge measured in blue
ICONS["hole_edge_distance"] = [
    shape("M6 14L58 14L58 46L6 46Z", P1),
    shape(circle_path(38, 30, 8), P3),
    *dim_h(46, 58, 54),
    line("M46 30L46 50", A3, 1.5), line("M58 46L58 50", A3, 1.5),
]
# blind hole in a block (side section) with its depth measured in blue
ICONS["hole_depth_ratio"] = [
    shape("M10 8L54 8L54 56L10 56Z", P1),
    shape("M26 8L38 8L38 40L26 40Z", P3),
    *dim_v(46, 8, 40),
    line("M32 40L32 48", A3, 1.5),
]
# horizontal hole through a block, arrow shows the build direction
ICONS["horizontal_hole"] = [
    shape("M6 10L58 10L58 42L6 42Z", P1),
    shape("M6 20L58 20L58 32L6 32Z", P3),
    line("M32 60L32 48", A3, 3.2), line("M25 54L32 47L39 54", A3, 3.2),
]
# countersunk hole in a plate (section) with the countersink highlighted
ICONS["countersink_clearance"] = [
    shape("M6 12L58 12L58 52L6 52Z", P1),
    shape("M18 12L46 12L38 26L38 52L26 52L26 26Z", A1),
    line("M18 12L26 26", A3, 3.2), line("M46 12L38 26", A3, 3.2),
]
# hollow part: the wall between outer and inner contour is measured in blue
ICONS["min_wall_thickness"] = [
    shape("M6 8L58 8L58 56L6 56Z", P2),
    shape("M20 22L44 22L44 42L20 42Z", GAP),
    *dim_h(6, 20, 32),
    line("M6 32L20 32", A3, 3.2),
]
# pocket with rounded corners (top view), one corner radius highlighted
ICONS["pocket_corner_radius"] = [
    shape("M6 8L58 8L58 56L6 56Z", P1),
    shape("M26 20L42 20A8 8 0 0 1 50 28L50 36A8 8 0 0 1 42 44L26 44A8 8 0 0 1 18 36L18 28A8 8 0 0 1 26 20Z", P3),
    line("M42 20A8 8 0 0 1 50 28", A3, 4.2),
]
# FDM layers growing under a nozzle
ICONS["printability"] = [
    shape("M8 50L56 50L56 56L8 56Z", P2),
    shape("M12 44L52 44L52 50L12 50Z", P2),
    shape("M16 38L48 38L48 44L16 44Z", P1),
    shape("M20 32L44 32L44 38L20 38Z", P1),
    shape("M20 6L44 6L44 14L35 24L29 24L20 14Z", A2),
    line("M29 24L29 32", A3, 3.2), line("M35 24L35 32", A3, 3.2),
]
# T-slot: the cavity is wider than its opening (undercut), highlighted
ICONS["undercut"] = [
    shape("M6 10L58 10L58 54L6 54Z", P1),
    shape("M58 26L46 26L46 18L24 18L24 46L46 46L46 38L58 38Z", A1),
    line("M46 26L46 18L24 18L24 46L46 46L46 38", A3, 3.2),
]
# threaded blind hole in a block (section): thread flanks as teeth, engagement depth measured in blue
ICONS["thread_depth"] = [
    shape("M10 8L54 8L54 56L10 56Z", P1),
    shape("M24 8L40 8L40 42L24 42Z", P3),
    line("M24 16L28 18M24 24L28 26M24 32L28 34M40 16L36 18M40 24L36 26M40 32L36 34", INK, 1.5),
    *dim_v(48, 8, 42),
    line("M32 42L32 50", A3, 1.5),
]
# heat-set insert (knurled brass sleeve) in a pilot hole, section
ICONS["heat_set_insert"] = [
    shape("M10 8L54 8L54 56L10 56Z", P1),
    shape("M22 8L42 8L42 44L22 44Z", P3),
    shape("M25 12L39 12L39 40L25 40Z", A1),
    line("M25 12L25 40M39 12L39 40", A3, 3.2),
    line("M29 20L35 20M29 28L35 28M29 36L35 36", INK, 1.5),
]
# checklist: two passed rows, one failed
ICONS["all_rules"] = [
    shape("M14 6L50 6L50 58L14 58Z", P1),
    line("M20 17L24 21L31 12", A3, 3.2), line("M36 17L44 17"),
    line("M20 32L24 36L31 27", A3, 3.2), line("M36 32L44 32"),
    line("M20 43L28 51M28 43L20 51", INK, 3.2), line("M36 47L44 47"),
]
# group icons
ICONS["group_holes"] = [
    shape("M6 14L58 14L58 50L6 50Z", P1),
    shape(circle_path(21, 32, 7), P3), shape(circle_path(43, 32, 7), P3),
    line("M28 32L36 32", A3, 3.2),
]
ICONS["group_walls"] = [
    shape("M10 6L28 6L28 38L56 38L56 58L10 58Z", P2),
    *dim_v(46, 38, 58),
    line("M46 38L46 58", A3, 3.2),
]
ICONS["group_manufacturing"] = [
    shape(gear(32, 32, 26, 20, 8), P2),
    shape(circle_path(32, 32, 8), GAP),
    line(circle_path(32, 32, 8), A3, 3.2),
]


def svg(title, body):
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">\n  <title>%s</title>\n%s\n</svg>\n'
            % (title, "\n".join(body)))


def validate(path):
    """The checks SolidCraft applies to a plugin icon (lint_icons.py subset)."""
    errs = []
    if path.stat().st_size > 64 * 1024:
        errs.append("larger than 64 KiB")
    root = ET.parse(path).getroot()
    if root.get("viewBox") != "0 0 64 64":
        errs.append("viewBox must be 0 0 64 64")
    ok_tags = {"svg", "title", "path", "circle", "defs", "mask", "clipPath", "g"}
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if tag not in ok_tags:
            errs.append(f"element <{tag}> not allowed")
        for a in ("transform", "style", "class"):
            if el.get(a):
                errs.append(f"{a} attribute on <{tag}>")
        if tag == "path" and not re.fullmatch(r"[MLCQAZ0-9 .\-]+", el.get("d", "")):
            errs.append("path data may use only absolute M L C Q A Z")
        for k in ("fill", "stroke"):
            v = el.get(k)
            if v in (None, "none", "currentColor"):
                continue
            if v.lower() not in PALETTE:
                errs.append(f'{k}="{v}" is not a palette colour')
        if el.get("stroke") not in (None, "none") and not el.get("stroke-width"):
            errs.append("stroke without stroke-width")
    return errs


def main(argv):
    if "--check" not in argv:
        OUT.mkdir(parents=True, exist_ok=True)
        for name, body in ICONS.items():
            (OUT / f"{name}.svg").write_text(svg(name.replace("_", " ").capitalize(), body), encoding="utf-8")
    bad = 0
    files = sorted(OUT.glob("*.svg"))
    for f in files:
        for e in validate(f):
            print(f"{f.name}: {e}")
            bad += 1
    if len(files) > 64:
        print("more than 64 images"); bad += 1
    print(f"{len(files)} icons, {bad} problem(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

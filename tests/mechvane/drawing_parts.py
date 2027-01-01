"""Three parts with their drawings for `drawing_check_checks` (#544): a plate, a turned shaft and a bracket, each dimensioned in full. `build(session, name)`
builds one; every dimension and note is there for a reason, so that leaving out any one of them must show."""
import math

from mechvane.solidcraft import SolidCraftError

Q = math.sqrt(0.5)


def _sketch(points, origin, x, y, closed=True):
    return [("sketch.create", {"plane": {"origin": origin, "x_dir": x, "y_dir": y}, "name": "Profile"}),
            ("sketch.line", {"points": points, "closed": closed}), ("sketch.finish", {})]


def _hole_points(points, origin, name):
    return [("sketch.create", {"plane": {"origin": origin, "x_dir": [1, 0, 0], "y_dir": [0, 1, 0]}, "name": name})] \
        + [("sketch.point", {"point": p}) for p in points] + [("sketch.finish", {})]


def _centre(*point):
    return {"centre": {"point": list(point)}}


def _dim(view, kind, offset=10, **more):
    return ("drawing.dimension.add", {"view": view, "kind": kind, "offset_mm": offset, **more})


def _linear(view, a, b, direction, offset=10):
    return _dim(view, {"linear": {"a": a, "b": b, "direction": direction}}, offset)


def _faces(view, a, b, direction, offset=10):
    return _dim(view, {"faces": {"a": {"point": a}, "b": {"point": b}, "direction": direction}}, offset)


def _base(view, at):
    return ("drawing.view.base", {"sheet": "Sheet 1", "view": view.lower(), "scale": "1:1", "position_mm": at, "visual_style": "visible_hidden"}, view)


def _below(parent, at):
    return ("drawing.view.projected", {"parent": parent, "side": "below", "place": {"aligned": at}}, "Below")


def _note(view, point, text, at):
    return ("drawing.note.add", {"anchor": {"edge": {"view": view, "edge": {"point": point}}}, "at": at, "content": text})


def plate():
    model = [("solid.box", {"length": 120, "width": 80, "height": 15, "corner": [0, 0, 0], "body_name": "Plate"}),
             ("solid.hole", {"position": [60, 40, 15], "diameter": 20, "depth": 15, "name": "Bore"}),
             *_hole_points([[15, 15], [105, 15], [105, 65], [15, 65]], [0, 0, 15], "At M6"),
             ("solid.hole", {"sketch": "At M6", "type": "counterbore", "diameter": 6.6, "depth": 15, "cb_diameter": 11, "cb_depth": 6.4, "name": "For M6"}),
             *_hole_points([[84, 40], [60, 64], [36, 40], [60, 16]], [0, 0, 15], "At M4"),
             ("solid.hole", {"sketch": "At M4", "type": "countersink", "diameter": 4.5, "depth": 15, "cs_diameter": 8.4, "cs_angle": 90, "name": "For M4"})]
    d = 4.2 * Q
    sheet = [_base("Top", [150, 190]),
             _below("Top", 95),
             ("drawing.center_circle.add", {"view": "Top", "holes": [{"point": [x + d, y + d, 15]} for x, y in ((84, 40), (60, 64), (36, 40), (60, 16))],
                                             "overshoot_mm": 2}, "Circle"),
             _dim("Top", {"overall": {"body": "Plate", "direction": "horizontal"}}, 12), _dim("Top", {"overall": {"body": "Plate", "direction": "vertical"}}, 34),
             _dim("Below", {"overall": {"body": "Plate", "direction": "vertical"}}),
             _linear("Top", _centre(20.5, 15, 15), _centre(110.5, 15, 15), "horizontal", -47), _linear("Top", _centre(110.5, 15, 15), _centre(110.5, 65, 15), "vertical", -20),
             _linear("Top", {"point": [0, 0, 15]}, _centre(20.5, 15, 15), "horizontal", -18), _linear("Top", {"point": [0, 0, 15]}, _centre(20.5, 15, 15), "vertical", -8),
             _linear("Top", {"point": [0, 0, 15]}, _centre(70, 40, 15), "horizontal", -22), _linear("Top", {"point": [0, 0, 15]}, _centre(70, 40, 15), "vertical", 24),
             _dim("Top", {"radial": {"edge": {"point": [60 - 10 * Q, 40 - 10 * Q, 15]}, "diameter": True}}, 25), ("drawing.dimension.edit", {"dimension": "last", "set": {"text_to_mm": [182, 205]}}),
             _dim("Top", {"pitch": {"circle": "Circle", "diameter": True}}, 20),
             _note("Top", [15 + 5.5 * Q, 65 + 5.5 * Q, 15], "4× ⌀6,60 DURCH\n⌴ ⌀11,00 ↧ 6,40", [-85, 62]), _note("Top", [60 + d, 64 + d, 15], "4× ⌀4,50 DURCH\n⌵ ⌀8,40 × 90°", [35, 62])]
    return model, sheet


def shaft():
    model = [*_sketch([[0, 0], [0, 10], [35, 10], [35, 15], [85, 15], [85, 12.5], [115, 12.5], [115, 0]], [0, 0, 0], [1, 0, 0], [0, 0, 1]),
             ("solid.revolve", {"sketch": "Profile", "axis": "X", "angle": 360, "body_name": "Shaft", "name": "Turned"}),
             ("solid.chamfer", {"edges": [{"point": [0, 0, 10]}], "distance": 1, "name": "Chamfer left"}),
             ("solid.chamfer", {"edges": [{"point": [115, 0, 12.5]}], "distance": 1.5, "name": "Chamfer right"}),
             ("solid.fillet", {"edges": [{"point": [35, 0, 10]}, {"point": [85, 0, 12.5]}], "radius": 2, "name": "Shoulders"}),
             ("sketch.create", {"plane": {"origin": [0, 0, 16], "x_dir": [1, 0, 0], "y_dir": [0, 1, 0]}, "name": "Key"}),
             ("sketch.line", {"points": [[51.5, -4], [68.5, -4]]}), ("sketch.line", {"points": [[68.5, 4], [51.5, 4]]}),
             ("sketch.arc.three_point", {"start": [68.5, -4], "through": [72.5, 0], "end": [68.5, 4]}),
             ("sketch.arc.three_point", {"start": [51.5, 4], "through": [47.5, 0], "end": [51.5, -4]}), ("sketch.finish", {}),
             ("solid.extrude", {"sketch": "Key", "distance": -5, "operation": "cut", "name": "Keyway"})]
    end = {"extreme": {"point": [47.5, 0, 11]}, "side": "low"}
    sheet = [_base("Front", [130, 200]),
             _below("Front", 110),
             ("drawing.view.section", {"parent": "Front", "line": {"kind": "full", "points": [[60, -22], [60, 22]], "arrows": "left"}, "place": {"at": [280, 200]}}, "Cut"),
             ("drawing.center_line.add", {"view": "Below", "a": _centre(0, 9 * Q, 9 * Q), "b": _centre(115, 11 * Q, 11 * Q), "overshoot_mm": 4}),
             *[_dim("Front", {"cylinder": {"face": {"point": p}}}, o) for p, o in (([15, 0, 10], -14), ([42, 0, 15], 16), ([100, 0, 12.5], -14))],
             _dim("Front", {"overall": {"body": "Shaft", "direction": "horizontal"}}, 30),
             _faces("Front", [0, 0, 0], [35, 0, 13.5], "horizontal", 18), _faces("Front", [35, 0, 13.5], [85, 0, 14.75], "horizontal", 18),
             _dim("Front", {"torus": {"face": {"point": [35 - 2 + 2 * Q, 0, 12 - 2 * Q]}}}, 8), _dim("Front", {"torus": {"face": {"point": [85 + 2 - 2 * Q, 0, 14.5 - 2 * Q]}}}, 8),
             _faces("Below", [60, -4, 12.5], [60, 4, 12.5], "vertical", 14),
             _linear("Below", end, {"extreme": {"point": [72.5, 0, 11]}, "side": "high"}, "horizontal", -16),
             _linear("Below", _centre(35, 15 * Q, 15 * Q), end, "horizontal", -24),
             _faces("Cut", [60, 0, -15], [60, 0, 11], "vertical", 16),
             _note("Front", [0.5, 0, 9.5], "1×45°", [-70, -26]), _note("Front", [114.25, 0, 11.75], "1,5×45°", [70, -26])]
    return model, sheet


def bracket():
    model = [*_sketch([[0, 0], [80, 0], [80, 10], [14, 10], [14, 60], [0, 60]], [0, 0, 0], [1, 0, 0], [0, 0, 1]),
             ("solid.extrude", {"sketch": "Profile", "distance": -60, "body_name": "Bracket", "name": "Angle"}),
             ("solid.fillet", {"edges": [{"point": [14, 30, 10]}], "radius": 5, "name": "Corner"}), *_hole_points([[50, 15], [50, 45]], [0, 0, 10], "At M8"),
             ("solid.hole", {"sketch": "At M8", "thread": "M8", "thread_class": "6H", "depth": 10, "name": "M8"}),
             ("solid.hole", {"position": [14, 30, 38], "direction": [-1, 0, 0], "thread": "M6", "thread_class": "6H", "depth": 11, "thread_depth": 8.5, "name": "M6"})]
    m8, m6 = [_centre(53.4, y, 10) for y in (15, 45)], _centre(14, 32.5, 38)
    sheet = [_base("Front", [105, 200]),
             _below("Front", 105),
             ("drawing.view.projected", {"parent": "Front", "side": "right", "place": {"aligned": 205}}, "Side"),
             _dim("Front", {"overall": {"body": "Bracket", "direction": "horizontal"}}, 20), _dim("Front", {"overall": {"body": "Bracket", "direction": "vertical"}}, 20),
             _dim("Below", {"overall": {"body": "Bracket", "direction": "vertical"}}, 20),
             _faces("Front", [0, 30, 40], [14, 10, 50], "horizontal", 12), _faces("Front", [40, 30, 0], [70, 5, 10], "vertical", 12),
             _dim("Front", {"radial": {"edge": {"point": [19 - 5 * Q, 0, 15 - 5 * Q]}}}, 10),
             _linear("Below", {"point": [80, 0, 10]}, m8[0], "horizontal", 12), _linear("Below", {"point": [80, 0, 10]}, m8[0], "vertical", 12), _linear("Below", m8[0], m8[1], "vertical", 20),
             _linear("Side", {"point": [14, 0, 60]}, m6, "horizontal", -13), _linear("Side", {"point": [14, 0, 60]}, m6, "vertical", 12),
             _note("Below", [50 + 3.4 * Q, 45 + 3.4 * Q, 10], "2× M8-6H DURCH", [52, 22]), _note("Side", [14, 30 + 2.5 * Q, 38 + 2.5 * Q], "M6-6H ↧ 8,50\n⌀5,00 ↧ 11,00", [35, 35])]
    return model, sheet


def _box(height=15):
    return ("solid.box", {"length": 120, "width": 80, "height": height, "corner": [0, 0, 0], "body_name": "P"})


def _outer(height=15):
    return [_base("Top", [150, 190]), _below("Top", 95)] + [
        _dim(v, {"overall": {"body": "P", "direction": d}}, 30) for v, d in (("Top", "horizontal"), ("Top", "vertical"), ("Below", "vertical"))]


def _place(x, y, r, z=15, offset=20):
    return [_linear("Top", {"point": [0, 0, z]}, _centre(x + r, y, z), "horizontal", -offset), _linear("Top", {"point": [0, 0, z]}, _centre(x + r, y, z), "vertical", offset)]


def _round(x, y, r, z=15, **more):
    return _dim("Top", {"radial": {"edge": {"point": [x + r * Q, y + r * Q, z]}, "diameter": True}}, 15, **more)


def _said(x, y, r, text, z=15):
    return _note("Top", [x + r * Q, y + r * Q, z], text, [30, 60])


def _hole(x, y, d, depth, name="H", z=15, **more):
    return ("solid.hole", {"position": [x, y, z], "diameter": d, "depth": depth, "name": name, **more})


def _slot(x0, x1, y, r):
    arc = "sketch.arc.three_point"
    return [_hole_points([], [0, 0, 15], "SK")[0], ("sketch.line", {"points": [[x0, y - r], [x1, y - r]]}), ("sketch.line", {"points": [[x1, y + r], [x0, y + r]]}),
            (arc, {"start": [x1, y - r], "through": [x1 + r, y], "end": [x1, y + r]}), (arc, {"start": [x0, y + r], "through": [x0 - r, y], "end": [x0, y - r]}),
            ("sketch.finish", {}), ("solid.extrude", {"sketch": "SK", "distance": -15, "operation": "cut", "name": "Slot"})]


def cases():
    """Small parts from the review of #544: name -> (model, sheet, what has to be missing). None: complete."""
    step = ("solid.box", {"length": 30, "width": 80, "height": 10, "corner": [90, 0, 10], "operation": "cut", "name": "Step"})
    step_at = [_linear("Top", {"point": [0, 0, 20]}, {"point": [90, 0, 20]}, "horizontal", -40), _linear("Below", {"point": [120, 0, 0]}, {"point": [120, 0, 10]}, "vertical", 12)]
    under = ("solid.box", {"length": 40, "width": 80, "height": 18, "corner": [80, 0, 0], "operation": "cut", "name": "Under"})
    under_at = [_linear("Below", {"point": [120, 0, 30]}, {"point": [120, 0, 18]}, "vertical", 12), _linear("Below", {"point": [0, 0, 30]}, {"point": [80, 0, 18]}, "horizontal", -12)]
    pair = [_box(), _hole(30, 40, 10, 15, "H1"), _hole(90, 40, 10, 15, "H2")]
    pair_at = _outer() + _place(30, 40, 5) + _place(90, 40, 5, offset=40)
    a, b = _centre(40 - 5 * Q, 40 + 5 * Q, 15), _centre(70 + 5 * Q, 40 + 5 * Q, 15)
    turned = _sketch([[0, 0], [0, 10], [30, 10], [30, 15], [60, 15], [60, 13.5], [62, 13.5], [62, 15], [90, 15], [90, 0]], [0, 0, 0], [1, 0, 0], [0, 0, 1]) \
        + [("solid.revolve", {"sketch": "Profile", "axis": "X", "angle": 360, "body_name": "P", "name": "Turned"})]
    turned_at = [_base("Front", [150, 190])] + [_dim("Front", {"cylinder": {"face": {"point": [x, 0, r]}}}, o) for x, r, o in ((15, 10, -14), (45, 15, 14), (61, 13.5, -20))] \
        + [_dim("Front", {"overall": {"body": "P", "direction": "horizontal"}}, 30), _faces("Front", [0, 0, 0], [30, 0, 13], "horizontal", 18),
           _faces("Front", [60, 0, 14.5], [62, 0, 14.5], "horizontal", 22), _faces("Front", [30, 0, 13], [60, 0, 14.5], "horizontal", 22)]
    thread = ("solid.thread", {"face": [15, 0, 10], "designation": "M20x2.5", "name": "Thread"})
    groove = [_box(), ("solid.box", {"length": 20, "width": 80, "height": 5, "corner": [50, 0, 10], "operation": "cut", "name": "Groove"}),
              _hole(60, 10, 6, 10, "H1", 10), _hole(60, 70, 6, 10, "H2", 10)]
    groove_at = _outer() + [
        _linear("Top", {"point": [0, 0, 15]}, _centre(63, y, 10), way, o) for y, way, o in ((10, "horizontal", -20), (10, "vertical", 20), (70, "horizontal", -40), (70, "vertical", 40))] + [_round(60, 10, 3, 10), _round(60, 70, 3, 10)] + [_linear("Top", {"point": [50, 0, 15]}, {"point": [70, 0, 15]}, "horizontal", -12), _linear("Below", {"point": [120, 0, 15]}, {"point": [70, 0, 10]}, "vertical", 12)]
    points = ("solid.hole", {"sketch": "Pts", "diameter": 8, "depth": 15, "name": "H"})
    mirror = ("solid.mirror", {"features": ["H"], "plane": {"origin": [60, 0, 0], "normal": [1, 0, 0]}, "name": "Mirror"})
    four = [_box(), *_hole_points([[20, 15], [20, 65]], [0, 0, 15], "Pts"), points, mirror]
    four_at = _outer() + _place(20, 15, 4) + _place(100, 65, 4, offset=45)
    tapped = [_box(), _hole(20, 40, 6.8, 15, thread="M8"), mirror]
    tapped_at = _outer() + _place(20, 40, 3.4) + _place(100, 40, 3.4, offset=45)
    row = [_box(30), ("solid.box", {"length": 40, "width": 80, "height": 18, "corner": [0, 0, 0], "operation": "cut", "name": "Under"}), _hole(20, 40, 8, 15, z=30),
           ("solid.pattern.rectangular", {"features": ["H"], "count1": 2, "spacing1": 60, "dir1": [1, 0, 0], "name": "Row"})]
    row_at = _outer() + _place(20, 40, 4, 30) + _place(80, 40, 4, 30, 45) + [
        _linear("Below", {"point": [0, 0, 30]}, {"point": [0, 0, 18]}, "vertical", 12), _linear("Below", {"point": [120, 0, 30]}, {"point": [40, 0, 18]}, "horizontal", -12)]

    def cut(*xs, r=4.25):
        return [_box(), _hole_points([], [0, 0, 15], "Circles")[0]] + [("sketch.circle.center", {"center": [x, 40], "radius": r}) for x in xs] + [
            ("sketch.finish", {}), ("solid.extrude", {"sketch": "Circles", "distance": -15, "operation": "cut", "name": "Cut"})]

    def tap(*xs):
        return [("solid.thread", {"faces": [{"body": "P", "point": [x + 4.25 * Q, 40 + 4.25 * Q, 7]} for x in xs], "designation": "M10", "name": "Tap"})]

    def cut_at(*xs, r=4.25):
        return _outer() + [_linear("Top", {"point": [0, 0, 15]}, _centre(x + r * Q, 40 + r * Q, 15), way, side * (20 + 20 * k))
                           for k, x in enumerate(xs) for way, side in (("horizontal", -1), ("vertical", 1))]
    pin = _sketch([[0, 0], [0, 10], [30, 10], [30, 15], [60, 15], [60, 10], [90, 10], [90, 0]], [0, 0, 0], [1, 0, 0], [0, 0, 1]) \
        + [("solid.revolve", {"sketch": "Profile", "axis": "X", "angle": 360, "body_name": "P", "name": "Pin"})]

    def pin_at(first):
        return [_base("Front", [150, 190]), _dim("Front", {"cylinder": {"face": {"point": [15, 0, 10]}}}, -14, **first), _dim("Front", {"cylinder": {"face": {"point": [45, 0, 15]}}}, 14),
                _dim("Front", {"overall": {"body": "P", "direction": "horizontal"}}, 30), _faces("Front", [0, 0, 0], [30, 0, 13], "horizontal", 18),
                _faces("Front", [30, 0, 13], [60, 0, 13], "horizontal", 22)]
    ends = [_box(60), _hole(40, 40, 5, 15, z=60, thread="M6"), ("solid.mirror", {"features": ["H"], "plane": {"origin": [0, 0, 30], "normal": [0, 0, 1]}, "name": "Mirror"})]
    ends_at = _outer(60) + _place(40, 40, 2.5, 60)
    fork = _sketch([[0, 0], [60, 0], [60, 40], [45, 40], [45, 10], [15, 10], [15, 40], [0, 40]], [0, 0, 0], [1, 0, 0], [0, 0, 1]) + [
        ("solid.extrude", {"sketch": "Profile", "distance": -30, "body_name": "P", "name": "Fork"}),
        ("solid.hole", {"position": [60, 15, 28], "direction": [-1, 0, 0], "diameter": 10, "depth": 60, "name": "Pin"})]
    eye = _centre(60, 15 + 5 * Q, 28 + 5 * Q)
    fork_at = [_base("Front", [105, 200]), ("drawing.view.projected", {"parent": "Front", "side": "right", "place": {"aligned": 205}}, "Side")] + [
        _dim(v, {"overall": {"body": "P", "direction": d}}, 20) for v, d in (("Front", "horizontal"), ("Front", "vertical"), ("Side", "horizontal"))] + [
        _faces("Front", [0, 5, 20], [15, 5, 20], "horizontal", 12), _faces("Front", [60, 5, 20], [45, 5, 20], "horizontal", 12), _faces("Front", [30, 5, 0], [30, 5, 10], "vertical", 12),
        _linear("Side", {"point": [60, 0, 0]}, eye, "horizontal", 12), _linear("Side", {"point": [60, 0, 0]}, eye, "vertical", 12),
        _dim("Side", {"radial": {"edge": {"point": [60, 15 + 5 * Q, 28 + 5 * Q]}, "diameter": True}}, 15)]
    tapped_ends = pin + [("solid.thread", {"face": [x, 0, 10], "designation": "M20x2.5", "name": f"Thread {x}"}) for x in (15, 75)]

    def ends_said(text):
        return pin_at({"override_text": "2× {value}"}) + [_note("Front", [0, 10 * Q, 10 * Q], text, [-50, 30])]
    sinks = [_box()] + _hole_points([[30, 40], [90, 40]], [0, 0, 15], "Pts") + [
        ("solid.hole", {"sketch": "Pts", "diameter": 4.5, "depth": 15, "type": "countersink", "cs_diameter": 8.4, "cs_angle": 90, "name": "H"})]
    sinks_at = _outer() + _place(30, 40, 4.2) + _place(90, 40, 4.2, offset=40) + [
        _round(30, 40, 4.2, override_text="2× {value}"), _dim("Below", {"cone": {"face": {"point": [30, 40 - 3, 13.8]}}}, 15),
        _dim("Top", {"radial": {"edge": {"point": [30 - 2.25 * Q, 40 + 2.25 * Q, 13.05]}, "diameter": True}}, 15, override_text="2× {value}")]
    return {
        "thread at both ends, one noted": (tapped_ends, ends_said("M20"), "the thread M20"),
        "thread at both ends": (tapped_ends, ends_said("2× M20"), None),
        "two countersinks by dimensions": (sinks, sinks_at, None),
        "shaft with a collar, one of two ends given": (pin, pin_at({}), "2 of them, the diameter 20 mm is given for 1"),
        "shaft with a collar, both ends given": (pin, pin_at({"override_text": "2× {value}"}), None),
        "threaded hole at both ends, one noted": (ends, ends_at + [_said(40, 40, 2.5, "M6 ↧ 15,00", 60)], "the thread M6"),
        "threaded hole at both ends": (ends, ends_at + [_said(40, 40, 2.5, "2× M6 ↧ 15,00", 60)], None),
        "bore through a fork": (fork, fork_at, None),
        "more counted than there are": (pair, pair_at + [_round(30, 40, 5, override_text="4× {value}")], "counts 4×"),
        "thread put into a bore, noted": ([_box(), _hole(40, 40, 8.5, 15), ("solid.thread", {"face": [44.25, 40, 7], "designation": "M10", "name": "Tap"})],
                                          _outer() + _place(40, 40, 4.25) + [_said(40, 40, 4.25, "M10 DURCH")], None),
        "one bore dimensioned twice, the other not": (pair, pair_at + [_round(30, 40, 5), _dim("Top", {"radial": {"edge": {"point": [30 - 5 * Q, 40 - 5 * Q, 15]}, "diameter": True}}, 25)],
                                                      "H2 (F3): diameter 10 mm"),
        "two points mirrored, counted as two": (four, four_at + [_said(20, 65, 4, "2× ⌀8,00 DURCH")], "diameter 8 mm"),
        "two points mirrored, counted as four": (four, four_at + [_said(20, 65, 4, "4× ⌀8,00 DURCH")], None),
        "threaded hole mirrored": (tapped, tapped_at + [_said(20, 40, 3.4, "2× M8 DURCH")], None),
        "copy that ends blind": (row, row_at + [_said(20, 40, 4, "2× ⌀8,00 DURCH", 30)], "no position along z"),
        "stepped bore level with a step": ([_box(20), step, _hole(40, 40, 20, 10, "Big", 20), _hole(40, 40, 10, 20, "Small", 20)], _outer() + _place(40, 40, 10, 20) + step_at + [
            _round(40, 40, 10, 20), _round(40, 40, 5, 10)], "its depth"),
        "countersink on the far side": ([_box(30), _hole(40, 40, 6.6, 30, z=30, type="counterbore", cb_diameter=11, cb_depth=6.4, far={"type": "countersink", "cs_diameter": 13, "cs_angle": 90})],
                                        _outer() + _place(40, 40, 5.5, 30) + [_said(40, 40, 5.5, "⌀6,60 DURCH\n⌴ ⌀11,00 ↧ 6,40", 30)], "countersink"),
        "two threads, one noted": (cut(30, 90) + tap(30, 90), cut_at(30, 90) + [_said(30, 40, 4.25, "M10 DURCH")], "the thread M10"),
        "two threads, counted": (cut(30, 90) + tap(30, 90), cut_at(30, 90) + [_said(30, 40, 4.25, "2× M10 DURCH")], None),
        "one thread, counted as two": (cut(30, 90) + tap(30), cut_at(30, 90) + [_said(30, 40, 4.25, "2× M10 DURCH")], "the thread M10"),
        "thread through, noted with a depth": (cut(30) + tap(30), cut_at(30) + [_said(30, 40, 4.25, "M10 ↧ 5,00")], "the thread M10"),
        "cut circle, noted with a depth it does not have": (cut(30, r=5), cut_at(30, r=5) + [_said(30, 40, 5, "⌀10,00 ↧ 5,00")], "diameter 10 mm"),
        "cut circle with its note": (cut(30, r=5), cut_at(30, r=5) + [_said(30, 40, 5, "⌀10,00 DURCH")], None),
        "thread on a shaft": (turned + [thread], turned_at, "the thread M20"),
        "groove in the profile, one view": (turned, turned_at, None),
        "thread put into a bore": ([_box(), _hole(40, 40, 8.5, 15), ("solid.thread", {"face": [44.25, 40, 7], "designation": "M10", "name": "Tap"})],
                                   _outer() + _place(40, 40, 4.25) + [_round(40, 40, 4.25)], "the thread M10"),
        "milled threaded hole": ([_box(30), _hole(40, 40, 8.5, 30, z=30, thread="M10"), ("solid.box", {"length": 120, "width": 80, "height": 5, "corner": [0, 0, 25], "operation": "cut"})],
                                 _outer() + _place(40, 40, 4.25, 25) + [_round(40, 40, 4.25, 25)], "the thread M10"),
        "milled threaded hole with its note": (
            [_box(30), _hole(40, 40, 8.5, 30, z=30, thread="M10"), ("solid.box", {"length": 120, "width": 80, "height": 5, "corner": [0, 0, 25], "operation": "cut"})],
            _outer() + _place(40, 40, 4.25, 25) + [_said(40, 40, 4.25, "M10 DURCH", 25)], None),
        "blind hole level with a step": ([_box(20), step, _hole(40, 40, 12, 10, z=20)], _outer() + _place(40, 40, 6, 20) + step_at + [_round(40, 40, 6, 20)], "its depth"),
        "one through, one blind": ([_box(30), under, *_hole_points([[100, 40], [30, 40]], [0, 0, 30], "Pts"), ("solid.hole", {"sketch": "Pts", "diameter": 8, "depth": 15, "name": "H"})],
                                   _outer() + _place(30, 40, 4, 30) + _place(100, 40, 4, 30, 40) + under_at + [_said(100, 40, 4, "2× ⌀8,00 DURCH", 30)], "no position along z"),
        "counterbore on the far side": ([_box(30), _hole(40, 40, 6.6, 30, z=30, type="counterbore", cb_diameter=11, cb_depth=6.4, far={"type": "counterbore", "cb_diameter": 15, "cb_depth": 4})],
                                        _outer() + _place(40, 40, 5.5, 30) + [_said(40, 40, 5.5, "⌀6,60 DURCH\n⌴ ⌀11,00 ↧ 6,40", 30)], "diameter 15 mm"),
        "a depth the hole does not have": ([_box(), _hole(40, 40, 10, 15)], _outer() + _place(40, 40, 5) + [_said(40, 40, 5, "⌀10,00 ↧ 5,00")], "diameter 10 mm"),
        "another pitch": ([_box(), _hole(40, 40, 6.8, 15, thread="M8")], _outer() + _place(40, 40, 3.4) + [_said(40, 40, 3.4, "M8×1 DURCH")], "the thread M8"),
        "drill tip": ([_box(30), _hole(40, 40, 10, 15, z=30, tip_angle=118)], _outer() + _place(40, 40, 5, 30) + [_said(40, 40, 5, "⌀10,00 ↧ 15,00", 30)], None),
        "drill tip without its depth": ([_box(30), _hole(40, 40, 10, 15, z=30, tip_angle=118)], _outer() + _place(40, 40, 5, 30) + [_round(40, 40, 5, 30)], "no position along z"),
        "two blind holes, the depth of one": ([_box(30), _hole(40, 40, 12, 10, "H1", 30), _hole(80, 40, 6, 10, "H2", 30)],
                                              _outer() + _place(40, 40, 6, 30) + _place(80, 40, 3, 30, 40) + [_said(40, 40, 6, "⌀12,00 ↧ 10,00", 30), _round(80, 40, 3, 30)], "H2 (F3)"),
        "countersink with its outer diameter only": ([_box(), _hole(40, 40, 4.5, 15, type="countersink", cs_diameter=8.4, cs_angle=90)],
                                                     _outer() + _place(40, 40, 4.2) + [_round(40, 40, 4.2)], "countersink"),
        "two features, one note": (pair, pair_at + [_said(30, 40, 5, "2× ⌀10,00 DURCH")], None),
        "two features, one diameter": (pair, pair_at + [_round(30, 40, 5, override_text="2× {value}")], None),
        "two features, one of two diameters": (pair, pair_at + [_round(30, 40, 5)], "diameter 10 mm"),
        "slot by its middles and radius": ([_box(), *_slot(40, 70, 40, 5)], _outer() + [
            _linear("Top", {"point": [0, 0, 15]}, a, "horizontal", -20), _linear("Top", {"point": [0, 0, 15]}, a, "vertical", 20), _linear("Top", a, b, "horizontal", -12),
            _dim("Top", {"radial": {"edge": {"point": [70 + 5 * Q, 40 + 5 * Q, 15]}}}, 12)], None),
        "slot without its place across": ([_box(), *_slot(40, 70, 40, 5)], _outer() + [
            _linear("Top", {"point": [0, 0, 15]}, a, "horizontal", -20), _linear("Top", a, b, "horizontal", -12),
            _dim("Top", {"radial": {"edge": {"point": [70 + 5 * Q, 40 + 5 * Q, 15]}}}, 12)], "no position along y"),
        "groove about two bores": (groove, groove_at, "no position along x"),
        "groove about two bores, by a centre line": (
            groove, groove_at + [("drawing.center_line.add", {"view": "Top", "a": _centre(63, 10, 10), "b": _centre(63, 70, 10), "overshoot_mm": 4})], None),
        "sloped bore": ([_box(), ("solid.hole", {"position": [40, 40, 15], "direction": [0.5, 0, -0.8660254], "diameter": 8, "depth": 30, "name": "H"})], _outer(), "no position along y"),
    }


PARTS = {"plate": plate, "shaft": shaft, "bracket": bracket}


def twice():
    """Sheets that say too much or cannot be read (#545): name -> (model, sheet, the kinds of finding, what one of them says)."""
    corner, bore = [0, 0, 15], [_box(), _hole(40, 40, 10, 15)]
    bore_at = _outer() + _place(40, 40, 5)
    step = [_box(20), ("solid.box", {"length": 30, "width": 80, "height": 10, "corner": [90, 0, 10], "operation": "cut", "name": "Step"})]
    step_at = _outer(20) + [_linear("Below", {"point": [120, 0, 0]}, {"point": [120, 0, 10]}, "vertical", -14),
                            _linear("Below", {"point": [0, 0, 20]}, {"point": [90, 0, 20]}, "horizontal", 12)]
    groove = [_box(), ("solid.box", {"length": 4, "width": 80, "height": 5, "corner": [50, 0, 10], "operation": "cut", "name": "Groove"})]
    depth = _faces("Below", [20, 40, 15], [52, 40, 10], "vertical", 50)

    bevel = [_box(), ("solid.chamfer", {"edges": [{"point": [120, 40, 15]}], "distance": 2, "name": "Bevel"})]
    taper = _sketch([[0, 0], [0, 10], [30, 10], [50, 20], [80, 20], [80, 0]], [0, 0, 0], [1, 0, 0], [0, 0, 1]) + [
        ("solid.revolve", {"sketch": "Profile", "axis": "X", "angle": 360, "body_name": "P", "name": "Taper"})]
    pockets = [_box(20), *_sketch([[20, 20], [40, 20], [40, 40], [20, 40]], [0, 0, 20], [1, 0, 0], [0, 1, 0])[:2],
               ("sketch.line", {"points": [[70, 20], [90, 20], [90, 40], [70, 40]], "closed": True}), ("sketch.finish", {}),
               ("solid.extrude", {"sketch": "Profile", "distance": -8, "operation": "cut", "name": "Two"})]

    def rim(x, r):
        return _centre(x, r * Q, r * Q)

    def side(which, x=45, y=40):
        return {"extreme": {"point": [x, y, 15]}, "side": which}
    rest = {"linear": {"a": {"point": [90, 0, 20]}, "b": {"point": [120, 0, 10]}, "direction": "horizontal"}}
    return {
        "outer size again": ([_box()], _outer() + [_dim("Top", {"overall": {"body": "P", "direction": "horizontal"}}, 12)], {"double"}, "120,00"),
        "outer size again, from corner to corner": ([_box()], _outer() + [_linear("Top", corner, {"point": [120, 0, 15]}, "horizontal", -12)], {"double"}, "120,00"),
        "outer size again in the other view": ([_box()], _outer() + [_dim("Below", {"overall": {"body": "P", "direction": "horizontal"}}, -12)], {"double"}, "120,00"),
        "place of a bore again": (bore, bore_at + [_round(40, 40, 5), _linear("Top", corner, _centre(45, 40, 15), "horizontal", -32)], {"double"}, "40,00"),
        "diameter again": (bore, bore_at + [_round(40, 40, 5), _dim("Below", {"cylinder": {"face": {"point": [45, 40, 7]}}}, -14)], {"double"}, "10,00"),
        "diameter and note": (bore, bore_at + [_round(40, 40, 5), _note("Top", [40 - 5 * Q, 40 + 5 * Q, 15], "⌀10 DURCH", [-30, 60])], {"double"}, "note of the hole"),
        "note again": (bore, bore_at + [_said(40, 40, 5, "⌀10 DURCH"), _note("Top", [40 - 5 * Q, 40 + 5 * Q, 15], "⌀10 DURCH", [-30, 60])], {"double"}, "2 notes"),
        "chain of three": (step, step_at + [_dim("Below", rest, 12)], {"chain"}, "30,00"),
        "chain of three, one in brackets": (step, step_at + [_dim("Below", rest, 12, role="auxiliary")], set(), ""),
        "one text on another": ([_box()], _outer() + [_note("Top", [120, 40, 15], "ENTGRATET", [80, 40]), _note("Top", [120, 60, 15], "GEBÜRSTET", [80, 40])],
                                {"overlap"}, "GEBÜRSTET"),
        "two dimension lines on each other": (step, _outer(20) + step_at[5:6] + [_linear("Below", {"point": [0, 0, 20]}, {"point": [90, 0, 20]}, "horizontal", 32),
                                              _dim("Below", {"overall": {"body": "P", "direction": "horizontal"}}, 12, role="auxiliary")], {"overlap"}, "120,00"),
        "a line through a text": ([_box()], _outer() + [_note("Top", [120, 40, 15], "ENTGRATET", [20, 69])], {"overlap"}, "runs through"),
        # and what is no fault: from the review of #545
        "narrow groove in a row, its arrows outside": (groove, _outer() + [depth, _linear("Below", corner, {"point": [50, 0, 15]}, "horizontal", 32),
                                                       _linear("Below", {"point": [50, 0, 15]}, {"point": [54, 0, 15]}, "horizontal", 32)], set(), ""),
        "blind bore as deep as a step": (step + [_hole(40, 40, 12, 10, z=20)], [*_outer(20)[:4], _dim("Below", {"overall": {"body": "P", "direction": "vertical"}}, 44)]
                                         + _place(40, 40, 6, 20) + step_at[5:6] + [
            _linear("Below", {"point": [0, 0, 20]}, {"point": [90, 0, 20]}, "horizontal", 45), _round(40, 40, 6, 20),
            _linear("Below", {"point": [0, 0, 20]}, _centre(46, 40, 10), "vertical", 14)], set(), ""),
        "two bores in line, a third below": ([_box(), _hole(30, 20, 10, 15, "H1"), _hole(90, 20, 10, 15, "H2"), _hole(90, 60, 10, 15, "H3")],
                                             _outer() + _place(30, 20, 5) + _place(90, 60, 5, offset=45) + [
            _linear("Top", _centre(35, 20, 15), _centre(95, 20, 15), "horizontal", -20), _round(30, 20, 5, override_text="3× {value}"),
            _linear("Top", corner, _centre(95, 20, 15), "vertical", 60)], set(), ""),
        "diameter across the bore": (bore, bore_at + [_dim("Top", {"linear": {"a": side("low"), "b": side("high"), "direction": "horizontal"}}, 30)], {"size"}, "diameter 10"),
        "edge and middle of a bore": (bore, bore_at + [_round(40, 40, 5), _linear("Top", corner, side("low"), "horizontal", -32)], set(), ""),
        "core of a thread beside its note": ([_box(), _hole(40, 40, 6.8, 15, thread="M8")], _outer() + _place(40, 40, 3.4) + [
            _note("Top", [40 + 3.4 * Q, 40 + 3.4 * Q, 15], "M8 DURCH", [90, 30]), _dim("Below", {"cylinder": {"face": {"point": [43.4, 40, 7]}}}, -14)], set(), ""),
        "chain made as one": (step, step_at[:6] + [_dim("Below", {"chain": {"points": [{"point": [0, 0, 20]}, {"point": [90, 0, 20]}, {"point": [120, 0, 10]}],
                                                                           "direction": "horizontal"}}, 32)], {"chain"}, "“90”"),
        "outer size again, on its edge": ([_box()], _outer() + [_dim("Top", {"length": {"edge": {"point": [60, 0, 15]}}}, -12)], {"double"}, "120,00"),
        "length of a slot again": ([_box(), *_slot(40, 70, 40, 5)], _outer() + [
            _linear("Top", corner, _centre(40 - 5 * Q, 40 + 5 * Q, 15), "horizontal", -20), _linear("Top", corner, _centre(40 - 5 * Q, 40 + 5 * Q, 15), "vertical", 20),
            _faces("Top", [55, 35, 7], [55, 45, 7], "vertical", 12), *[_linear("Top", side("low", 40 - 5 * Q, 40 + 5 * Q), side("high", 70 + 5 * Q, 40 + 5 * Q),
                                                                              "horizontal", o) for o in (-34, -46)]], {"double"}, "40,00"),
        "chain over the edge of a chamfer": (bevel, _outer() + [_linear("Top", corner, {"point": [118, 0, 15]}, "horizontal", -12),
                                                                _linear("Top", {"point": [118, 0, 15]}, {"point": [120, 0, 13]}, "horizontal", -26)], {"chain", "size"}, ""),
        "edge of a chamfer again": (bevel, _outer() + [_linear("Top", corner, {"point": [118, 0, 15]}, "horizontal", o) for o in (-12, -26)] + [
            _note("Below", [119, 0, 14], "2×45°", [80, 20])], {"double"}, "118,00"),
        "chain over the edge of a taper": (taper, [_base("Front", [150, 190]), _dim("Front", {"overall": {"body": "P", "direction": "horizontal"}}, 40)] + [
            _linear("Front", rim(a, r), rim(b, q), "horizontal", o) for a, r, b, q, o in ((0, 10, 30, 10, 14), (30, 10, 50, 20, 34), (50, 20, 80, 20, 14))], {"chain", "size"}, ""),
        "height again beside a groove": (groove, _outer()[:4] + [_linear("Below", {"point": [x, 0, 0]}, {"point": [x, 0, 15]}, "vertical", o) for x, o in ((0, 14), (120, -14))]
                                         + [_linear("Below", corner, {"point": [50, 0, 15]}, "horizontal", 32), _linear("Below", {"point": [50, 0, 15]}, {"point": [54, 0, 15]}, "horizontal", 45),
                                            _faces("Below", [20, 40, 15], [52, 40, 10], "vertical", 50)], {"double"}, "15,00"),
        "two pockets of one feature": (pockets, _outer(20) + [_linear("Below", {"point": [x, 0, 20]}, {"point": [y, 20, 12]}, "vertical", -14) for x, y in ((0, 20), (120, 90))],
                                       {"position"}, "Two"),
        "countersink and note": ([_box(), _hole(40, 40, 4.5, 15, type="countersink", cs_diameter=8.4, cs_angle=90)], _outer() + _place(40, 40, 4.2) + [
            _note("Top", [40 + 4.2 * Q, 40 + 4.2 * Q, 15], "⌀4,50 DURCH\n⌵ ⌀8,40 × 90°", [90, 30]),
            _dim("Top", {"radial": {"edge": {"point": [40 - 4.2 * Q, 40 - 4.2 * Q, 15]}, "diameter": True}}, 25)], {"double"}, "8,40"),
        "ball again": ([_box(), ("solid.sphere", {"radius": 8, "center": [60, 40, 15], "operation": "cut"})], _outer() + [
            _dim("Top", {"sphere": {"face": {"point": [60, 40, 7]}}}, o) for o in (12, 30)], {"double", "overlap"}, "8,00"),
    }


def build(session, name, part=None):
    """The part and its sheet in an empty design. A third entry of a step names what it makes for the later ones."""
    model, sheet = part or PARTS[name]()
    ids = {}
    for command, params in model:
        session.cmd(command, params)
    session.cmd("drawing.create", {"name": name, "template": "iso-a3-part", "language": "de", "projection": "first"})
    session.cmd("drawing.set", {"profile": "iso_129_1", "language": "de", "projection": "first"})

    def named(x):
        if isinstance(x, dict):
            return {k: ids.get(v, v) if k in ("view", "parent", "circle") and isinstance(v, str) else named(v) for k, v in x.items()}
        return [named(v) for v in x] if isinstance(x, list) else x
    last = None
    for command, params, *label in sheet:
        if params.get("dimension") == "last":
            params = {**params, "dimension": last}
        try:
            out = session.cmd(command, named(params) if command != "drawing.view.base" else params)
        except SolidCraftError as e:
            if "unknown variant `pitch`" not in str(e):
                raise
            continue  # SolidCraft before 0.79 has no dimension on a pitch circle: the holes on it stay without a position
        last = out.get("dimension", last)
        if label:
            ids[label[0]] = out.get("circle") or out["view"]

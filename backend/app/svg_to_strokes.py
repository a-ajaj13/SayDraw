"""
SVG text -> strokes for the robot.

Ported from ros2_ws/src/turtle_controller (the turtlesim version). What changed:
  - coordinates are METRES on the real canvas, not turtlesim units
  - the drawing is fitted into the canvas minus a margin, keeping its aspect ratio
  - strict validation: anything we can't draw is an error instead of being skipped,
    so the LLM step can read the error and try again

Canvas frame (same as the robot's odom frame):
  origin (0, 0) = bottom-left corner of the paper = where the pen starts
  x -> right, y -> up, metres

Rules for the SVG (also tell the LLM these):
  - only <path> elements draw something (no circle, rect, line, polyline, polygon, ellipse, text, image)
  - no transform attributes, write the final coordinates
  - each continuous part of a path = one pen-down stroke
  - between strokes the pen goes UP and the robot drives to the next start
"""

import math
import xml.etree.ElementTree as ET

from svgpathtools import Line, parse_path

UNSUPPORTED_TAGS = {"circle", "ellipse", "rect", "line", "polyline", "polygon", "text", "image", "use"}
MAX_POINTS = 5000      # more than this takes too long to draw, ask for a simpler drawing
MIN_GAP = 0.0005       # metres (0.5 mm): points closer than this are merged


def svg_to_strokes(svg_text, canvas_width, canvas_height, step=0.003, margin=0.01):
    """Parse SVG text and return strokes: [[[x, y], [x, y], ...], ...] in metres.

    step   = distance between sampled points on curves (m)
    margin = empty border kept on every side of the canvas (m)
    Raises ValueError with a readable reason if the SVG can't be drawn.
    """
    # 1) parse and validate
    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError as e:
        raise ValueError(f"not valid SVG/XML: {e}")

    paths = []
    for el in root.iter():
        tag = el.tag.split("}")[-1]          # remove the xml namespace part
        if tag in UNSUPPORTED_TAGS:
            raise ValueError(f"<{tag}> is not supported, use <path> only")
        if el.get("transform"):
            raise ValueError(f"transform on <{tag}> is not supported, write the final coordinates")
        if tag == "path" and el.get("d"):
            try:
                path = parse_path(el.get("d"))
            except Exception as e:
                raise ValueError(f"bad path data: {e}")
            if len(path) > 0:
                paths.append(path)
    if not paths:
        raise ValueError("SVG has no <path> elements to draw")

    # 2) bounding box of the whole drawing, then fit it into the free area (keep aspect ratio)
    free_w = canvas_width - 2 * margin
    free_h = canvas_height - 2 * margin
    if free_w <= 0 or free_h <= 0:
        raise ValueError("margin is too big for this canvas")

    boxes = [p.bbox() for p in paths]       # (xmin, xmax, ymin, ymax)
    xmin = min(b[0] for b in boxes)
    xmax = max(b[1] for b in boxes)
    ymin = min(b[2] for b in boxes)
    ymax = max(b[3] for b in boxes)
    w, h = max(xmax - xmin, 1e-9), max(ymax - ymin, 1e-9)
    scale = min(free_w / w, free_h / h)      # the biggest size that fits both ways
    ox = margin + (free_w - w * scale) / 2   # center it in the free area
    oy = margin + (free_h - h * scale) / 2

    def to_canvas(z):
        # SVG: y goes DOWN. canvas: y goes UP. So flip y. Round to 0.1 mm to keep JSON small.
        x = ox + (z.real - xmin) * scale
        y = oy + (ymax - z.imag) * scale
        return (float(round(x, 4)), float(round(y, 4)))   # float(): svgpathtools gives numpy floats

    # 3) sample every segment into points
    strokes = []
    raw_count = 0   # points before merging, to stop early on huge drawings
    for p in paths:
        for sub in p.continuous_subpaths():   # "M" in the middle of a path = new stroke
            pts = [to_canvas(sub.start)]
            for seg in sub:
                if isinstance(seg, Line):
                    pts.append(to_canvas(seg.end))          # straight line: end point is enough
                    raw_count += 1
                else:
                    try:
                        n = max(2, math.ceil(seg.length() * scale / step))
                    except Exception as e:
                        raise ValueError(f"could not measure a curve: {e}")
                    raw_count += n
                    if raw_count > 2 * MAX_POINTS:
                        raise ValueError(f"more than {MAX_POINTS} points, "
                                         "use a bigger step or a simpler drawing")
                    pts += [to_canvas(seg.point(i / n)) for i in range(1, n + 1)]
            # drop points that are basically on top of each other
            clean = [pts[0]]
            for q in pts[1:]:
                if math.dist(q, clean[-1]) > MIN_GAP:
                    clean.append(q)
            if len(clean) >= 2:
                strokes.append([list(q) for q in clean])

    if not strokes:
        raise ValueError("nothing to draw: every path is smaller than a point")
    n_points = sum(len(s) for s in strokes)
    if n_points > MAX_POINTS:
        raise ValueError(f"{n_points} points is too many (max {MAX_POINTS}), "
                         "use a bigger step or a simpler drawing")
    return strokes


def join_strokes(strokes):
    """The pen can't lift: chain every stroke into ONE, always going to the nearest stroke end next
    (a stroke can be drawn backwards). The jumps between strokes become drawn straight lines."""
    if len(strokes) <= 1:
        return strokes
    line = [list(q) for q in strokes[0]]
    rest = [s for s in strokes[1:]]
    while rest:
        end = line[-1]
        i, flip = min(((i, flip) for i in range(len(rest)) for flip in (False, True)),
                      key=lambda c: math.dist(end, rest[c[0]][-1] if c[1] else rest[c[0]][0]))
        nxt = rest.pop(i)
        nxt = nxt[::-1] if flip else nxt
        if math.dist(end, nxt[0]) <= MIN_GAP:
            nxt = nxt[1:]
        line += [list(q) for q in nxt]
    return [line]


def stroke_stats(strokes):
    """Counts and lengths (metres): pen down = drawing, pen up = travel between strokes."""
    draw = 0.0
    for s in strokes:
        for a, b in zip(s, s[1:]):
            draw += math.dist(a, b)

    travel = 0.0
    pos = (0.0, 0.0)            # the robot starts at the origin
    for s in strokes:
        travel += math.dist(pos, s[0])
        pos = s[-1]

    return {
        "stroke_count": len(strokes),
        "point_count": sum(len(s) for s in strokes),
        "draw_length_m": round(draw, 3),
        "travel_length_m": round(travel, 3),
    }

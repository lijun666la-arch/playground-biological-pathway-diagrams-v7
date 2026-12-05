"""Render an explicitly positioned, source-annotated pathway as native SVG."""
import argparse
import itertools
import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

NS = "http://www.w3.org/2000/svg"
INKSCAPE = "http://www.inkscape.org/namespaces/inkscape"
INK = "#203449"
MUTED = "#50647a"
VALUES = {
    "activation": ("Activation", "#126e63", "triangle", ""),
    "inhibition": ("Inhibition", "#9c3850", "bar", ""),
    "binding": ("Binding", "#42546d", "", ""),
    "modification": ("Modification", "#72419b", "diamond", ""),
    "recruitment": ("Recruitment", "#305a9d", "chevron", ""),
    "transport": ("Transport", "#305a9d", "triangle", "8 5"),
    "association": ("Association", "#596e7c", "", "2 5"),
}
NODE_STYLE = {
    "gene": ("#ecf3ff", "#466697", 5),
    "protein": ("#ffffff", "#3a607d", 12),
    "complex": ("#e5f5f0", "#277565", 8),
    "molecule": ("#fff5dc", "#815a26", 18),
    "cell": ("#eef3f9", "#50647a", 18),
    "process": ("#f2edfa", "#72419b", 5),
    "state": ("#eaf5f8", "#287083", 8),
}
SVG_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*\Z")


def svg(parent, tag, **attributes):
    element = ET.SubElement(parent, f"{{{NS}}}{tag}")
    element.attrib.update({key.replace("_", "-"): str(value) for key, value in attributes.items()})
    return element


def label(parent, x, y, value, **style):
    element = svg(parent, "text", x=x, y=y, **style)
    element.text = value
    return element


def layer(root, name):
    group = svg(root, "g", id=f"layer-{name}")
    group.set(f"{{{INKSCAPE}}}groupmode", "layer")
    group.set(f"{{{INKSCAPE}}}label", name.capitalize())
    return group


def within(inner, outer):
    x, y, w, h = inner
    a, b, c, d = outer
    return a <= x and b <= y and x + w <= a + c and y + h <= b + d


def overlap(first, second):
    x, y, w, h = first
    a, b, c, d = second
    return max(x, a) < min(x + w, a + c) and max(y, b) < min(y + h, b + d)


def point(value):
    if len(value) != 2 or not all(type(n) in (int, float) and math.isfinite(n) for n in value):
        raise ValueError(f"Expected two finite coordinates: {value}")
    return tuple(value)


def box_of(item, canvas):
    x, y = point(item["box"][:2])
    w, h = point(item["box"][2:])
    box = (x, y, w, h)
    if w <= 0 or h <= 0 or not within(box, canvas):
        raise ValueError(f'{item["id"]}: box is outside the drawing area or degenerate')
    return box


def center(box):
    x, y, w, h = box
    return x + w / 2, y + h / 2


def port(box, side, toward):
    x, y, w, h = box
    cx, cy = center(box)
    dx, dy = toward[0] - cx, toward[1] - cy
    if side is None:
        side = ("e" if dx >= 0 else "w") if abs(dx / w) >= abs(dy / h) else ("s" if dy >= 0 else "n")
    return {"n": (cx, y), "e": (x + w, cy), "s": (cx, y + h), "w": (x, cy)}[side]


def segment_enters_box(start, end, box):
    """Clip the segment against the interior of a box using parameter intervals."""
    low, high = 0.0, 1.0
    for origin, target, minimum, span in zip(start, end, box[:2], box[2:]):
        minimum += 0.01
        maximum = minimum + span - 0.02
        delta = target - origin
        if not delta:
            if not minimum < origin < maximum:
                return False
            continue
        entry, exit = sorted(((minimum - origin) / delta, (maximum - origin) / delta))
        low, high = max(low, entry), min(high, exit)
        if low >= high:
            return False
    return True


def route(edge, boxes, canvas):
    start, end = boxes[edge["from"]], boxes[edge["to"]]
    via = [point(p) for p in edge.get("via", [])]
    a = port(start, edge.get("from_port"), via[0] if via else center(end))
    b = port(end, edge.get("to_port"), via[-1] if via else center(start))
    if edge["from"] == edge["to"] and (not via or a == b):
        raise ValueError(f'{edge["id"]}: a loop needs waypoints and two distinct ports')
    points = [a, *via, b]
    for p in points:
        if not within((*p, 0, 0), canvas):
            raise ValueError(f'{edge["id"]}: waypoint {p} is outside drawing area')
    for first, second in zip(points, points[1:]):
        if first == second:
            raise ValueError(f'{edge["id"]}: duplicate route points')
        for node_id, box in boxes.items():
            if segment_enters_box(first, second, box):
                raise ValueError(f'{edge["id"]}: route crosses the interior of node {node_id}')
    return points


def draw_edge(parent, relation, points):
    _, color, marker, dash = VALUES[relation]
    path = "M " + " L ".join(f"{x} {y}" for x, y in points)
    line = svg(parent, "path", d=path, fill="none", stroke=color, stroke_width=2.6,
               stroke_linejoin="round", stroke_linecap="round")
    if marker:
        line.set("marker-end", f"url(#style-{relation})")
    if dash:
        line.set("stroke-dasharray", dash)


def draw_defs(root):
    defs = svg(root, "defs")
    paths = {
        "triangle": ("M 1 1 L 11 6 L 1 11 Z", True),
        "bar": ("M 9 1 L 9 11", False),
        "diamond": ("M 1 6 L 6 1 L 11 6 L 6 11 Z", False),
        "chevron": ("M 1 1 L 10 6 L 1 11", False),
    }
    for relation, (_, color, shape, _) in VALUES.items():
        if shape:
            marker = svg(defs, "marker", id=f"style-{relation}", markerUnits="userSpaceOnUse",
                         markerWidth=16, markerHeight=16, viewBox="0 0 12 12",
                         refX={"bar": 10, "chevron": 11}.get(shape, 12), refY=6,
                         orient="auto")
            path, filled = paths[shape]
            svg(marker, "path", d=path, fill=color if filled else ("#ffffff" if shape == "diamond" else "none"),
                stroke=color, stroke_width=1.5, stroke_linejoin="round")


def stream(items):
    for item in items:
        if not isinstance(item.get("source"), dict) or not all(
            isinstance(item["source"].get(key), str) and item["source"][key].strip()
            for key in ("file", "locator")
        ):
            raise ValueError(f'{item["id"]}: source.file and source.locator are required')
        yield item


def draw_legend(root, edges, width, height):
    present = [kind for kind in VALUES if any(edge["type"] == kind for edge in edges)]
    proposed = any(edge.get("certainty") == "proposed" for edge in edges)
    size = len(present) + int(proposed)
    if not size:
        return
    panel = layer(root, "legend")
    svg(panel, "line", x1=36, x2=width - 36, y1=height-72, y2=height-72, stroke="#cad6e2")
    label(panel, 36, height-54, "RELATION KEY", font_size=11, letter_spacing=1.6, fill=MUTED)
    columns = min(max(1, (width - 72) // 154), size)
    for i, relation in enumerate(present + (["proposed"] if proposed else [])):
        x = 36 + i % columns * ((width - 72) / columns)
        y = height - 27 + (i // columns) * 16 - (16 if size > columns else 0)
        if relation == "proposed":
            label(panel, x, y+4, "Proposed = uncertain", font_size=12, fill=INK)
        else:
            draw_edge(panel, relation, [(x, y), (x+30, y)])
            label(panel, x+39, y+4, VALUES[relation][0], font_size=12, fill=INK)


def render(spec):
    width, height = spec["width"], spec["height"]
    if type(width) is not int or type(height) is not int or width < 700 or height < 400:
        raise ValueError("Use integer dimensions of at least 700 × 400 SVG px")
    canvas = (12, 65, width - 24, height - 145)
    compartments = list(stream(spec.get("compartments", [])))
    membranes = list(stream(spec.get("membranes", [])))
    nodes = list(stream(spec["nodes"]))
    edges = list(stream(spec["edges"]))
    if not nodes:
        raise ValueError("Provide at least one source-bound node")
    ids = [item["id"] for item in compartments + membranes + nodes + edges]
    generated = {"layer-figure-title", "layer-compartments", "layer-membranes", "layer-nodes",
                 "layer-edges", "layer-legend", "figure-name", "figure-description"}
    for node in nodes:
        generated.update(f'{node["id"]}-{suffix}' for suffix in ("label", "shape"))
    if len(set(ids)) != len(ids) or any(
        not SVG_ID.fullmatch(i) or i in generated or i.startswith("style-") for i in ids
    ):
        raise ValueError("IDs must be unique, SVG-safe and distinct from generated IDs")
    boxes = {node["id"]: box_of(node, canvas) for node in nodes}
    regions = {item["id"]: box_of(item, canvas) for item in compartments}
    walls = {item["id"]: [point(p) for p in item["points"]] for item in membranes}
    for wall_id, points in walls.items():
        if len(points) != 2 or points[0] == points[1] or any(
            not within((*p, 0, 0), canvas) for p in points
        ):
            raise ValueError(f"{wall_id}: provide two different membrane endpoints inside the canvas")
    for node in nodes:
        box = boxes[node["id"]]
        if node.get("compartment") and not within(box, regions[node["compartment"]]):
            raise ValueError(f'{node["id"]}: node is outside its stated compartment')
        if node.get("membrane") and not segment_enters_box(*walls[node["membrane"]], box):
            raise ValueError(f'{node["id"]}: node must straddle its stated membrane')
    for first, second in itertools.combinations(boxes, 2):
        if overlap(boxes[first], boxes[second]):
            raise ValueError(f"Node boxes overlap: {first}, {second}")

    ET.register_namespace("", NS)
    ET.register_namespace("inkscape", INKSCAPE)
    root = ET.Element(f"{{{NS}}}svg", width=str(width), height=str(height),
                      viewBox=f"0 0 {width} {height}", role="img",
                      attrib={"aria-labelledby": "figure-name figure-description",
                              "font-family": spec.get("font_family", "Arial, DejaVu Sans, sans-serif")})
    svg(root, "title", id="figure-name").text = spec["title"]
    svg(root, "desc", id="figure-description").text = spec.get("subtitle", "Source-annotated pathway")
    svg(root, "metadata").text = json.dumps(spec, ensure_ascii=False)
    draw_defs(root)
    svg(root, "rect", width=width, height=height, fill="#ffffff")
    header = layer(root, "figure-title")
    label(header, 36, 32, spec["title"], font_size=23, font_weight=700, fill=INK)
    if spec.get("subtitle"):
        label(header, 36, 53, spec["subtitle"], font_size=13, fill=MUTED)
    panel = layer(root, "compartments")
    for i, item in enumerate(compartments):
        group = svg(panel, "g", id=item["id"])
        x, y, w, h = regions[item["id"]]
        svg(group, "rect", x=x, y=y, width=w, height=h, rx=12,
            fill=("#f1f6fc", "#eef8f4", "#fbf7ed")[i % 3], stroke="#bbcbd9")
        tx, ty = point(item.get("label_at", [x+15, y+24]))
        if not within((tx, ty, 0, 0), regions[item["id"]]):
            raise ValueError(f'{item["id"]}: label anchor is outside the compartment')
        label(group, tx, ty, item["label"], font_size=13, font_weight=700, fill=MUTED)
    panel = layer(root, "membranes")
    for item in membranes:
        group = svg(panel, "g", id=item["id"])
        (x1, y1), (x2, y2) = walls[item["id"]]
        svg(group, "line", x1=x1, y1=y1, x2=x2, y2=y2, stroke="#718da7",
            stroke_width=5, stroke_dasharray="2 4", stroke_linecap="round")
        label(group, x1+9, y1-9, item["label"], font_size=12, fill=MUTED)
    panel = layer(root, "edges")
    for edge in edges:
        group = svg(panel, "g", id=edge["id"])
        points = route(edge, boxes, canvas)
        draw_edge(group, edge["type"], points)
        certainty = edge.get("certainty", "supported")
        if certainty not in {"proposed", "supported"}:
            raise ValueError(f'{edge["id"]}: certainty must be supported or proposed')
        caption = edge.get("label", "")
        if certainty == "proposed":
            caption = f"{caption} (proposed)" if caption else "proposed"
        if caption:
            start, end = max(zip(points, points[1:]), key=lambda pair: math.dist(*pair))
            x, y = point(edge.get("label_at", [(start[0]+end[0])/2, (start[1]+end[1])/2-8]))
            if not within((x, y, 0, 0), canvas):
                raise ValueError(f'{edge["id"]}: label anchor is outside the drawing area')
            label(group, x, y, caption, font_size=12, fill=INK, text_anchor="middle",
                  stroke="#ffffff", stroke_width=4, paint_order="stroke")
    panel = layer(root, "nodes")
    for node in nodes:
        group = svg(panel, "g", id=node["id"])
        x, y, w, h = boxes[node["id"]]
        fill, stroke, radius = NODE_STYLE[node["kind"]]
        svg(group, "rect", id=f'{node["id"]}-shape', x=x, y=y, width=w, height=h,
            fill=fill, stroke=stroke, stroke_width=1.5, rx=radius)
        cx, cy = center(boxes[node["id"]])
        label(group, cx, cy+5, node["label"], id=f'{node["id"]}-label',
              font_size=15, font_weight=600, text_anchor="middle", fill=INK,
              font_style="italic" if node.get("italic", node["kind"] == "gene") else "normal")
    draw_legend(root, edges, width, height)
    ET.indent(root, "  ")
    return ET.ElementTree(root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("graph", type=Path)
    parser.add_argument("svg", type=Path)
    args = parser.parse_args()
    try:
        tree = render(json.loads(args.graph.read_text(encoding="utf-8")))
        tree.write(args.svg, encoding="utf-8", xml_declaration=True)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        parser.exit(2, f"Pathway generation failed: {exc}\n")


if __name__ == "__main__":
    main()

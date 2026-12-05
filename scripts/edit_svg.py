"""Apply guarded edits to existing SVG elements, preserving every other byte."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from xml.parsers import expat
from xml.sax.saxutils import escape

ATTRIBUTE = re.compile(rb"""([^\s=<>/]+)\s*=\s*(["'])(.*?)\2""", re.DOTALL)
OPEN_TAG = re.compile(rb"""<(?:[^>"']|"[^"]*"|'[^']*')*>""")
EDITABLE_ATTRIBUTES = {
    "fill", "stroke", "stroke-width", "stroke-dasharray", "font-size",
    "font-family", "font-weight", "font-style", "opacity", "x", "y", "dx", "dy",
    "x1", "y1", "x2", "y2", "width", "height", "cx", "cy", "r", "rx", "ry",
    "transform", "d", "points", "viewBox", "marker-start", "marker-end", "class",
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def index_svg(raw):
    raw.decode("utf-8")
    parser = expat.ParserCreate("UTF-8")
    stack = []
    found = {}

    def reject_dtd(*_):
        raise ValueError("DTD declarations are unsupported")

    def start(tag, attributes):
        offset = parser.CurrentByteIndex
        opening = OPEN_TAG.match(raw, offset)
        if not opening:
            raise ValueError("Cannot locate the original start tag")
        if not stack and not found and tag.split(":")[-1] != "svg":
            raise ValueError("Expected an SVG root")
        if stack:
            stack[-1]["children"] = True
        entry = {"tag": tag.split(":")[-1], "offset": offset, "open_end": opening.end(),
                 "self_closing": opening.group().endswith(b"/>"), "attributes": attributes,
                 "children": False, "characters": []}
        stack.append(entry)
        identifier = attributes.get("id")
        if identifier:
            if identifier in found:
                raise ValueError(f"Duplicate SVG ID: {identifier}")
            found[identifier] = entry

    def characters(data):
        if stack:
            stack[-1]["characters"].append(data)

    def end(_):
        entry = stack.pop()
        entry["close_start"] = parser.CurrentByteIndex

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = characters
    parser.StartDoctypeDeclHandler = reject_dtd
    parser.Parse(raw, True)
    return found


def locate(raw, entry, field):
    if field == "text":
        start, end = entry["open_end"], entry["close_start"]
        if entry["tag"] not in {"text", "tspan", "title", "desc"} or entry["self_closing"] \
                or entry["children"] or b"<" in raw[start:end]:
            raise ValueError("Select an existing plain-text text, tspan, title or desc by its ID")
        return start, end, "".join(entry["characters"]), {}
    if field not in EDITABLE_ATTRIBUTES or field not in entry["attributes"]:
        raise ValueError(f"Select an existing supported presentation attribute, got {field}")
    for match in ATTRIBUTE.finditer(raw, entry["offset"], entry["open_end"]):
        if match.group(1).decode("utf-8") == field:
            start, end = match.span(3)
            return start, end, entry["attributes"][field], {'"': "&quot;", "'": "&apos;",
                                                               "\n": "&#10;", "\r": "&#13;", "\t": "&#9;"}
    raise ValueError(f"Could not locate attribute {field}")


def edit(raw, requests):
    if not isinstance(requests, list) or not requests:
        raise ValueError("Need a nonempty list of edit requests")
    original = index_svg(raw)
    patches = []
    seen = set()
    for request in requests:
        identifier, field = request["id"], request["field"]
        before, after = request["before"], request["after"]
        origin = request["source"]
        if (identifier, field) in seen:
            raise ValueError(f"Duplicate edit request: {identifier}.{field}")
        seen.add((identifier, field))
        if not isinstance(before, str) or not isinstance(after, str) or before == after:
            raise ValueError("Need distinct before/after strings")
        if not all(isinstance(origin.get(key), str) and origin[key].strip() for key in ("file", "locator")):
            raise ValueError("Need edit source.file and source.locator")
        start, end, actual, entities = locate(raw, original[identifier], field)
        if before != actual:
            raise ValueError(f"{identifier}.{field} baseline mismatch: found {actual!r}")
        patches.append((start, end, escape(after, entities).encode("utf-8"), request))
    pieces, original_protected, position = [], [], 0
    for start, end, replacement, _ in sorted(patches, key=lambda patch: patch[0]):
        if start < position:
            raise ValueError("Edit ranges overlap")
        unchanged = raw[position:start]
        pieces.extend((unchanged, replacement))
        original_protected.append(unchanged)
        position = end
    pieces.append(raw[position:])
    original_protected.append(raw[position:])
    updated = b"".join(pieces)
    final = index_svg(updated)
    if final.keys() != original.keys():
        raise ValueError("SVG ID inventory changed")
    updated_ranges = []
    for _, _, _, request in patches:
        identifier, field = request["id"], request["field"]
        start, end, actual, _ = locate(updated, final[identifier], field)
        if actual != request["after"]:
            raise ValueError(f"Reparsed result disagrees for {identifier}.{field}")
        updated_ranges.append((start, end))
    position = 0
    protected_after = []
    for start, end in sorted(updated_ranges):
        protected_after.append(updated[position:start])
        position = end
    protected_after.append(updated[position:])
    if original_protected != protected_after:
        raise ValueError("Bytes outside the intended edits changed")
    return updated, {
        "schema": "svg-local-edit/v1", "original_sha256": sha(raw), "edited_sha256": sha(updated),
        "protected_bytes_sha256": sha(b"".join(original_protected)),
        "protected_bytes_unchanged": True, "id_count": len(final), "edits": requests,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("baseline", "requests", "edited", "record"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        if len({p.resolve() for p in (args.baseline, args.requests, args.edited, args.record)}) != 4:
            raise ValueError("Use separate paths for source, request, edited SVG and record")
        updated, record = edit(args.baseline.read_bytes(), json.loads(args.requests.read_text(encoding="utf-8")))
        args.edited.write_bytes(updated)
        record.update(baseline=args.baseline.name, edited=args.edited.name)
        args.record.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except (KeyError, TypeError, AttributeError, ValueError, expat.ExpatError, OSError) as exc:
        parser.exit(2, f"SVG edit failed: {exc}\n")


if __name__ == "__main__":
    main()

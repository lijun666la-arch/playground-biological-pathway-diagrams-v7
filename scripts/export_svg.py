"""Export a static, self-contained SVG to real PDF/PNG and check file geometry."""
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
LENGTH = re.compile(r"([0-9]+(?:\.[0-9]+)?)(px|pt|in|cm|mm)?\Z")
PIXELS_PER_UNIT = {"px": 1, "pt": 96 / 72, "in": 96, "cm": 96 / 2.54, "mm": 96 / 25.4}
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def dimension(raw):
    match = LENGTH.fullmatch(raw.strip())
    if not match:
        raise ValueError(f"Expected an absolute SVG dimension, got {raw!r}")
    return float(match[1]) * PIXELS_PER_UNIT[match[2] or "px"]


def read_svg(path):
    raw = path.read_bytes()
    if re.search(rb"<!DOCTYPE|<!ENTITY|<\?xml-stylesheet", raw, re.IGNORECASE):
        raise ValueError("Render a static SVG without DTDs, entities or external stylesheets")
    root = ET.fromstring(raw)
    if root.tag != "{http://www.w3.org/2000/svg}svg":
        raise ValueError("Expected SVG namespace and root")
    for element in root.iter():
        tag = element.tag.rsplit("}", 1)[-1]
        if tag in {"script", "foreignObject", "iframe", "animate", "animateMotion", "animateTransform", "set"}:
            raise ValueError(f"Render a static SVG without {tag} elements")
        if any(key.lower().startswith("on") for key in element.attrib):
            raise ValueError("Remove event attributes from the export source")
        style_text = (element.text or "") if tag == "style" else ""
        styles = " ".join([style_text, *element.attrib.values()])
        if re.search(r"@import|url\(\s*['\"]?(?![#\s'\"\)])", styles, re.IGNORECASE):
            raise ValueError("Inline or remove external CSS resources for a portable export")
        for key, value in element.attrib.items():
            if key.rsplit("}", 1)[-1] in {"href", "src"} and not (
                value.startswith("#") or (tag == "image" and re.match(r"data:image/(?:png|jpeg|webp);base64,", value))
            ):
                raise ValueError(f"Inline raster or fragment references only, got external {tag} reference")
    view = root.get("viewBox", "").replace(",", " ").split()
    dimensions = []
    for index, key in enumerate(("width", "height")):
        value = root.get(key)
        dimensions.append(dimension(value) if value else float(view[index+2]))
    if len(view) not in {0, 4} or not all(math.isfinite(v) and 0 < v <= 16000 for v in dimensions):
        raise ValueError("Provide positive, finite SVG dimensions and a valid viewBox")
    return root, dimensions


def invoke(argv):
    command = subprocess.run(argv, capture_output=True, text=True, timeout=90, check=False)
    if command.returncode:
        excerpt = (command.stderr or command.stdout)[-650:].strip()
        raise ValueError(f"{Path(argv[0]).name} exited with code {command.returncode}: {excerpt}")
    return command.stdout.strip()


def find_tool(names):
    return next((str(path) for name in names if (path := shutil.which(name))), None)


def render_chrome(browser, root, dims, dpi, directory):
    width, height = dims
    if not (pdftoppm := find_tool(["pdftoppm"])):
        raise ValueError("Chrome export requires pdftoppm")
    pdf, png = directory / "export.pdf", directory / "export.png"
    root.set("width", str(width))
    root.set("height", str(height))
    if "viewBox" not in root.attrib:
        root.set("viewBox", f"0 0 {width} {height}")
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    native = ET.tostring(root, encoding="unicode")
    page = directory / "render.html"
    page.write_text(f"""<!doctype html><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:">
<style>
@page {{ size: {width / 96:.8f}in {height / 96:.8f}in; margin: 0; }}
html,body {{ margin: 0; padding: 0; }}
body > svg {{ display: block; width: 100%; height: 100%; print-color-adjust: exact; -webkit-print-color-adjust: exact; }}
</style>
{native}
""", encoding="utf-8")
    options = ["--headless", "--disable-gpu", "--disable-dev-shm-usage", "--disable-background-networking",
               "--disable-extensions", "--no-first-run", "--no-pdf-header-footer",
               f"--user-data-dir={directory / 'browser-profile'}"]
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        options.append("--no-sandbox")
    invoke([browser, *options, f"--print-to-pdf={pdf}", page.as_uri()])
    if not pdf.is_file():
        raise ValueError("Chrome did not produce PDF")
    target = [int(math.floor(v * dpi / 96 + 0.5)) for v in dims]
    invoke([pdftoppm, "-f", "1", "-l", "1", "-singlefile", "-scale-to-x", str(target[0]),
            "-scale-to-y", str(target[1]), "-png", str(pdf), str(png.with_suffix(""))])
    return pdf, png


def render_inkscape(inkscape, source, dpi, directory):
    pdf, png = directory / "export.pdf", directory / "export.png"
    invoke([inkscape, str(source), "--export-area-page", f"--export-filename={pdf}"])
    invoke([inkscape, str(source), "--export-area-page", f"--export-dpi={dpi}", f"--export-filename={png}"])
    return pdf, png


def checked_pdf(path, points):
    data = path.read_bytes()
    if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-2048:]:
        raise ValueError("Invalid PDF header or trailer")
    if pdfinfo := find_tool(["pdfinfo"]):
        info = invoke([pdfinfo, str(path)])
        size = re.search(r"^Page size:\s+([\d.]+) x ([\d.]+) pts", info, re.MULTILINE)
        pages = re.search(r"^Pages:\s+(\d+)", info, re.MULTILINE)
        if not size or not pages or int(pages[1]) != 1:
            raise ValueError("Expected a readable one-page PDF")
        actual = list(map(float, size.groups()))
        if any(abs(a - b) > 1.1 for a, b in zip(actual, points)):
            raise ValueError(f"PDF page dimensions {actual} differ from expected {points}")
        return {"page_count": 1, "page_size_pt": actual}
    return {"page_count": None, "page_size_pt": None, "note": "pdfinfo unavailable; inspect PDF independently"}


def export(source, prefix, dpi, browser, inkscape):
    root, dims = read_svg(source)
    target = [int(math.floor(v * dpi / 96 + 0.5)) for v in dims]
    if not 24 <= dpi <= 1200 or min(target) < 1 or max(target) > 20000 or math.prod(target) > 80000000:
        raise ValueError("Export dimensions or DPI exceed helper limits")
    candidates = (
        (inkscape, render_inkscape, source),
        (browser, render_chrome, root),
    )
    reasons = []
    for tool, renderer, svg in candidates:
        if not tool:
            continue
        try:
            with tempfile.TemporaryDirectory(prefix="pathway-render-") as staging:
                directory = Path(staging).resolve()
                if renderer is render_inkscape:
                    pdf, png = renderer(tool, svg, dpi, directory)
                else:
                    pdf, png = renderer(tool, svg, dims, dpi, directory)
                pdf_checks = checked_pdf(pdf, [v * 0.75 for v in dims])
                with png.open("rb") as stream:
                    header = stream.read(33)
                if header[:8] != PNG_SIGNATURE or header[12:16] != b"IHDR":
                    raise ValueError("Invalid PNG header")
                width, height, depth, color = struct.unpack(">IIBB", header[16:26])
                if abs(width - target[0]) > 1 or abs(height - target[1]) > 1:
                    raise ValueError(f"PNG dimensions {width}×{height} differ from expected {target}")
                version = invoke([tool, "--version"])
                font_info = invoke(["pdffonts", str(pdf)]) if find_tool(["pdffonts"]) else None
                outputs = {}
                for extension, artifact in (("pdf", pdf), ("png", png)):
                    dest = prefix.with_name(prefix.name + "." + extension)
                    shutil.copyfile(artifact, dest)
                    outputs[extension] = {"file": dest.name, "sha256": hashlib.sha256(dest.read_bytes()).hexdigest()}
                outputs["pdf"].update(pdf_checks, font_inventory=font_info)
                outputs["png"].update(width_px=width, height_px=height, bit_depth=depth, color_type=color)
                return {
                    "renderer": version, "source": source.name,
                    "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                    "requested_dpi": dpi, "source_size_css_px": dims, "exports": outputs,
                    "visual_inspection": "pending",
                }
        except (OSError, ValueError, struct.error, subprocess.SubprocessError) as exc:
            reasons.append(f"{tool}: {exc}")
    raise ValueError(" | ".join(reasons) or "Need Inkscape or Chrome/Chromium with pdftoppm")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("svg", type=Path)
    parser.add_argument("output_prefix", type=Path)
    parser.add_argument("--dpi", type=int, default=192)
    parser.add_argument("--browser")
    parser.add_argument("--inkscape")
    args = parser.parse_args()
    browser = args.browser or find_tool(["chromium", "chromium-browser", "google-chrome",
                                        "google-chrome-stable", "chrome"])
    if not browser and Path(CHROME).is_file():
        browser = CHROME
    inkscape = args.inkscape or find_tool(["inkscape"])
    try:
        report = export(args.svg.resolve(), args.output_prefix.resolve(), args.dpi, browser, inkscape)
        dest = args.output_prefix.with_name(args.output_prefix.name + ".export.json")
        dest.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, IndexError, ET.ParseError) as error:
        parser.exit(2, f"SVG export failed: {error}\n")


if __name__ == "__main__":
    main()

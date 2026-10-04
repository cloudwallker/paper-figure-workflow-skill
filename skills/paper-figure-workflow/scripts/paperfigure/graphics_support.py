"""Small deterministic helpers shared by the object/image/composition backends."""

from __future__ import annotations

import base64
from copy import deepcopy
import math
from pathlib import Path
import re

from lxml import etree as XML

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"


def number(value, name, *, positive=False, nonnegative=False):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite number")
    try:
        value = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a finite number") from exc
    if not math.isfinite(value) or (positive and value <= 0) or (nonnegative and value < 0):
        raise ValueError(f"{name} is outside its allowed range")
    return value


def fmt(value):
    return f"{float(value):.8g}"


def identifier(value, name="id"):
    value = str(value or "")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", value):
        raise ValueError(f"{name} must be a stable ASCII identifier")
    return value


def canvas(width, height):
    return XML.Element(f"{{{SVG_NS}}}svg", nsmap={None: SVG_NS},
                       width=f"{fmt(width)}mm", height=f"{fmt(height)}mm",
                       viewBox=f"0 0 {fmt(width)} {fmt(height)}", version="1.1")


def element(parent, tag, **attributes):
    return XML.SubElement(parent, f"{{{SVG_NS}}}{tag}",
                          {key.replace("_", "-"): str(value) for key, value in attributes.items() if value is not None})


def text(parent, value, x, y, *, size=3.2, family="Arial", anchor="start", **attributes):
    node = element(parent, "text", x=fmt(x), y=fmt(y), font_size=fmt(size),
                   font_family=family, text_anchor=anchor, **attributes)
    lines = str(value).splitlines() or [""]
    if len(lines) == 1:
        node.text = lines[0]
    else:
        for index, line in enumerate(lines):
            span = element(node, "tspan", x=fmt(x), dy="0" if index == 0 else "1.2em")
            span.text = line
    return node


def save_svg(root, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    XML.ElementTree(root).write(str(path), encoding="utf-8", xml_declaration=True, pretty_print=True)


def image_uri(path):
    path = Path(path)
    suffix = path.suffix.lower()
    mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}.get(suffix)
    if mime is None:
        raise ValueError("Only PNG/JPEG can be embedded directly in SVG")
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def check(code, status, evidence, scope):
    return {"code": code, "status": status, "evidence": evidence, "scope": scope}


def finish(kind, spec, out_dir, svg_path, width, metadata, checks, editable, inputs, extras=None):
    from .io import artifact_result, export_svg, resolve_output
    from PIL import Image

    dpi = number(spec.get("dpi", 300), "dpi", positive=True)
    if not dpi.is_integer() or dpi > 2400:
        raise ValueError("dpi must be an integer at most 2400")
    exports = export_svg(Path(svg_path), Path(out_dir), width, int(dpi))
    exports.update(extras or {})
    if "tiff" in spec.get("formats", []):
        target = resolve_output(Path(out_dir), f"{identifier(spec.get('id', 'figure'))}.tiff")
        with Image.open(exports["png"]) as rendered:
            rendered.save(target, format="TIFF", compression="tiff_lzw", dpi=(dpi, dpi))
        exports["tiff"] = str(target)
    result = artifact_result(kind, Path(out_dir), exports, metadata, checks)
    result["editable"] = editable
    result["inputs"] = inputs
    return result


def clone(element_node):
    return deepcopy(element_node)

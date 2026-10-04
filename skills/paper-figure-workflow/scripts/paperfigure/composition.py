"""Fixed-physical-canvas composition retaining live SVG panels and embedded rasters."""

from __future__ import annotations

import base64
import io
from pathlib import Path
import re

from lxml import etree as XML
from PIL import Image

from .graphics_support import SVG_NS, XLINK_NS, canvas, check, clone, element, finish, fmt, identifier, image_uri, number, save_svg, text


def _length_mm(value):
    match = re.fullmatch(r"\s*([+\-\d.eE]+)\s*(mm|cm|in|pt|px)?\s*", str(value))
    if match is None:
        raise ValueError("SVG physical size must use a supported absolute unit")
    value = number(match[1], "SVG dimension", positive=True)
    return value * {"mm": 1, "cm": 10, "in": 25.4, "pt": 25.4 / 72, "px": 25.4 / 96, None: 25.4 / 96}[match[2]]


def _artifact_path(project_dir, value):
    from .io import resolve_input

    path = Path(value)
    if not path.is_absolute():
        return resolve_input(project_dir, str(value))
    path = path.resolve()
    try:
        path.relative_to(project_dir.resolve())
    except ValueError as exc:
        raise ValueError("Panel artifact must be inside the paper project") from exc
    if not path.is_file():
        raise ValueError("Panel artifact is missing")
    return path


def _read_svg(path, project_dir):
    raw = path.read_bytes()
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("SVG document types/entities are unsupported")
    try:
        root = XML.fromstring(raw, parser=XML.XMLParser(resolve_entities=False, no_network=True))
    except XML.XMLSyntaxError as exc:
        raise ValueError("Invalid SVG panel") from exc
    if root.tag != f"{{{SVG_NS}}}svg":
        raise ValueError("Panel source must have an SVG root")
    width, height = _length_mm(root.get("width")), _length_mm(root.get("height"))
    if root.get("viewBox"):
        viewbox = [number(part, "viewBox") for part in re.split(r"[\s,]+", root.get("viewBox").strip())]
        if len(viewbox) != 4 or viewbox[2] <= 0 or viewbox[3] <= 0:
            raise ValueError("SVG viewBox requires four finite dimensions")
    else:
        viewbox = [0, 0, width * 96 / 25.4, height * 96 / 25.4]
    extra_inputs = []
    for node in root.iter():
        if not isinstance(node.tag, str):
            continue
        if XML.QName(node.tag).localname in {"script", "foreignObject"}:
            raise ValueError("Active/HTML SVG content is unsupported")
        if any(XML.QName(key).localname.lower().startswith("on") for key in node.attrib):
            raise ValueError("SVG event handlers are unsupported")
        for value in [*node.attrib.values(), node.text or ""]:
            if re.search(r"@import\b", value, re.I):
                raise ValueError("External SVG stylesheets are unsupported")
            for url in re.findall(r"url\(\s*['\"]?([^)'\"]+)", value, re.I):
                if not url.strip().startswith("#"):
                    raise ValueError("External SVG resources must be embedded")
        href_key = "href" if "href" in node.attrib else f"{{{XLINK_NS}}}href" if f"{{{XLINK_NS}}}href" in node.attrib else None
        if href_key:
            href = node.attrib[href_key]
            if href.startswith("#"):
                continue
            if XML.QName(node.tag).localname != "image":
                raise ValueError("External SVG references are unsupported")
            if href.startswith("data:image/png;base64,") or href.startswith("data:image/jpeg;base64,"):
                continue
            if re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", href) or Path(href).is_absolute():
                raise ValueError("Linked SVG images must be project-relative PNG/JPEG files")
            linked = (path.parent / href).resolve()
            try:
                linked.relative_to(project_dir.resolve())
            except ValueError as exc:
                raise ValueError("Linked SVG image escapes the paper project") from exc
            if not linked.is_file():
                raise ValueError("Linked SVG image is missing")
            node.attrib[href_key] = image_uri(linked)
            extra_inputs.append(linked)
    return root, width, height, viewbox, extra_inputs


def _prefix_ids(root, panel_id):
    ids = [node.get("id") for node in root.iter() if isinstance(node.tag, str) and node.get("id")]
    if len(ids) != len(set(ids)):
        raise ValueError("Source SVG has duplicate object identifiers")
    replacements = {value: f"{panel_id}--{value}" for value in ids}
    for node in root.iter():
        if not isinstance(node.tag, str):
            continue
        for key, value in list(node.attrib.items()):
            if key == "id":
                node.set("data-source-object-id", value)
                node.set(key, replacements[value])
            else:
                if value.startswith("#") and value[1:] in replacements:
                    value = "#" + replacements[value[1:]]
                value = re.sub(r"url\(\s*(['\"]?)#([^)'\"]+)\1\s*\)", lambda m: f"url(#{replacements.get(m[2], m[2])})", value)
                if key in {"data-source", "data-target"}:
                    value = replacements.get(value, value)
                node.set(key, value)
        if XML.QName(node.tag).localname == "style" and node.text:
            style = node.text
            for source_id, target_id in sorted(replacements.items(), key=lambda item: -len(item[0])):
                style = re.sub(r"#" + re.escape(source_id) + r"(?![\w.-])", "#" + target_id, style)
            node.text = style


def _validate_references(root):
    identifiers = [node.get("id") for node in root.iter() if isinstance(node.tag, str) and node.get("id")]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("Composed SVG has duplicate identifiers")
    identifiers = set(identifiers)
    for node in root.iter():
        if not isinstance(node.tag, str):
            continue
        for key, value in node.attrib.items():
            if XML.QName(key).localname == "href" and value.startswith("#") and value[1:] not in identifiers:
                raise ValueError("SVG reference points to an absent object")
            for reference in re.findall(r"url\(\s*['\"]?#([^)'\"]+)", value):
                if reference.strip() not in identifiers:
                    raise ValueError("SVG reference points to an absent object")
        if XML.QName(node.tag).localname == "style":
            for reference in re.findall(r"url\(\s*['\"]?#([^)'\"]+)", node.text or ""):
                if reference.strip() not in identifiers:
                    raise ValueError("SVG style reference points to an absent object")


def _raster_layers(root, viewbox, content_width, content_height):
    records = []
    for node in root.iter(f"{{{SVG_NS}}}image"):
        href = node.get("href", node.get(f"{{{XLINK_NS}}}href", ""))
        if not href.startswith("data:image/") or ";base64," not in href:
            raise ValueError("Composed raster content must be embedded")
        try:
            # SVG serializers may wrap embedded Base64 (Matplotlib does).
            # Ignore only ASCII whitespace, then keep strict alphabet/padding
            # validation so punctuation and Unicode lookalikes are rejected.
            encoded = re.sub(r"[ \t\r\n\f\v]", "", href.split(";base64,", 1)[1])
            raw = base64.b64decode(encoded, validate=True)
            with Image.open(io.BytesIO(raw)) as image:
                image.load()
                pixels = list(image.size)
        except Exception as exc:
            raise ValueError("Embedded raster image cannot be decoded") from exc
        # Effective resolution needs each image's geometric scaling. Declared
        # nested SVG viewports are measured, including aspect-ratio fitting.
        # Rotations/skews and unresolved CSS units remain unknown.
        scale_x = scale_y = 1.0
        known = True
        for ancestor in [node, *node.iterancestors()]:
            transform = ancestor.get("transform", "")
            consumed = ""
            for match in re.finditer(r"([A-Za-z]+)\s*\(([^)]*)\)", transform):
                consumed += match[0]
                values = [number(part, "SVG transform") for part in re.split(r"[\s,]+", match[2].strip()) if part]
                if match[1] == "scale" and len(values) in {1, 2}:
                    scale_x *= abs(values[0])
                    scale_y *= abs(values[-1])
                elif match[1] == "translate" and len(values) in {1, 2}:
                    pass
                elif match[1] == "matrix" and len(values) == 6 and values[1] == values[2] == 0:
                    scale_x *= abs(values[0])
                    scale_y *= abs(values[3])
                else:
                    known = False
            if transform and re.sub(r"\s", "", consumed) != re.sub(r"\s", "", transform):
                known = False
            if ancestor is not root and XML.QName(ancestor.tag).localname == "svg":
                try:
                    viewport_width = number(ancestor.get("width"), "nested viewport width", positive=True)
                    viewport_height = number(ancestor.get("height"), "nested viewport height", positive=True)
                    nested_viewbox = ancestor.get("viewBox")
                    if nested_viewbox:
                        values = [number(part, "nested viewBox") for part in re.split(r"[\s,]+", nested_viewbox.strip())]
                        if len(values) != 4 or values[2] <= 0 or values[3] <= 0:
                            raise ValueError("Invalid nested viewBox")
                        sx, sy = viewport_width / values[2], viewport_height / values[3]
                        aspect = ancestor.get("preserveAspectRatio", "xMidYMid meet").split()
                        if aspect and aspect[0] == "defer":
                            aspect = aspect[1:]
                        if not aspect or aspect[0] != "none":
                            factor = max(sx, sy) if "slice" in aspect else min(sx, sy)
                            sx = sy = factor
                        scale_x *= sx
                        scale_y *= sy
                except ValueError:
                    known = False
        try:
            width_units = number(node.get("width"), "raster width", positive=True)
            height_units = number(node.get("height"), "raster height", positive=True)
            aspect = node.get("preserveAspectRatio", "xMidYMid meet").split()
            if aspect and aspect[0] == "defer":
                aspect = aspect[1:]
            if not aspect or aspect[0] != "none":
                factors = [width_units / pixels[0], height_units / pixels[1]]
                factor = max(factors) if "slice" in aspect else min(factors)
                width_units, height_units = pixels[0] * factor, pixels[1] * factor
        except ValueError:
            known = False
            width_units = height_units = 0
        width_mm = width_units / viewbox[2] * content_width * scale_x
        height_mm = height_units / viewbox[3] * content_height * scale_y
        effective = [pixels[0] / width_mm * 25.4, pixels[1] / height_mm * 25.4] if known and width_mm and height_mm else None
        records.append({"object_id": node.get("id"), "pixels": pixels, "width_mm": width_mm if known else None,
                        "height_mm": height_mm if known else None, "effective_dpi": effective,
                        "resolution_status": "PASS" if effective else "UNVERIFIED"})
    return records


def compose_figure(spec: dict, project_dir: Path, out_dir: Path, theme: dict | None = None, artifacts: dict | None = None) -> dict:
    from .io import file_hash, resolve_input, resolve_output, write_json

    project_dir, out_dir = Path(project_dir), Path(out_dir)
    theme, artifacts = theme or {}, artifacts or {}
    figure_id = identifier(spec.get("id", "composition"))
    width = number(spec.get("width_mm", 180), "width_mm", positive=True)
    height = number(spec.get("height_mm", 120), "height_mm", positive=True)
    raw_panels = spec.get("panels", [])
    if not isinstance(raw_panels, list) or not raw_panels:
        raise ValueError("A composition requires at least one panel")
    root = canvas(width, height)
    root.set("data-figure-id", figure_id)
    element(root, "rect", id="canvas-background", x="0", y="0", width=fmt(width), height=fmt(height), fill=theme.get("background", "white"))
    panel_records, rectangles, inputs, used_ids, labels = [], [], [], {"canvas-background", "panel-labels"}, set()
    labels_layer = element(root, "g", id="panel-labels")
    for index, raw in enumerate(raw_panels):
        panel_id = identifier(raw.get("id"), "panel id")
        if panel_id in used_ids:
            raise ValueError("Panel identifiers must be unique")
        used_ids.add(panel_id)
        label = str(raw.get("label", chr(65 + index))).strip()
        if not label or label in labels:
            raise ValueError("Panel display labels must be nonempty and unique")
        labels.add(label)
        x = number(raw.get("x_mm"), "panel x", nonnegative=True)
        y = number(raw.get("y_mm"), "panel y", nonnegative=True)
        pw = number(raw.get("width_mm"), "panel width", positive=True)
        ph = number(raw.get("height_mm"), "panel height", positive=True)
        if x + pw > width + 1e-8 or y + ph > height + 1e-8:
            raise ValueError("Panel extends outside the fixed physical canvas")
        for ox, oy, ow, oh in rectangles:
            if min(x + pw, ox + ow) - max(x, ox) > 1e-8 and min(y + ph, oy + oh) - max(y, oy) > 1e-8:
                raise ValueError("Panel rectangles overlap; provide an explicit nonoverlapping layout")
        rectangles.append((x, y, pw, ph))
        source_figure = raw.get("figure_id")
        artifact = artifacts.get(source_figure) if source_figure else None
        if source_figure:
            if not artifact:
                raise ValueError(f"Panel artifact {source_figure!r} is missing")
            exports = artifact.get("exports", {})
            source = exports.get("svg") or exports.get("display_png") or exports.get("png")
            if not source:
                raise ValueError("Panel artifact has no supported SVG/PNG source")
            source_path = _artifact_path(project_dir, source)
        else:
            source_path = resolve_input(project_dir, raw.get("input", ""))
        if source_path.resolve().is_relative_to(out_dir.resolve()):
            raise ValueError("Composition output could overwrite its source; separate input/output directories")
        if source_path.suffix.lower() == ".svg":
            source_root, source_width, source_height, viewbox, linked = _read_svg(source_path, project_dir)
        elif source_path.suffix.lower() in {".png", ".jpg", ".jpeg"}:
            with Image.open(source_path) as image:
                image.load()
                pixel_width, pixel_height = image.size
            source_width, source_height = float(pixel_width), float(pixel_height)
            viewbox, linked = [0, 0, pixel_width, pixel_height], []
            source_root = canvas(source_width, source_height)
            element(source_root, "image", id="raster-content", x="0", y="0", width=pixel_width, height=pixel_height,
                    href=image_uri(source_path), preserveAspectRatio="xMidYMid meet")
        else:
            raise ValueError("Panels must be SVG/PNG/JPEG; standardize TIFF measurement images first")
        scale = min(pw / source_width, ph / source_height)
        content_width, content_height = source_width * scale, source_height * scale
        content_x, content_y = x + (pw - content_width) / 2, y + (ph - content_height) / 2
        _prefix_ids(source_root, panel_id)
        rasters = _raster_layers(source_root, viewbox, content_width, content_height)
        group = element(root, "g", id=panel_id, data_panel_id=panel_id, data_figure_id=source_figure)
        viewport = element(group, "svg", x=fmt(content_x), y=fmt(content_y), width=fmt(content_width), height=fmt(content_height),
                           viewBox=" ".join(fmt(value) for value in viewbox), preserveAspectRatio="xMidYMid meet", overflow="hidden")
        for key, value in source_root.attrib.items():
            if key not in {"width", "height", "viewBox", "x", "y", "id", "version", "preserveAspectRatio"}:
                viewport.set(key, value)
        if source_root.get("id"):
            viewport.set("id", source_root.get("id"))
        for child in source_root:
            viewport.append(clone(child))
        label_size = number(theme.get("panel_label_size_mm", 4), "panel label size", positive=True)
        label_x = number(raw.get("label_x_mm", x), "panel label x", nonnegative=True)
        label_y = number(raw.get("label_y_mm", max(y - 1.5, label_size)), "panel label y", nonnegative=True)
        if label_x > width or label_y > height:
            raise ValueError("Panel label lies outside the fixed canvas")
        text(labels_layer, label, label_x, label_y, size=label_size, family=theme.get("font_family", "Arial"),
             font_weight="bold", id=f"{panel_id}-label", fill=theme.get("text_color", "#172b3a"))
        relative_source = source_path.resolve().relative_to(project_dir.resolve()).as_posix()
        source_hash = file_hash(source_path)
        inputs.append({"path": relative_source, "sha256": source_hash})
        for linked_path in linked:
            inputs.append({"path": linked_path.relative_to(project_dir.resolve()).as_posix(), "sha256": file_hash(linked_path)})
        panel_records.append({"id": panel_id, "label": label, "figure_id": source_figure,
                              "input": relative_source, "sha256": source_hash,
                              "x_mm": x, "y_mm": y, "width_mm": pw, "height_mm": ph,
                              "content_x_mm": content_x, "content_y_mm": content_y,
                              "content_width_mm": content_width, "content_height_mm": content_height,
                              "label_x_mm": label_x, "label_y_mm": label_y,
                              "raster_layers": rasters, "editable": artifact.get("editable", "Live source SVG objects" if source_path.suffix.lower() == ".svg" else "Replaceable raster") if artifact else "Live source SVG objects" if source_path.suffix.lower() == ".svg" else "Replaceable raster"})
    # Labels always sit above all panels.
    root.remove(labels_layer)
    root.append(labels_layer)
    _validate_references(root)
    out_dir.mkdir(parents=True, exist_ok=True)
    svg_path = resolve_output(out_dir, f"{figure_id}.svg")
    layout_path = resolve_output(out_dir, f"{figure_id}.layout.json")
    if svg_path.resolve() in {resolve_input(project_dir, entry["path"]).resolve() for entry in inputs}:
        raise ValueError("Composition output would overwrite a source panel")
    save_svg(root, svg_path)
    layout = {"id": figure_id, "width_mm": width, "height_mm": height, "dpi": spec.get("dpi", 300), "panels": panel_records}
    write_json(layout_path, layout)
    rasters = [{**raster, "panel_id": panel["id"]} for panel in panel_records for raster in panel["raster_layers"]]
    metadata = {"figure_id": figure_id, "width_mm": width, "height_mm": height, "panels": panel_records,
                "raster_layers": rasters, "vector_content": "Original SVG elements retained; no whole-figure rasterization in SVG"}
    checks = [check("composition_layout", "PASS", {"layout": str(layout_path), "panels": len(panel_records)}, "Declared physical canvas, nonoverlapping panel rectangles, unique stable IDs/labels"),
              check("composition_vector_retention", "PASS", "SVG elements inline; raster layers individually embedded", "Source vector/live-text objects retained in SVG; raster content remains raster"),
              check("composition_resolution_recorded", "PASS" if all(layer["effective_dpi"] for layer in rasters) else "UNVERIFIED", rasters, "Effective DPI at final panel size; not a claim of meeting a journal threshold"),
              check("composition_visual_review", "UNVERIFIED", "Review final exported figure at physical size", "Panel labels, readability, shared scales/legends, and layout quality"),
              check("composition_scientific_review", "UNVERIFIED", "Review panel sources and caption associations", "Scientific consistency between panels")]
    return finish("composition", spec, out_dir, svg_path, width, metadata, checks,
                  {"text": "live where source text was live", "panels": "independent SVG groups and source artifacts", "layout": "editable JSON/SVG", "raster_content": bool(rasters)},
                  inputs, {"layout": str(layout_path)})

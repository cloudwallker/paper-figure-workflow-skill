"""Import supplied SVG/raster figures with provenance and immutable sources."""
from __future__ import annotations

import copy
import base64
import binascii
import io
import hashlib
import math
from pathlib import Path
import re
import shutil
import xml.etree.ElementTree as ET

from .io import artifact_result, export_svg, file_hash, resolve_input, write_json


def _raster_uri(payload, declared_mime=None):
    """Allow inert raster bytes, including existing data URIs, before export."""
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(io.BytesIO(payload)) as image:
            kind, pixels = image.format, list(image.size)
            image.verify()
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ValueError("SVG resources must be readable local PNG/JPEG rasters") from exc
    mime = {"PNG": "image/png", "JPEG": "image/jpeg"}.get(kind)
    if mime is None or (declared_mime is not None and mime != declared_mime):
        raise ValueError("SVG data resources allow PNG/JPEG only, matching their declared MIME type")
    return "data:" + mime + ";base64," + base64.b64encode(payload).decode("ascii"), pixels


def _css_safe(value):
    # CSS escapes can hide URL functions; portable imported figures have no need
    # for escaped declarations or external font/style loading.
    if "\\" in value or re.search(r"@\s*(import|font-face)\b", value, re.I):
        raise ValueError("External SVG CSS must not load styles/fonts or use escaped declarations")
    urls = re.findall(r"url\s*\((.*?)\)", value, re.I | re.S)
    for url in urls:
        if not re.fullmatch(r"#[A-Za-z_][\w.:-]*", url.strip().strip("\"'")):
            raise ValueError("External SVG CSS URLs must reference local SVG object IDs")


def _freeze_svg(source, project_dir, out_dir, resources):
    """Validate static SVG and embed explicitly declared project-local rasters.

    The original SVG and its resource files remain immutable. Remote fetching,
    scripts, event handlers, animation, XML entities and nested active SVG data
    are refused before invoking the SVG backend.
    """
    from .export import inspect_svg
    raw = source.read_text(encoding="utf-8-sig")
    if re.search(r"<!DOCTYPE|<!ENTITY|<\?xml-stylesheet", raw, re.I):
        raise ValueError("External SVG XML entities/stylesheets are unsupported")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError("External input is not readable SVG XML") from exc
    if root.tag.rsplit("}", 1)[-1] != "svg":
        raise ValueError("External input must have an SVG document root")
    if not isinstance(resources, list):
        raise ValueError("SVG resources must be an explicit list of {href, path}")
    declared = {}
    for item in resources:
        if not isinstance(item, dict) or not isinstance(item.get("href"), str) or not item["href"].strip():
            raise ValueError("SVG resource declaration requires href and a local project path")
        href = item["href"]
        if href in declared or href.startswith(("#", "data:", "/", "\\")) or re.search(r"^[A-Za-z][A-Za-z0-9+.-]*:", href):
            raise ValueError("SVG resource href must be a unique relative local reference")
        resource = resolve_input(project_dir, item.get("path", ""))
        if resource.is_relative_to(out_dir):
            raise ValueError("External output directory must not contain immutable resource inputs")
        payload = resource.read_bytes()
        checksum = hashlib.sha256(payload).hexdigest()
        if file_hash(resource) != checksum:
            raise ValueError("SVG resource changed while reading its immutable snapshot")
        uri, pixels = _raster_uri(payload)
        declared[href] = {"href": href, "path": item["path"], "sha256": checksum,
                          "pixels": pixels, "uri": uri, "source": resource, "used": False}
    active = {"script", "foreignObject", "animate", "animateMotion", "animateTransform", "set", "discard",
              "iframe", "object", "embed", "audio", "video", "link"}
    for element in root.iter():
        tag = element.tag.rsplit("}", 1)[-1]
        if tag in active:
            raise ValueError("External SVG active/animated content is unsupported")
        if tag == "style":
            _css_safe(element.text or "")
        for key, value in list(element.attrib.items()):
            name = key.rsplit("}", 1)[-1]
            if name.lower().startswith("on"):
                raise ValueError("External SVG event handlers are unsupported")
            if name == "base":
                raise ValueError("External SVG xml:base may redirect local resources")
            _css_safe(value)
            if name != "href":
                continue
            if value.startswith("#"):
                continue
            if tag not in {"image", "feImage"}:
                raise ValueError("SVG external references are limited to explicitly supplied raster image resources")
            if value.startswith("data:"):
                match = re.fullmatch(r"data:(image/png|image/jpeg);base64,([A-Za-z0-9+/=\s]+)", value)
                if not match:
                    raise ValueError("SVG embedded data must be inert base64 PNG/JPEG")
                try:
                    payload = base64.b64decode(re.sub(r"\s+", "", match[2]), validate=True)
                except (binascii.Error, ValueError) as exc:
                    raise ValueError("SVG raster data URI has invalid base64") from exc
                element.set(key, _raster_uri(payload, match[1])[0])
            elif value in declared:
                element.set(key, declared[value]["uri"])
                declared[value]["used"] = True
            else:
                raise ValueError("SVG external resources must be explicitly declared as project-local PNG/JPEG")
    if any(not item["used"] for item in declared.values()):
        raise ValueError("Declared SVG resources must match image references in the source")
    source_dir = out_dir / "source"
    source_dir.mkdir(parents=True, exist_ok=True)
    frozen = source_dir / "frozen.svg"
    ET.ElementTree(root).write(frozen, encoding="utf-8", xml_declaration=True)
    records, used_names = [], set()
    for item in declared.values():
        original = item["source"]
        if file_hash(original) != item["sha256"]:
            raise ValueError("SVG resource changed while freezing its snapshot")
        filename = original.name
        if filename.lower() in used_names:
            filename = item["sha256"][:16] + "-" + filename
        used_names.add(filename.lower())
        destination = source_dir / "resources" / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(original, destination)
        if file_hash(destination) != item["sha256"]:
            raise ValueError("SVG resource changed while copying its immutable snapshot")
        record = {key: item[key] for key in ("href", "path", "sha256", "pixels")}
        record["snapshot"] = str(destination)
        records.append(record)
    write_json(source_dir / "local-resources.json", records)
    return frozen, inspect_svg(frozen), records


def render_external(spec: dict, project_dir: Path, out_dir: Path, theme: dict | None = None) -> dict:
    """Preserve an existing local figure; never infer validity from its origin."""
    from .graphics_support import number
    source = resolve_input(Path(project_dir), spec.get("input", ""))
    out_dir = Path(out_dir).resolve()
    if source.is_relative_to(out_dir):
        raise ValueError("External output directory must not contain the immutable input")
    checksum = file_hash(source)
    provenance = copy.deepcopy(spec.get("provenance", {}))
    if not isinstance(provenance, dict):
        raise ValueError("provenance must record source/license/review evidence in an object")
    if source.suffix.lower() == ".svg":
        frozen, info, resources = _freeze_svg(source, Path(project_dir).resolve(), out_dir, spec.get("resources", []))
        width = number(spec.get("width_mm", info["width_mm"]), "width_mm", positive=True)
        if not math.isclose(width, info["width_mm"], abs_tol=0.02):
            raise ValueError("Imported SVG width must preserve its declared canvas; scale the panel in composition")
        if "height_mm" in spec and not math.isclose(float(spec["height_mm"]), info["height_mm"], abs_tol=0.02):
            raise ValueError("Imported SVG height must preserve its declared canvas")
        dpi = number(spec.get("dpi", 300), "dpi", positive=True)
        if not dpi.is_integer():
            raise ValueError("dpi must be an integer")
        exports = export_svg(frozen, out_dir, width, int(dpi))
        metadata = {"width_mm": width, "height_mm": info["height_mm"], "svg": info,
                    "local_resources": resources,
                    "raster_layers": [{"content": "external SVG embedded raster", "effective_dpi": None}] * info["image_count"]}
        result = artifact_result("external", out_dir, exports, metadata, [])
        result["editable"] = {"text": info["text_count"] > 0, "svg_objects": True, "raster_content": info["image_count"] > 0,
                              "scope": "Supplied SVG text/objects preserved; semantic object structure is not certified"}
    elif source.suffix.lower() in {".png", ".jpg", ".jpeg", ".tif", ".tiff"}:
        from .images import standardize_image
        image_spec = {key: copy.deepcopy(spec[key]) for key in ("id", "input", "width_mm", "height_mm", "dpi", "annotations", "formats", "crop", "window", "frame") if key in spec}
        result = standardize_image(image_spec, project_dir, out_dir, theme)
        result["kind"] = "external"
        result["checks"] = [check for check in result["checks"] if check["code"] not in {"image_scientific_review", "image_calibrated_scale", "image_batch_policy"}]
        for raster in result["metadata"]["raster_layers"]:
            raster["content"] = "supplied external raster figure"
    else:
        raise ValueError("External figures require a self-contained SVG or PNG/JPEG/TIFF")
    if file_hash(source) != checksum:
        raise ValueError("External source changed during rendering; retry a stable snapshot")
    result["metadata"].update(source_input=spec["input"], source_sha256=checksum, provenance=provenance)
    result["checks"].extend([
        {"code": "external_source_immutable", "status": "PASS", "evidence": {"input": spec["input"], "sha256": checksum}, "scope": "Original local source bytes preserved before and after export"},
        {"code": "external_provenance", "status": "UNVERIFIED", "evidence": provenance or "No source/permission evidence supplied", "scope": "Source, attribution and permission must be verified; presence of metadata alone is not evidence of validity"},
        {"code": "external_scientific_review", "status": "UNVERIFIED", "evidence": provenance.get("evidence", "Author review required"), "scope": "Imported source correctness and agreement with the paper claim are not automatically certified"}])
    result["inputs"] = [{"path": spec["input"], "hash": checksum}]
    for resource in result["metadata"].get("local_resources", []):
        if file_hash(resolve_input(Path(project_dir), resource["path"])) != resource["sha256"]:
            raise ValueError("External raster resource changed during rendering")
        result["inputs"].append({"path": resource["path"], "sha256": resource["sha256"]})
    source_dir = out_dir / "source"
    source_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, source_dir / ("original" + source.suffix.lower()))
    write_json(source_dir / "provenance.json", provenance)
    return result

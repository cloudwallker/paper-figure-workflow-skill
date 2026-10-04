"""Recorded image display processing with untouched originals and SVG overlays."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from .graphics_support import canvas, check, clone, element, finish, fmt, identifier, image_uri, number, save_svg, text


def _window(value):
    if value is None:
        return None
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError("window must be an explicit [low, high] display interval")
    low, high = number(value[0], "window low"), number(value[1], "window high")
    if high <= low:
        raise ValueError("window high must exceed window low")
    return [low, high]


def _crop(value, size):
    if value is None:
        return [0, 0, size[0], size[1]]
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError("crop must be an explicit [left, top, right, bottom] pixel rectangle")
    crop = [number(part, "crop coordinate", nonnegative=True) for part in value]
    if any(not part.is_integer() for part in crop):
        raise ValueError("Crop coordinates must be integer source pixels")
    left, top, right, bottom = map(int, crop)
    if right <= left or bottom <= top or right > size[0] or bottom > size[1]:
        raise ValueError("Crop must be a nonempty rectangle inside the original")
    return [left, top, right, bottom]


def _display_image(original, crop, window):
    displayed = original.crop(tuple(crop))
    native = original.mode in {"I", "F", "I;16", "I;16L", "I;16B", "I;16N"}
    if native and window is None:
        raise ValueError("Native 16-bit/integer/float images require an explicit display window")
    if window is not None:
        if displayed.mode not in {"L", "RGB", "RGBA", "I", "F", "I;16", "I;16L", "I;16B", "I;16N"}:
            raise ValueError("Display windows require intensity data or an explicit RGB conversion")
        array = np.array(displayed, dtype=np.float64)
        if not np.isfinite(array).all():
            raise ValueError("Nonfinite measurement pixels require an explicit scientific handling decision")
        alpha = None
        if displayed.mode == "RGBA":
            alpha, array = array[..., 3].copy(), array[..., :3]
        array = np.rint(np.clip((array - window[0]) / (window[1] - window[0]), 0, 1) * 255).astype(np.uint8)
        if alpha is not None:
            array = np.concatenate((array, alpha.astype(np.uint8)[..., None]), axis=-1)
        displayed = Image.fromarray(array)
    elif displayed.mode not in {"L", "RGB", "RGBA"}:
        displayed = displayed.convert("RGBA" if "transparency" in displayed.info else "RGB")
    return displayed


def standardize_image(spec: dict, project_dir: Path, out_dir: Path, theme: dict | None = None) -> dict:
    from .io import file_hash, resolve_input, resolve_output, write_json

    theme = theme or {}
    figure_id = identifier(spec.get("id", "image"))
    if any(key in spec for key in ("gamma", "auto_contrast", "enhance", "denoise", "resize", "operations")):
        raise ValueError("Only recorded crop and linear display-window processing are supported; scientific-image alteration is unsupported")
    original_path = resolve_input(Path(project_dir), spec.get("input", ""))
    out_dir = Path(out_dir)
    if original_path.resolve().is_relative_to(out_dir.resolve()):
        raise ValueError("Output directory contains the original and could overwrite it; separate input/output directories")
    display_path = resolve_output(out_dir, f"{figure_id}.display.png")
    svg_path = resolve_output(out_dir, f"{figure_id}.svg")
    overlay_path = resolve_output(out_dir, f"{figure_id}.overlay.svg")
    record_path = resolve_output(out_dir, f"{figure_id}.processing.json")
    if original_path.resolve() in {path.resolve() for path in (display_path, svg_path, overlay_path, record_path)}:
        raise ValueError("Output would overwrite the immutable original image")
    original_hash = file_hash(original_path)
    window = _window(spec.get("window"))
    original = Image.open(original_path)
    try:
        if original.format not in {"PNG", "JPEG", "TIFF"}:
            raise ValueError("Experimental-image input must be PNG, JPEG, or TIFF")
        frame_count = getattr(original, "n_frames", 1)
        if frame_count > 1 and "frame" not in spec:
            raise ValueError("Multipage TIFF requires an explicit frame index")
        frame = spec.get("frame", 0)
        if isinstance(frame, bool) or not isinstance(frame, int) or frame < 0 or frame >= frame_count:
            raise ValueError("frame is outside the source image")
        original.seek(frame)
        original.load()
        original_mode, original_pixels = original.mode, list(original.size)
        crop = _crop(spec.get("crop"), original.size)
        display = _display_image(original, crop, window)
    finally:
        # TIFF may retain a second file descriptor after load()/seek(). Explicit
        # close is required on Windows, including the missing-window error path.
        original.close()
    batch_id = spec.get("batch_id")
    policy = spec.get("batch_policy")
    if batch_id:
        if not isinstance(policy, dict) or "crop" not in policy or "window" not in policy:
            raise ValueError("Comparison batches require a shared explicit crop/window policy")
        policy_crop = _crop(policy["crop"], tuple(original_pixels))
        policy_window = _window(policy["window"])
        if policy_crop != crop or policy_window != window:
            raise ValueError("Image processing disagrees with its comparison-batch policy")
        policy = {"crop": policy_crop, "window": policy_window}
    width = number(spec.get("width_mm", 80), "width_mm", positive=True)
    height = width * display.height / display.width
    if "height_mm" in spec and abs(number(spec["height_mm"], "height_mm", positive=True) - height) > 0.01:
        raise ValueError("Experimental images must preserve pixel aspect ratio")
    if number(spec.get("pixel_aspect", 1), "pixel_aspect", positive=True) != 1:
        raise ValueError("Nonsquare pixels require an explicit specialist calibration/layout")
    calibration = spec.get("calibration")
    calibration_record = None
    if calibration is not None:
        if not isinstance(calibration, dict):
            raise ValueError("calibration must include units_per_pixel, unit, and source")
        calibration_record = {"units_per_pixel": number(calibration.get("units_per_pixel"), "units_per_pixel", positive=True),
                              "unit": str(calibration.get("unit", "")).strip(), "source": str(calibration.get("source", "")).strip()}
        if not calibration_record["unit"] or not calibration_record["source"]:
            raise ValueError("Calibration requires a unit and source evidence")
    scale = spec.get("scale_bar")
    scale_record = None
    if scale is not None:
        if calibration_record is None:
            raise ValueError("A scale bar cannot be inferred without calibration evidence")
        length = number(scale.get("length"), "scale-bar length", positive=True)
        unit = str(scale.get("unit", calibration_record["unit"]))
        if unit != calibration_record["unit"]:
            raise ValueError("Scale-bar unit must match its calibration; no implicit unit conversion")
        length_pixels = length / calibration_record["units_per_pixel"]
        length_mm = length_pixels * width / display.width
        x = number(scale.get("x_mm", width - length_mm - 4), "scale-bar x", nonnegative=True)
        y = number(scale.get("y_mm", height - 5), "scale-bar y", nonnegative=True)
        if x + length_mm > width or y + 1 > height or y < 3:
            raise ValueError("Calibrated scale bar does not fit the image panel")
        scale_record = {"length": length, "unit": unit, "length_pixels": length_pixels,
                        "length_mm": length_mm, "x_mm": x, "y_mm": y, "calibration_source": calibration_record["source"]}
    annotations = []
    annotation_ids = {"scale-bar", "scale-bar-label", "annotations"}
    for raw in spec.get("annotations", []):
        annotation_id = identifier(raw.get("id"), "annotation id")
        if annotation_id in annotation_ids:
            raise ValueError("Annotation identifiers must be unique")
        annotation_ids.add(annotation_id)
        x = number(raw.get("x_mm"), "annotation x", nonnegative=True)
        y = number(raw.get("y_mm"), "annotation y", nonnegative=True)
        label = str(raw.get("text", "")).strip()
        if not label or x > width or y > height:
            raise ValueError("Annotations require text and coordinates inside the image")
        annotations.append({"id": annotation_id, "text": label, "x_mm": x, "y_mm": y})
    out_dir.mkdir(parents=True, exist_ok=True)
    display.save(display_path, format="PNG")
    overlay = canvas(width, height)
    layer = element(overlay, "g", id="annotations")
    if scale_record:
        element(layer, "line", id="scale-bar", x1=fmt(scale_record["x_mm"]), x2=fmt(scale_record["x_mm"] + scale_record["length_mm"]),
                y1=fmt(scale_record["y_mm"]), y2=fmt(scale_record["y_mm"]), stroke=scale.get("color", "white"), stroke_width="0.8", data_length_pixels=fmt(scale_record["length_pixels"]))
        text(layer, f"{fmt(scale_record['length'])} {scale_record['unit']}", scale_record["x_mm"] + scale_record["length_mm"] / 2,
             scale_record["y_mm"] - 1.5, anchor="middle", size=theme.get("annotation_font_size_mm", 3), family=theme.get("font_family", "Arial"),
             fill=scale.get("color", "white"), id="scale-bar-label")
    for annotation in annotations:
        text(layer, annotation["text"], annotation["x_mm"], annotation["y_mm"], size=theme.get("annotation_font_size_mm", 3),
             family=theme.get("font_family", "Arial"), id=annotation["id"], fill=theme.get("annotation_color", "white"))
    save_svg(overlay, overlay_path)
    root = canvas(width, height)
    root.set("data-figure-id", figure_id)
    element(root, "image", id="image-content", x="0", y="0", width=fmt(width), height=fmt(height),
            href=image_uri(display_path), preserveAspectRatio="xMidYMid meet", data_pixel_width=display.width, data_pixel_height=display.height)
    root.append(clone(layer))
    save_svg(root, svg_path)
    original_unchanged = file_hash(original_path) == original_hash
    if not original_unchanged:
        raise ValueError("Original input changed during rendering; discard this version and retry")
    raster = {"pixel_width": display.width, "pixel_height": display.height, "width_mm": width, "height_mm": height,
              "effective_dpi": [display.width / width * 25.4, display.height / height * 25.4], "content": "experimental-image display"}
    metadata = {"figure_id": figure_id, "width_mm": width, "height_mm": height,
                "original_input": spec["input"], "original_sha256": original_hash, "original_mode": original_mode,
                "original_pixels": original_pixels, "frame": frame, "frame_count": frame_count,
                "crop": crop, "window": window, "display_pixels": list(display.size), "display_mode": display.mode,
                "batch_id": batch_id, "batch_policy": policy, "calibration": calibration_record, "scale_bar": scale_record,
                "annotations": annotations, "operations": ["crop", "linear-window-to-8bit" if window is not None else "preserve-8bit-display"],
                "raster_layers": [raster]}
    write_json(record_path, metadata)
    checks = [check("image_original_immutable", "PASS", {"input": spec["input"], "sha256": original_hash}, "Source bytes unchanged before/after processing"),
              check("image_processing_recorded", "PASS", {"record": str(record_path), "crop": crop, "window": window}, "Pixel-preserving crop and explicit display interval; no image enhancement"),
              check("image_batch_policy", "PASS" if batch_id else "UNVERIFIED", {"batch_id": batch_id, "policy": policy}, "This image agrees with its declared policy; project QA compares all batch members"),
              check("image_calibrated_scale", "PASS" if scale_record else "UNVERIFIED", scale_record or "No scale bar requested; physical pixel scale has not been inferred", "Scale-bar geometry follows provided calibration; calibration validity requires scientific review"),
              check("image_scientific_review", "UNVERIFIED", "Confirm calibration, crop, batch membership, and displayed evidence", "Author review of scientific image processing"),
              check("image_visual_review", "UNVERIFIED", "Review final-size image and independent overlay", "Legibility, contrast, annotation attribution")]
    return finish("image", spec, out_dir, svg_path, width, metadata, checks,
                  {"text": "live", "annotations": "independent SVG overlay", "image": "replaceable raster with recorded crop/window", "raster_content": True},
                  [{"path": spec["input"], "sha256": original_hash}],
                  {"overlay_svg": str(overlay_path), "display_png": str(display_path), "processing": str(record_path)})

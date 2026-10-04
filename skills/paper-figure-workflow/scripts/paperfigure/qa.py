"""Evidence-bound project gates and audits of actual exported files."""
from __future__ import annotations

from copy import deepcopy
import math
from pathlib import Path
import re

from .io import file_hash, object_hash, resolve_input

STATUSES = {"PASS", "FAIL", "UNVERIFIED", "NA", "WARN"}
CRITICAL_SCIENCE = {"data_mapping", "numeric_summary", "statistical_assumptions",
    "diagram_relationship_fidelity", "diagram_scientific_interpretation",
    "image_original_immutable", "image_processing_recorded", "image_scientific_review",
    "scientific_relationship"}


def _check(code, status, evidence, scope):
    return {"code": code, "status": status, "evidence": evidence, "scope": scope}


def _positive(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def audit_exports(root: Path, figure: dict, profile: dict | None = None) -> dict:
    """Read SVG geometry/embedded bytes, PDF page geometry, and PNG pixels.

    No metadata DPI claim is trusted. Unsupported SVG transforms retain unknown
    effective DPI. This audit does not judge typography or scientific meaning.
    """
    from PIL import Image
    from .pdf_backend import open_pdf, Rect
    from .composition import _read_svg, _raster_layers

    root = Path(root).resolve()
    profile = profile or {}
    fid = figure["id"]
    artifact = figure.get("artifact", {})
    exports = artifact.get("exports", {})
    meta = artifact.get("metadata", {})
    if figure.get("role", "main") == "panel":
        profile = {"name": "declared intermediate panel", "dpi": figure.get("dpi", meta.get("render", {}).get("dpi", 300)),
                   "formats": figure.get("formats", ["svg", "pdf", "png"])}
    observed, errors, checks = {}, [], []
    svg = exports.get("svg")
    if svg:
        try:
            node, width, height, viewbox, linked = _read_svg(resolve_input(root, svg), root)
            if linked:
                raise ValueError("Final SVG contains external image links")
            observed["svg"] = {"width_mm": width, "height_mm": height,
                "raster_layers": _raster_layers(node, viewbox, width, height),
                "live_text": sum(n.tag.rsplit("}", 1)[-1] == "text" for n in node.iter() if isinstance(n.tag, str))}
        except Exception as exc:
            errors.append({"format": "svg", "reason": str(exc)})
    pdf = exports.get("pdf")
    if pdf:
        try:
            with open_pdf(resolve_input(root, pdf)) as doc:
                if len(doc) != 1:
                    raise ValueError("A figure PDF must have exactly one page")
                page = doc[0]
                layers = []
                for image in page.get_image_info(xrefs=True):
                    rect = Rect(image["bbox"])
                    layers.append({"pixels": [image["width"], image["height"]],
                        "width_mm": rect.width * 25.4 / 72, "height_mm": rect.height * 25.4 / 72,
                        "effective_dpi": image["effective_dpi"]})
                observed["pdf"] = {"width_mm": page.rect.width * 25.4 / 72,
                                   "height_mm": page.rect.height * 25.4 / 72, "raster_layers": layers}
        except Exception as exc:
            errors.append({"format": "pdf", "reason": str(exc)})
    for fmt in ("png", "tiff"):
        if exports.get(fmt):
            try:
                with Image.open(resolve_input(root, exports[fmt])) as image:
                    image.load()
                    pixels = list(image.size)
                canvas = observed.get("svg") or observed.get("pdf")
                observed[fmt] = {"pixels": pixels, "effective_dpi":
                    [pixels[0] / canvas["width_mm"] * 25.4, pixels[1] / canvas["height_mm"] * 25.4] if canvas else None}
            except Exception as exc:
                errors.append({"format": fmt, "reason": str(exc)})
    render = meta.get("render", {})
    expected = [figure.get("width_mm", meta.get("width_mm", render.get("width_mm"))),
                figure.get("height_mm", meta.get("height_mm", render.get("height_mm")))]
    mismatches = []
    canvas = observed.get("svg") or observed.get("pdf")
    if canvas:
        for fmt in ("svg", "pdf"):
            if fmt in observed:
                got = [observed[fmt]["width_mm"], observed[fmt]["height_mm"]]
                for index in range(2):
                    if _positive(expected[index]) and abs(got[index] - expected[index]) > .08:
                        mismatches.append({"format": fmt, "actual_mm": got, "expected_mm": expected})
                if any(abs(got[i] - canvas[key]) > .08 for i, key in enumerate(("width_mm", "height_mm"))):
                    mismatches.append({"format": fmt, "reason": "SVG/PDF physical canvas mismatch"})
        requested_dpi = figure.get("dpi", render.get("dpi", 300))
        if _positive(requested_dpi):
            for fmt in ("png", "tiff"):
                if fmt in observed:
                    want = [canvas[key] / 25.4 * requested_dpi for key in ("width_mm", "height_mm")]
                    if any(abs(a - b) > 1.5 for a, b in zip(observed[fmt]["pixels"], want)):
                        mismatches.append({"format": fmt, "actual_pixels": observed[fmt]["pixels"], "expected_pixels": want})
    dims = "FAIL" if errors or mismatches else "PASS" if canvas and all(f in observed for f in ("svg", "pdf", "png")) else "UNVERIFIED"
    checks.append(_check("EXPORT_DIMENSIONS_" + fid, dims,
        {"observed": observed, "expected_mm": expected, "errors": errors, "mismatches": mismatches},
        "Actual SVG/PDF physical dimensions and raster pixel canvas; no visual/scientific review"))
    target_fields = ("width_mm", "height_mm", "min_width_mm", "max_width_mm", "min_height_mm", "max_height_mm", "allowed_widths_mm")
    constraints = {key: profile[key] for key in target_fields if key in profile}
    target_errors = []
    if canvas:
        for axis in ("width_mm", "height_mm"):
            actual = canvas[axis]
            for key, direction in ((axis, "equal"), ("min_" + axis, "min"), ("max_" + axis, "max")):
                if key not in constraints:
                    continue
                wanted = constraints[key]
                if not _positive(wanted):
                    target_errors.append({"constraint": key, "reason": "Target geometry requires a positive finite number"})
                elif direction == "equal" and abs(actual - wanted) > .08 or direction == "min" and actual < wanted - .08 or direction == "max" and actual > wanted + .08:
                    target_errors.append({"constraint": key, "expected_mm": wanted, "actual_mm": actual})
        if "allowed_widths_mm" in constraints:
            allowed = constraints["allowed_widths_mm"]
            if not isinstance(allowed, list) or not allowed or not all(_positive(value) for value in allowed):
                target_errors.append({"constraint": "allowed_widths_mm", "reason": "Allowed widths must be a nonempty list of positive finite millimetres"})
            elif not any(abs(canvas["width_mm"] - value) <= .08 for value in allowed):
                target_errors.append({"constraint": "allowed_widths_mm", "expected_mm": allowed, "actual_mm": canvas["width_mm"]})
    checks.append(_check("EXPORT_TARGET_SIZE_" + fid, "FAIL" if target_errors else "PASS" if canvas else "UNVERIFIED",
        {"constraints": constraints, "actual_mm": [canvas["width_mm"], canvas["height_mm"]] if canvas else None, "errors": target_errors},
        "Only declared target geometry constraints, measured separately from per-figure requested canvas; unspecified journal rules are not inferred"))
    threshold = profile.get("dpi")
    raster_values = [v["effective_dpi"] for k, v in observed.items() if k in {"png", "tiff"}]
    if not _positive(threshold) or not raster_values or any(v is None for v in raster_values):
        dpi_status = "UNVERIFIED"
    else:
        dpi_status = "PASS" if all(min(v) >= threshold * .99 for v in raster_values) else "FAIL"
    checks.append(_check("EXPORT_DPI_" + fid, dpi_status, {"minimum_dpi": threshold, "actual": raster_values}, "Raster export resolution at the actual physical canvas"))
    layers = [layer for fmt in ("svg", "pdf") for layer in observed.get(fmt, {}).get("raster_layers", [])]
    if not layers and "svg" in observed:
        layer_status = "PASS"
    elif not _positive(threshold) or any(layer.get("effective_dpi") is None for layer in layers):
        layer_status = "UNVERIFIED"
    else:
        layer_status = "PASS" if all(min(layer["effective_dpi"]) >= threshold * .99 for layer in layers) else "FAIL"
    checks.append(_check("EXPORT_RASTER_DPI_" + fid, layer_status,
        {"minimum_dpi": threshold, "layers": layers, "vector_only": not layers and "svg" in observed},
        "Decoded embedded raster pixels at exported SVG/PDF placement size; unsupported transforms remain unknown"))
    required = profile.get("formats", profile.get("required_formats", ["svg", "pdf", "png"]))
    absent = [fmt for fmt in required if fmt not in observed] if isinstance(required, list) else ["invalid format requirement"]
    checks.append(_check("EXPORT_FORMATS_" + fid, "FAIL" if absent else "PASS", {"required": required, "missing": absent}, "Required files actually listed and available through the dimension audit"))
    return {"kind": "export-audit", "exports": {}, "metadata": observed, "checks": checks, "editable": {}, "inputs": []}


def _schema_checks(checks):
    invalid = []
    for check in checks:
        if not isinstance(check, dict):
            invalid.append("Check is not an object")
            continue
        status = check.get("status")
        if status not in STATUSES or not check.get("code") or not check.get("scope"):
            invalid.append({"code": check.get("code"), "reason": "Invalid status/code/scope"})
        elif status == "NA" and not str(check.get("reason", "")).strip():
            invalid.append({"code": check.get("code"), "reason": "NA requires an explicit applicability reason"})
        elif status == "NA" and check.get("code") in CRITICAL_SCIENCE:
            invalid.append({"code": check.get("code"), "reason": "Applicable scientific evidence cannot be waived with NA"})
        elif status == "PASS" and ("evidence" not in check or check["evidence"] is None):
            invalid.append({"code": check.get("code"), "reason": "PASS requires evidence"})
    return invalid


def _confirmation(figure, layer):
    record = figure.get("confirmations", {}).get(layer, {})
    evidence = str(record.get("evidence", "")).strip()
    bound = record.get("fingerprint") == figure.get("fingerprint") and record.get("artifact_hash") == object_hash(figure.get("artifact", {}).get("hashes", {}))
    actor_ok = record.get("actor") == "author" if layer == "science" else record.get("actor") in {"author", "agent", "automatic"}
    meaningful = bool(evidence) and re.fullmatch(r"(NA|N/A|none|pass|通过|不适用)", evidence, re.I) is None
    valid = figure.get("status") == "BUILT" and record.get("status") == "PASS" and bound and actor_ok and meaningful and bool(record.get("at"))
    return valid, record


def document_freshness(root, project):
    """Compare document hashes and the same source/numbering fingerprint as CLI."""
    from .cli import document_fingerprint
    docs = project.get("documents", {})
    artifact = docs.get("artifact", {})
    if not artifact:
        return "UNVERIFIED", {"reason": "No built manuscript-side outputs"}
    errors = []
    for name, path in artifact.get("exports", {}).items():
        try:
            if file_hash(resolve_input(root, path)) != artifact.get("hashes", {}).get(name):
                errors.append("Changed manuscript export: " + name)
        except (ValueError, OSError):
            errors.append("Missing manuscript export: " + name)
    for path, checksum in artifact.get("protected_files", {}).items():
        try:
            if file_hash(resolve_input(root, path)) != checksum:
                errors.append("Changed manuscript resource/source: " + path)
        except (ValueError, OSError):
            errors.append("Missing manuscript resource/source: " + path)
    try:
        fresh = artifact.get("fingerprint") == document_fingerprint(root, project)
    except (ValueError, OSError):
        fresh = False
    if docs.get("status") == "STALE" or not fresh:
        errors.append("Manuscript inputs/numbering/confirmations changed")
    return ("FAIL" if errors else "PASS"), {"errors": errors, "fingerprint": artifact.get("fingerprint")}


def package_fingerprint(root, project):
    """Current semantic state plus actual protected bytes for package receipts."""
    artifacts = [f.get("artifact", {}) for f in project.get("figures", [])]
    artifacts.append(project.get("documents", {}).get("artifact", {}))
    current = {}
    for artifact in artifacts:
        for relative in set(artifact.get("exports", {}).values()) | set(artifact.get("protected_files", {})):
            try:
                current[relative] = file_hash(resolve_input(root, relative))
            except (ValueError, OSError):
                current[relative] = None
    fields = {key: project.get(key) for key in ("theme", "profile", "materials", "claims", "figures", "documents", "reviews", "manuscript")}
    return object_hash({"state": fields, "actual_files": current})


def _render_evidence(root, project, route):
    """Re-read current render records rather than accepting a status flag."""
    from .pdf_backend import open_pdf, Rect
    artifact = project.get("documents", {}).get("artifact", {})
    failures, valid = [], []
    expected_ids = {f["id"] for f in project.get("figures", []) if f.get("role", "main") != "panel"}
    requirements = {"readability", "panel_order", "references", "physical_size"}
    def meaningful(value):
        return isinstance(value, str) and bool(value.strip()) and re.fullmatch(r"\s*(NA|N/A|none|pass|通过|不适用)\s*", value, re.I) is None
    for entry in artifact.get("verification_records", []):
        if not isinstance(entry, dict):
            failures.append({"reason": "Invalid render evidence registry object"})
            continue
        if entry.get("route") != route:
            continue
        try:
            from .io import read_json
            path = resolve_input(root, entry["path"])
            if file_hash(path) != entry.get("sha256"):
                raise ValueError("Render evidence record bytes changed")
            record = read_json(path)
            source = resolve_input(root, artifact.get("exports", {}).get(route, ""))
            if record.get("route") != route or record.get("source_export") != route or record.get("source_path") != artifact["exports"][route]:
                raise ValueError("Render evidence does not reference the selected document route/source")
            source_sha = file_hash(source)
            if source_sha != entry.get("source_sha256") or source_sha != record.get("source_sha256"):
                raise ValueError("Render evidence source hash is no longer current")
            if record.get("source_fingerprint") != artifact.get("fingerprint"):
                raise ValueError("Render evidence is bound to a different document/input fingerprint")
            if record.get("reviewer") not in {"author", "agent"} or not meaningful(record.get("renderer")):
                raise ValueError("Real renderer provenance and review role are required")
            if record.get("rendered_pdf") != entry.get("rendered_pdf"):
                raise ValueError("Render PDF reference differs from the frozen record")
            pdf = resolve_input(root, entry["rendered_pdf"])
            rendered_sha = file_hash(pdf)
            if rendered_sha != entry.get("rendered_sha256") or rendered_sha != record.get("rendered_sha256"):
                raise ValueError("Rendered PDF bytes changed")
            captions = record.get("captions_review", {})
            if set(captions) != expected_ids or not all(meaningful(value) for value in captions.values()):
                raise ValueError("Current main/supplementary caption review coverage is incomplete")
            reviews = record.get("checks", {})
            if not requirements <= set(reviews) or not all(meaningful(reviews[key]) for key in requirements):
                raise ValueError("Complete readability/panel/reference/physical-size review evidence is required")
            text, images = "", 0
            with open_pdf(pdf) as rendered:
                reviewed = record.get("reviewed_pages", [])
                if not len(rendered) or any(not isinstance(page, int) or isinstance(page, bool) for page in reviewed) or sorted(reviewed) != list(range(1, len(rendered) + 1)):
                    raise ValueError("The actual full rendered page set has not been reviewed")
                if record.get("measured", {}).get("page_count") != len(rendered):
                    raise ValueError("Recorded page measurement differs from the actual render")
                for page in rendered:
                    text += page.get_text() + "\n"
                    for image in page.get_image_info():
                        images += 1
                        rect = Rect(image["bbox"])
                        if not page.rect.contains(rect) or rect.width <= 0 or rect.height <= 0:
                            raise ValueError("An embedded figure is outside the actual PDF page")
                        minimum = project.get("profile", {}).get("dpi", 300)
                        if image['effective_dpi'] is None:
                            raise ValueError("Actual final-document image transform has unverified effective DPI")
                        if not _positive(minimum) or min(image['effective_dpi']) < minimum * .99:
                            raise ValueError("Actual final-document raster DPI is below the declared threshold")
            if route == "docx" and images < len(expected_ids):
                raise ValueError("Actual DOCX render omits main/supplementary raster figures")
            for ident, mapping in artifact.get("metadata", {}).get("figure_map", {}).items():
                pattern = re.escape(str(mapping["label"])).replace(r"\ ", r"\s+") + r"(?!\d)"
                if not re.search(pattern, text):
                    raise ValueError("Actual render lacks current caption/reference label: " + ident)
            codes = {"CAPTION_FACTS", "DOCX_RENDER" if route == "docx" else "LATEX_COMPILE"}
            for code in codes:
                check = next((c for c in artifact.get("checks", []) if c.get("code") == code), {})
                cited = check.get("evidence", {}).get("record", {}) if isinstance(check.get("evidence"), dict) else {}
                if check.get("status") != "PASS" or cited.get("path") != entry["path"] or cited.get("sha256") != entry["sha256"]:
                    raise ValueError("Final check is not bound to this actual render record: " + code)
            valid.append(entry["path"])
        except Exception as exc:
            failures.append({"record": entry.get("path"), "reason": str(exc)})
    return bool(valid), {"route": route, "valid_records": valid, "errors": failures}


def audit_project(root: Path, project: dict | None = None) -> dict:
    """Aggregate measured checks and existing confirmations; never confirm authors."""
    from . import project as state
    root = Path(root).resolve()
    p = state.refresh(root) if project is None else state._refresh(root, deepcopy(project))
    figures, checks, reports = p.get("figures", []), [], []
    fresh = bool(figures) and all(f.get("status") == "BUILT" for f in figures)
    checks.append(_check("PROJECT_FRESHNESS", "PASS" if fresh else "FAIL",
        {f["id"]: f.get("status") for f in figures}, "Current input/spec/runtime fingerprints and protected-file hashes"))
    confirmed, technical, venue = fresh, fresh, fresh
    from .consistency import audit_consistency
    from .provenance import audit_provenance
    for audit in (audit_consistency(p), audit_provenance(root, p)):
        checks.extend(audit["checks"])
        if any(check["status"] == "FAIL" for check in audit["checks"]):
            confirmed = technical = False
    for figure in figures:
        fid = figure["id"]
        invalid = _schema_checks(figure.get("artifact", {}).get("checks", []))
        checks.append(_check("CHECK_SCHEMA_" + fid, "FAIL" if invalid else "PASS", {"invalid": invalid}, "Check contract validation; existing PASS claims do not prove science"))
        measured = audit_exports(root, figure, p.get("profile", {}))
        checks.extend(measured["checks"])
        exported_ok = all(c["status"] == "PASS" for c in measured["checks"])
        failed = [c["code"] for c in figure.get("artifact", {}).get("checks", []) if isinstance(c, dict) and c.get("status") == "FAIL"]
        checks.append(_check("ARTIFACT_FAILURES_" + fid, "FAIL" if failed else "PASS", {"failed": failed}, "Applicable failures cannot be overridden by broad layer confirmations"))
        technical = technical and not invalid and not failed and exported_ok
        confirmed = confirmed and not invalid and not failed and exported_ok
        layers = {}
        for layer in ("science", "visual", "technical", "venue"):
            valid, record = _confirmation(figure, layer)
            layers[layer] = valid
            review_check = _check(("AUTHOR_SCIENCE_" if layer == "science" else "CONFIRM_" + layer.upper() + "_") + fid,
                "PASS" if valid else "UNVERIFIED", record or {"reason": "No current evidence-bound confirmation"},
                "Existing review bound to current spec, inputs and export hashes; science requires author actor")
            if layer == "venue" and figure.get("role", "main") == "panel":
                review_check.update(status="NA", reason="Intermediate panel is not individually submitted; venue thresholds apply to its final main/supplementary composition")
            checks.append(review_check)
        confirmed = confirmed and all(layers[k] for k in ("science", "visual", "technical"))
        venue = venue and (figure.get("role", "main") == "panel" or layers["venue"])
        reports.append({"id": fid, "exports": measured["metadata"], "confirmations": layers})
    batches = {}
    for figure in figures:
        if figure.get("type") != "image":
            continue
        meta = figure.get("artifact", {}).get("metadata", {})
        if meta.get("batch_id"):
            batches.setdefault(str(meta["batch_id"]), []).append({"id": figure["id"],
                "crop": meta.get("crop"), "window": meta.get("window"), "policy": meta.get("batch_policy"),
                "calibration": meta.get("calibration")})
    for batch, members in batches.items():
        signatures = {object_hash({k: m[k] for k in ("crop", "window", "policy", "calibration")}) for m in members}
        complete = all(isinstance(m["policy"], dict) and m["crop"] is not None and m["calibration"] for m in members)
        status = "FAIL" if len(signatures) > 1 else "PASS" if complete else "UNVERIFIED"
        checks.append(_check("IMAGE_BATCH_" + batch, status, {"members": members}, "Shared crop/window policy and supplied calibration across all declared comparison images"))
        confirmed = confirmed and status == "PASS"
        technical = technical and status == "PASS"
    claims = p.get("claims", [])
    checks.append(_check("CLAIMS_EVIDENCE", "UNVERIFIED", {"claims": claims, "reason": "Claim text/status alone cannot validate a scientific interpretation"}, "Scientific claims require author review of linked evidence"))
    doc_status, doc_evidence = document_freshness(root, p)
    checks.append(_check("MANUSCRIPT_FRESHNESS", doc_status, doc_evidence, "Current manuscript, figure numbering, captions, sources and export hashes"))
    docs = p.get("documents", {})
    doc_checks = docs.get("artifact", {}).get("checks", [])
    doc_schema = _schema_checks(doc_checks)
    checks.append(_check("MANUSCRIPT_CHECK_SCHEMA", "FAIL" if doc_schema else "PASS", {"invalid": doc_schema}, "Manuscript check contract"))
    # A status field alone cannot replace actual post-render/compile evidence.
    required_doc = {"MANUSCRIPT_MARKERS", "MANUSCRIPT_FIGURE_COVERAGE", "CAPTION_METADATA_CONSISTENCY", "CAPTION_FACTS"}
    doc_exports = docs.get("artifact", {}).get("exports", {})
    manuscript = p.get("manuscript", {})
    manuscript = manuscript if isinstance(manuscript, dict) else {}
    route = str(manuscript.get("delivery_format", manuscript.get("format", "docx"))).lower()
    route = "latex" if route in {"latex", "tex"} else "docx"
    if route == "docx":
        required_doc |= {"DOCX_IMAGES", "DOCX_RENDER"}
    else:
        required_doc.add("LATEX_COMPILE")
    passed = {c.get("code") for c in doc_checks if c.get("status") == "PASS" and "evidence" in c and c["evidence"] is not None}
    figure_side_files = {"captions_json", "captions_md", "alt_text_json", "reference_map", "source_data_index", "evidence_index",
                         "evidence_map_json", "evidence_map_csv", "materials_json", "figure_plan"}
    absent_side_files = sorted(figure_side_files - set(doc_exports))
    figure_map = docs.get("artifact", {}).get("metadata", {}).get("figure_map", {})
    absent_map = sorted(f["id"] for f in figures if f.get("role", "main") != "panel" and f["id"] not in figure_map)
    side_valid = doc_status == "PASS" and not doc_schema and not absent_side_files and not absent_map and "CAPTION_METADATA_CONSISTENCY" in passed
    checks.append(_check("FIGURE_DOCUMENTATION", "PASS" if side_valid else "UNVERIFIED",
        {"missing_files": absent_side_files, "missing_figure_mapping": absent_map, "current_captions": side_valid},
        "Current captions, alternate text, stable references and source/evidence indexes; author interpretation and final embedding remain separate"))
    unverified = sorted(required_doc - passed)
    render_valid, render_evidence = _render_evidence(root, p, route)
    checks.append(_check("MANUSCRIPT_RENDER_EVIDENCE", "PASS" if render_valid else "UNVERIFIED", render_evidence,
        "Selected-route current source, reviewed full PDF, caption/reference coverage, actual embedded geometry/DPI and frozen evidence record"))
    if not render_valid:
        unverified.append("MANUSCRIPT_RENDER_EVIDENCE")
    doc_valid = doc_status == "PASS" and not doc_schema and not unverified and route in doc_exports
    checks.append(_check("MANUSCRIPT_FINAL_VERIFICATION", "PASS" if doc_valid else "UNVERIFIED", {"pending": unverified}, "Actual final document rendering/compilation, captions and insertion checks"))
    profile = p.get("profile", {})
    profile_verified = bool(profile.get("verified")) and bool(profile.get("source") or profile.get("evidence"))
    checks.append(_check("VENUE_REQUIREMENTS", "PASS" if profile_verified else "UNVERIFIED",
        {"profile": profile, "reason": "Requires a source for the verified venue configuration"}, "Configuration source plus measured export checks; no universal journal compliance"))
    completion = {"review": bool(fresh and side_valid), "figures": bool(confirmed and side_valid),
                  "manuscript": bool(confirmed and side_valid and doc_valid),
                  "submission": bool(confirmed and side_valid and doc_valid and technical and venue and profile_verified)}
    return {"kind": "qa", "exports": {}, "metadata": {"project_id": p.get("project_id"), "figures": reports},
            "figures": reports, "checks": checks, "completion": completion, "editable": {}, "inputs": []}

"""Portable captions, evidence indices and explicit manuscript-marker updates."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import re
import shutil
from .io import file_hash, resolve_output, write_json

STABLE_ID = r"[A-Z][A-Z0-9_-]{1,31}"
MARKER = re.compile(r"\[\[(FIG|REF):(" + STABLE_ID + r")\]\]")


def _check(code, status, evidence, scope):
    return {"code": code, "status": status, "evidence": evidence, "scope": scope}


def _input(root, value):
    path = Path(value)
    if not path.is_absolute():
        path = root / path
    path = path.resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"Input is outside project: {value}") from exc
    return path


def _hash(path):
    return file_hash(path)


def _write_json(path, content):
    write_json(path, json.loads(json.dumps(content, ensure_ascii=False, default=str, allow_nan=False)))


def _portable_record(value, root, out_dir):
    if isinstance(value, dict):
        return {k: _portable_record(v, root, out_dir) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_portable_record(v, root, out_dir) for v in value]
    if isinstance(value, (str, Path)):
        raw = str(value)
        if Path(raw).is_absolute():
            for base in (out_dir, root):
                try:
                    return Path(raw).resolve().relative_to(base).as_posix()
                except ValueError:
                    continue
        return raw
    return value


def _value(value):
    if isinstance(value, dict):
        return "; ".join(f"{k}: {_value(v)}" for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return ", ".join(_value(v) for v in value)
    return str(value)


def _escape_tex(value):
    replacements = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#",
                    "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}
    return "".join(replacements.get(c, c) for c in str(value))


def _caption(fig, label):
    meta = fig.get("artifact", {}).get("metadata", {})
    supplied = fig.get("caption", "")
    supplied = {"text": supplied} if isinstance(supplied, str) else dict(supplied or {})
    n = meta.get("n", meta.get("independent_n"))
    units = meta.get("units", fig.get("units"))
    error = meta.get("error", meta.get("error_definition", meta.get("error_type")))
    analysis = meta.get("analysis", meta.get("analysis_description"))
    if error is None and isinstance(analysis, dict):
        error = analysis.get("error") or analysis.get("interval")
    if isinstance(analysis, dict):
        analysis = {k: v for k, v in analysis.items() if v is not None}
    summaries = meta.get("summaries", [])
    summary_values = [{k: s[k] for k in ("group", "series", "x", "n", "estimate", "aggregation", "error_type", "error", "lower", "upper")
                       if k in s and s[k] is not None} for s in summaries]
    effect_values = [{k: s[k] for k in ("label", "n", "estimate", "lower", "upper") if k in s} for s in meta.get("effects", [])]
    values = meta.get("values", meta.get("numerical_values", summary_values or effect_values or None))
    n_by_group = {}
    for summary in summaries:
        group = str(summary.get("series", summary.get("group", "all")))
        if "x" in summary:
            group += " @ " + str(summary["x"])
        if summary.get("n") is not None:
            n_by_group[group] = summary["n"]
    fields = {"n": n, "units": units, "error": error, "analysis": analysis, "values": values}
    base = str(supplied.get("text") or fig.get("title") or fig.get("purpose") or "")
    if supplied.get("template"):
        class KeepMissing(dict):
            def __missing__(self, key):
                return "{" + key + "}"
        base = str(supplied["template"]).format_map(KeepMissing({k: _value(v) for k, v in fields.items() if v is not None}))
    conflicts = []
    if isinstance(n, (int, float)):
        declared_n = re.findall(r"\bn\s*=\s*(\d+(?:\.\d+)?)", base, flags=re.I)
        if any(float(v) != float(n) for v in declared_n):
            conflicts.append({"field": "n", "supplied": declared_n, "metadata": n})
    facts = []
    for key, value in fields.items():
        if value is not None and value != "" and value != {} and value != []:
            facts.append(("n=" if key == "n" else {"units": "Units: ", "error": "Error: ", "analysis": "Analysis: ", "values": "Values: "}[key]) + _value(value))
    facts.extend(group + ": n=" + str(value) for group, value in n_by_group.items())
    if meta.get("plot_type") == "paired" and n is not None:
        facts.append("Complete paired units: " + str(n))
    if meta.get("excluded"):
        facts.append("Excluded rows under recorded missing policy: " + str(len(meta["excluded"])))
    if meta.get("excluded_units"):
        facts.append("Unmatched paired units excluded: " + str(len(meta["excluded_units"])))
    text = " ".join([base.strip()] + [item + "." for item in facts if item not in base])
    return {"id": fig["id"], "label": label, "text": text, "metadata_facts": deepcopy(fields),
            "provided_text": str(supplied.get("text", "")), "missing_fields": [k for k, v in fields.items() if v is None],
            "n_by_group": n_by_group, "n_scope": meta.get("independent_n_definition", "saved metadata; not inferred from row count"),
            "conflicts": conflicts,
            "alt_text": str(fig.get("alt_text") or supplied.get("alt_text") or base or label)}


def _figure_graph(project):
    """Validate stable links before producing any manuscript-side files."""
    figures = {}
    for figure in project.get("figures", []):
        fid = str(figure.get("id", ""))
        if not re.fullmatch(STABLE_ID, fid) or fid in figures:
            raise ValueError("Invalid or duplicate stable figure ID: " + fid)
        figures[fid] = figure
    visiting, visited = set(), set()
    def visit(fid):
        if fid in visiting:
            raise ValueError("Composition/dependency cycle in manuscript evidence: " + fid)
        if fid in visited:
            return
        if fid not in figures:
            raise ValueError("Unknown panel/dependency figure ID: " + fid)
        visiting.add(fid)
        panels = figures[fid].get("panels", [])
        if not isinstance(panels, list):
            raise ValueError("Figure panels must be an ordered list")
        panel_ids = set()
        for panel in panels:
            if not isinstance(panel, dict) or not str(panel.get("id", "")).strip() or panel["id"] in panel_ids:
                raise ValueError("Panels require unique stable IDs within their figure")
            panel_ids.add(panel["id"])
            if panel.get("figure_id"):
                visit(panel["figure_id"])
        for dependency in figures[fid].get("depends_on", []):
            visit(dependency)
        visiting.remove(fid)
        visited.add(fid)
    for fid in figures:
        visit(fid)
    return figures


def _figure_sources(root, figure, materials):
    """Keep declarations and renderer-discovered inputs as separate evidence."""
    from .contracts import input_paths
    declared = list(input_paths(figure))
    unresolved = []
    for value in figure.get("inputs", []):
        if isinstance(value, dict):
            value = value.get("path") or value.get("material_id")
        if not value:
            continue
        if value in materials:
            declared.append(materials[value]["path"])
        elif isinstance(value, str):
            declared.append(value)
        else:
            unresolved.append(value)
    def relative(value):
        return _input(root, value).relative_to(root).as_posix()
    declared = sorted({relative(value) for value in declared})
    actual = []
    for item in figure.get("artifact", {}).get("inputs", []):
        if not isinstance(item, dict) or not item.get("path"):
            continue
        record = deepcopy(item)
        record["path"] = relative(record["path"])
        expected = record.get("sha256", record.get("hash"))
        source = root / record["path"]
        observed = _hash(source) if source.is_file() else None
        record.update(recorded_sha256=expected, current_sha256=observed,
                      freshness="FAIL" if observed is None or expected and expected != observed else "PASS" if expected else "UNVERIFIED")
        actual.append(record)
    combined = {item["path"]: deepcopy(item) for item in actual}
    for value in declared:
        if value not in combined:
            source = root / value
            combined[value] = {"path": value, "current_sha256": _hash(source) if source.is_file() else None,
                               "freshness": "UNVERIFIED", "origin": "declared input; no renderer hash supplied"}
    return {"declared_inputs": declared, "actual_inputs": actual,
            "inputs": [combined[key] for key in sorted(combined)], "unresolved_declarations": unresolved}


def _linked_ids(fid, figures):
    result = []
    def visit(current):
        if current in result:
            return
        result.append(current)
        for panel in figures[current].get("panels", []):
            if panel.get("figure_id"):
                visit(panel["figure_id"])
        for dependency in figures[current].get("depends_on", []):
            visit(dependency)
    visit(fid)
    return result


def _panel_records(figure, figures, sources, ancestors=()):
    """Traverse ordered panel links, retaining each stable ID and display path."""
    records = []
    for index, panel in enumerate(figure.get("panels", [])):
        fid = panel.get("figure_id")
        path = [*ancestors, {"panel_id": panel["id"], "label": str(panel.get("label", chr(65 + index))), "figure_id": fid}]
        child = figures.get(fid) if fid else None
        info = deepcopy(sources[fid]) if child else {"declared_inputs": [panel["input"]] if panel.get("input") else [], "actual_inputs": [], "inputs": []}
        record = {"panel_id": panel["id"], "label": ".".join(p["label"] for p in path), "figure_id": fid,
                  "panel_path": path, "input": panel.get("input"), **info,
                  "metadata": deepcopy(child.get("artifact", {}).get("metadata", {})) if child else {},
                  "checks": deepcopy(child.get("artifact", {}).get("checks", [])) if child else [],
                  "has_panels": bool(child and child.get("panels")), "provided_caption": deepcopy(panel.get("caption"))}
        records.append(record)
        if child:
            records.extend(_panel_records(child, figures, sources, path))
    return records


def _caption_with_panels(figure, label, figures, sources):
    caption = _caption(figure, label)
    caption["panel_facts"] = []
    for panel in _panel_records(figure, figures, sources):
        if panel["has_panels"]:
            continue  # No sum or pooled n is invented for an intermediate composition.
        child = deepcopy(figures[panel["figure_id"]]) if panel["figure_id"] else {"id": panel["panel_id"]}
        if panel["provided_caption"] is not None:
            child["caption"] = panel["provided_caption"]
        child_caption = _caption(child, panel["label"])
        fact = {key: deepcopy(panel[key]) for key in ("panel_id", "label", "figure_id", "panel_path", "input")}
        fact.update({key: deepcopy(child_caption[key]) for key in ("metadata_facts", "n_by_group", "n_scope", "missing_fields", "conflicts")})
        fact["scientific_status"] = "UNVERIFIED"
        caption["panel_facts"].append(fact)
        identity = " (" + panel["figure_id"] + ")" if panel["figure_id"] else ""
        caption["text"] += " Panel " + panel["label"] + identity + ": " + (child_caption["text"] or "Source facts require author review.")
        caption["conflicts"].extend(dict(conflict, panel_id=panel["panel_id"], figure_id=panel["figure_id"], panel_label=panel["label"]) for conflict in child_caption["conflicts"])
    return caption


def _paragraphs(container):
    seen = set()
    for p in container.paragraphs:
        yield p
    for table in container.tables:
        for row in table.rows:
            for cell in row.cells:
                if id(cell._tc) not in seen:
                    seen.add(id(cell._tc))
                    yield from _paragraphs(cell)


def _all_paragraphs(doc):
    yield from _paragraphs(doc)
    seen = set()
    for section in doc.sections:
        for part in (section.header, section.footer, section.first_page_header, section.first_page_footer, section.even_page_header, section.even_page_footer):
            if part.part.partname not in seen:
                seen.add(part.part.partname)
                yield from _paragraphs(part)


def _paragraph_text(p):
    return "".join(node.text or "" for node in p._p.xpath(".//w:t"))


def _replace_range(p, start, end, replacement):
    """Change text nodes only so surrounding styles, pictures and fields survive."""
    offset = 0
    first = True
    for node in p._p.xpath(".//w:t"):
        text = node.text or ""
        stop = offset + len(text)
        if offset < end and stop > start:
            left = max(0, start - offset)
            right = min(len(text), end - offset)
            node.text = text[:left] + (replacement if first else "") + text[right:]
            node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            first = False
        offset = stop


def _after(p, text="", style=None):
    from docx.oxml import OxmlElement
    from docx.text.paragraph import Paragraph
    new = OxmlElement("w:p")
    p._p.addnext(new)
    paragraph = Paragraph(new, p._parent)
    if style:
        paragraph.style = style
    if text:
        paragraph.add_run(text)
    return paragraph


def _insert_figure(doc, p, fig, caption, resources, out_dir, width_mm, missing_images):
    from docx.shared import Mm
    image = next((r for r in resources if r.get("figure_id") == fig["id"] and r.get("format") in {"png", "jpg", "jpeg"}), None)
    if image:
        try:
            physical_width = fig.get('width_mm') or fig.get('artifact', {}).get('metadata', {}).get('render', {}).get('width_mm') or width_mm
            p.add_run().add_picture(str(out_dir / image["path"]), width=Mm(min(width_mm, float(physical_width))))
            # Keep the image with the start of its caption when Word paginates.
            p.paragraph_format.keep_with_next = True
            props = p._p.xpath(".//wp:docPr")
            if props:
                props[-1].set("descr", caption["alt_text"])
        except (ValueError, OSError) as exc:
            missing_images.append({"id": fig["id"], "reason": str(exc)})
            p.add_run(f"[{caption['label']}: image insertion failed]")
    else:
        missing_images.append({"id": fig["id"], "reason": "No supported PNG/JPEG preview export"})
        p.add_run(f"[{caption['label']}: preview unavailable]")
    return _after(p, caption["label"] + ". " + caption["text"], "Caption")


def _make_docx(manuscript, figures, captions, resources, out_dir, title, width_mm):
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    missing_images, unresolved, positions = [], [], []
    lookup = {f["id"]: f for f in figures}
    capmap = {c["id"]: c for c in captions}
    doc = Document(manuscript) if manuscript else Document()
    # Preserve source pixels when saving DOCX, including author templates that
    # enabled compression. PDF export quality must still be measured separately.
    for name, value in (("w:doNotAutoCompressPictures", "true"), ("w14:defaultImageDpi", "330")):
        nodes = doc.settings.element.findall(qn(name))
        if nodes:
            node = nodes[0]
            for duplicate in nodes[1:]:
                doc.settings.element.remove(duplicate)
        else:
            node = OxmlElement(name)
            doc.settings.element.append(node)
        node.set(qn(name.split(":", 1)[0] + ":val"), value)
    if not manuscript:
        doc.add_heading(title + " Figure Collection", level=0)
        doc.add_paragraph("Main and supplementary figures with captions and source records.")
        for fig in figures:
            p = doc.add_paragraph()
            _insert_figure(doc, p, fig, capmap[fig["id"]], resources, out_dir, width_mm, missing_images)
    else:
        for index, p in enumerate(list(_all_paragraphs(doc)), 1):
            raw = _paragraph_text(p)
            matches = list(MARKER.finditer(raw))
            for match in reversed(matches):
                kind, fid = match.groups()
                if fid not in lookup:
                    unresolved.append(fid)
                    continue
                label = capmap[fid]["label"]
                _replace_range(p, match.start(), match.end(), "" if kind == "FIG" and raw.strip() == match[0] else label)
                positions.append({"id": fid, "kind": kind, "paragraph": index})
            anchor = p
            for match in matches:
                kind, fid = match.groups()
                if kind == "FIG" and fid in lookup:
                    image_p = p if len(matches) == 1 and raw.strip() == match[0] else _after(anchor)
                    anchor = _insert_figure(doc, image_p, lookup[fid], capmap[fid], resources, out_dir, width_mm, missing_images)
    target = out_dir / ("manuscript.docx" if manuscript else "figure-booklet.docx")
    doc.save(target)
    return target, missing_images, sorted(set(unresolved)), positions


def build_manuscript(project_dir: Path, project: dict, out_dir: Path) -> dict:
    """Build portable manuscript-side deliverables without editing original inputs.

    Export paths are absolute for the project controller; resource and reference
    paths inside generated files are relative to the delivery directory.
    No PDF rendering or TeX compilation is claimed by this generator.
    """
    root = Path(project_dir).resolve()
    out_dir = Path(out_dir).resolve()
    graph = _figure_graph(project)
    materials = {str(m.get("id")): m for m in project.get("materials", []) if m.get("path")}
    sources = {fid: _figure_sources(root, fig, materials) for fid, fig in graph.items()}
    manuscript_spec = project.get("manuscript") or {}
    if isinstance(manuscript_spec, str):
        manuscript_spec = {"path": manuscript_spec}
    manuscript_path = _input(root, manuscript_spec["path"]) if manuscript_spec.get("path") else None
    input_paths = [manuscript_path] if manuscript_path else []
    input_paths += [_input(root, m["path"]) for m in project.get("materials", []) if m.get("path")]
    for fig in project.get("figures", []):
        input_paths.extend(_input(root, p) for p in fig.get("artifact", {}).get("exports", {}).values() if p)
        input_paths.extend(_input(root, p["path"]) for p in sources[fig["id"]]["inputs"])
    for source in input_paths:
        try:
            source.relative_to(out_dir)
        except ValueError:
            continue
        raise ValueError("Manuscript output must not contain or overwrite its own inputs")
    if manuscript_path and not manuscript_path.is_file():
        raise FileNotFoundError(manuscript_path)
    out_dir.mkdir(parents=True, exist_ok=True)
    figures = [f for f in project.get("figures", []) if f.get("role", "main") != "panel"]
    mapping, captions, resources, source_index, evidence_index, checks = {}, [], [], [], [], []
    counts = {"main": 0, "supplement": 0}
    for fig in figures:
        fid = str(fig["id"])
        if not re.fullmatch(STABLE_ID, fid) or fid in mapping:
            raise ValueError(f"Invalid or duplicate stable figure ID: {fid}")
        role = "supplement" if fig.get("role") in {"supplement", "supplementary"} else "main"
        counts[role] += 1
        display = fig.get("display_number", counts[role])
        number_match = re.search(r"(\d+)$", str(display))
        if not number_match or int(number_match[1]) < 1:
            raise ValueError(f"Invalid figure display number: {display}")
        numeric_display = int(number_match[1])
        if isinstance(display, str) and display.startswith(("Figure", "Supplementary")):
            label = display
        else:
            number = str(display)
            label = "Supplementary Figure " + (number if number.startswith("S") else "S" + number) if role == "supplement" else "Figure " + number
        mapping[fid] = {"id": fid, "role": role, "display_number": display, "number": numeric_display, "label": label, "latex_label": "fig:" + fid}
        captions.append(_caption_with_panels(fig, label, graph, sources))
        for fmt, raw in fig.get("artifact", {}).get("exports", {}).items():
            source = _input(root, raw)
            if not source.is_file():
                checks.append(_check("FIGURE_RESOURCE", "FAIL", {"id": fid, "format": fmt, "reason": "Missing export"}, "resource availability"))
                continue
            if not re.fullmatch(r'[a-z][a-z0-9_]{0,40}', fmt):
                raise ValueError('Invalid artifact format name')
            stem = 'figure' if fmt in {'svg', 'pdf', 'png', 'jpg', 'jpeg', 'tiff'} else fmt
            relative = Path("resources") / fid / (stem + source.suffix.lower())
            target = resolve_output(out_dir, relative.as_posix())
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            resources.append({"figure_id": fid, "format": fmt, "path": relative.as_posix(), "sha256": _hash(target)})
        linked = _linked_ids(fid, graph)
        combined = {entry["path"]: deepcopy(entry) for child in linked for entry in sources[child]["inputs"]}
        evidence_index.append({"figure_id": fid, "label": label, "inputs": [combined[key] for key in sorted(combined)],
                               "declared_inputs": deepcopy(sources[fid]["declared_inputs"]),
                               "actual_inputs": deepcopy(sources[fid]["actual_inputs"]),
                               "source_declarations": deepcopy(fig.get("inputs", [])),
                               "panel_evidence": _panel_records(fig, graph, sources),
                               "checks": deepcopy(fig.get("artifact", {}).get("checks", [])),
                               "metadata": deepcopy(fig.get("artifact", {}).get("metadata", {}))})
    export_paths = {_input(root, value).relative_to(root).as_posix() for fig in graph.values()
                    for value in fig.get("artifact", {}).get("exports", {}).values()}
    indexed_materials = deepcopy(project.get("materials", []))
    registered = {_input(root, m["path"]).relative_to(root).as_posix() for m in indexed_materials if m.get("path")}
    used_inputs = {entry["path"] for info in sources.values() for entry in info["inputs"]}
    for relative in sorted(used_inputs - registered - export_paths):
        if relative.startswith("build/"):
            continue
        # Record inputs even when the author has not yet registered a material ID.
        # This identifies file usage; it never asserts scientific source validity.
        from .io import object_hash
        mid = "INPUT_" + object_hash({"path": relative})[:16]
        suffix = Path(relative).suffix.lower()
        kind = "data" if suffix in {".csv", ".tsv", ".xlsx"} else "image" if suffix in {".png", ".jpg", ".jpeg", ".tif", ".tiff"} else "asset"
        indexed_materials.append({"id": mid, "path": relative, "kind": kind, "registration": "discovered figure input"})
    for material in indexed_materials:
        if not material.get("path"):
            continue
        source = _input(root, material["path"])
        mid = str(material.get("id", "material"))
        if not re.fullmatch(r"[\w.-]+", mid) or mid in {".", ".."}:
            raise ValueError(f"Invalid material ID: {mid}")
        if not source.is_file():
            checks.append(_check("SOURCE_DATA", "FAIL", {"material_id": mid, "reason": "Missing material"}, "source availability"))
            continue
        relative = Path("source-data") / mid / source.name
        target = resolve_output(out_dir, relative.as_posix())
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        source_relative = source.relative_to(root).as_posix()
        direct = {fid for fid, info in sources.items() if source_relative in {item["path"] for item in info["inputs"]}}
        ids = [f["id"] for f in figures if set(_linked_ids(f["id"], graph)) & direct]
        panels = [fid for fid in graph if graph[fid].get("role") == "panel" and fid in direct]
        source_index.append({"material_id": mid, "kind": material.get("kind"), "path": relative.as_posix(),
                             "source_project_path": source_relative, "sha256": _hash(target), "figure_ids": ids,
                             "panel_ids": panels, "registration": material.get("registration", "registered material")})
    source_mismatches = [dict(item, figure_id=fid) for fid, info in sources.items() for item in info["actual_inputs"] if item["freshness"] == "FAIL"]
    unresolved_declarations = {fid: info["unresolved_declarations"] for fid, info in sources.items() if info["unresolved_declarations"]}
    checks.append(_check("SOURCE_PROVENANCE", "FAIL" if source_mismatches else "UNVERIFIED",
                         {"mismatches": source_mismatches, "unresolved_declarations": unresolved_declarations},
                         "Declared and renderer-discovered inputs traced through stable figure/panel IDs; source correctness requires author review"))
    exports = {}
    files = {"captions_json": ("captions.json", captions), "alt_text_json": ("alt-text.json", [{"id": c["id"], "label": c["label"], "text": c["alt_text"]} for c in captions]),
             "reference_map": ("reference-map.json", mapping), "source_data_index": ("source-data-index.json", source_index),
             "evidence_index": ("evidence-index.json", evidence_index), "resources_json": ("resources.json", resources)}
    for key, (name, payload) in files.items():
        _write_json(out_dir / name, payload)
        exports[key] = str(out_dir / name)
    markdown = "\n\n".join("## " + c["label"] + " (" + c["id"] + ")\n\n" + c["text"] for c in captions) + "\n"
    (out_dir / "captions.md").write_text(markdown, encoding="utf-8")
    exports["captions_md"] = str(out_dir / "captions.md")
    tex, refs = ["% Requires graphicx. UTF-8 captions may require XeLaTeX/LuaLaTeX and suitable fonts."], []
    figure_tex, latex_resources = {}, set()
    for c in captions:
        start = len(tex)
        selected = next((r for fmt in ("pdf", "png", "jpg", "jpeg") for r in resources if r["figure_id"] == c["id"] and r["format"] == fmt), None)
        tex.append(r"\begingroup" + "\n" + r"\begin{figure}[htbp]" + "\n" + r"\centering")
        if selected:
            resource = r"\detokenize{" + selected["path"] + "}"
            # Let graphicx measure the actual PDF/raster natural size; stale
            # declarations cannot enlarge a figure. Shrink only if necessary.
            tex.append(r"\setbox0=\hbox{\includegraphics{" + resource + "}}\n"
                + r"\ifdim\wd0>\linewidth" + "\n"
                + r"\includegraphics[width=\linewidth]{" + resource + "}\n"
                + r"\else\leavevmode\box0\fi")
            latex_resources.add(c["id"])
        else:
            tex.append("% No TeX-compatible PDF/PNG/JPEG export for " + c["id"])
        counter_format = r"S\arabic{figure}" if mapping[c["id"]]["role"] == "supplement" else r"\arabic{figure}"
        tex.append(r"\renewcommand{\thefigure}{" + counter_format + "}\n" + r"\setcounter{figure}{" + str(mapping[c["id"]]["number"] - 1) + "}")
        tex.extend([r"\caption{" + _escape_tex(c["text"]) + "}", r"\label{fig:" + c["id"] + "}", r"\end{figure}", r"\endgroup"])
        figure_tex[c["id"]] = "\n\n".join(tex[start:])
        refs.append("% [[REF:" + c["id"] + "]] = " + c["label"] + "\n" + (r"Supplementary Figure~\ref{fig:" if mapping[c["id"]]["role"] == "supplement" else r"Figure~\ref{fig:") + c["id"] + "}")
    (out_dir / "figures.tex").write_text("\n\n".join(tex) + "\n", encoding="utf-8")
    (out_dir / "references.tex").write_text("\n".join(refs) + "\n", encoding="utf-8")
    exports.update(latex=str(out_dir / "figures.tex"), latex_refs=str(out_dir / "references.tex"))
    mode = "figure_booklet"
    unresolved, positions, missing_images = [], [], []
    try:
        if manuscript_path and manuscript_path.suffix.lower() != ".docx":
            text = manuscript_path.read_text(encoding="utf-8-sig") if manuscript_path.suffix.lower() in {".md", ".txt", ".tex"} else ""
            is_tex = manuscript_path.suffix.lower() == ".tex"
            unresolved = sorted({m[2] for m in MARKER.finditer(text) if m[2] not in mapping})
            positions = [{"id": m[2], "kind": m[1], "character": m.start(),
                          "placement_status": "inserted" if is_tex and m[1] == "FIG" and m[2] in latex_resources else "planned"}
                         for m in MARKER.finditer(text) if m[2] in mapping]
            def replacement(match):
                kind, fid = match.groups()
                if fid not in mapping:
                    return match[0]
                if not is_tex:
                    return mapping[fid]["label"]
                if kind == "FIG":
                    return figure_tex[fid] if fid in latex_resources else "% No TeX-compatible resource for " + fid + "\n"
                prefix = "Supplementary Figure" if mapping[fid]["role"] == "supplement" else "Figure"
                return prefix + r"~\ref{fig:" + fid + "}"
            replaced = MARKER.sub(replacement, text)
            if text:
                if is_tex:
                    if latex_resources and not re.search(r"\\usepackage(?:\[[^\]]*\])?\{[^}]*\bgraphicx\b", replaced):
                        replaced = replaced.replace(r"\begin{document}", r"\usepackage{graphicx}" + "\n" + r"\begin{document}", 1)
                    copied_tex = out_dir / "manuscript.tex"
                    copied_tex.write_text(replaced, encoding="utf-8")
                    exports.update(latex_manuscript=str(copied_tex), latex_figures=exports["latex"], latex=str(copied_tex))
                    mode = "explicit_latex_markers"
                else:
                    (out_dir / "manuscript-markers.md").write_text(replaced, encoding="utf-8")
                    exports["manuscript_text"] = str(out_dir / "manuscript-markers.md")
            if not is_tex:
                checks.append(_check("MANUSCRIPT_FORMAT", "UNVERIFIED", "Original is not an editable DOCX or TeX; figure booklet and reference map generated", "manuscript embedding"))
        editable = manuscript_path if manuscript_path and manuscript_path.suffix.lower() == ".docx" else None
        docx, missing_images, docx_unresolved, docx_positions = _make_docx(editable, figures, captions, resources, out_dir,
            str(project.get("title") or "Research"), min(float(project.get("theme", {}).get("width_mm", 170)), 170))
        positions.extend(docx_positions)
        unresolved = sorted(set(unresolved + docx_unresolved))
        exports["docx"] = str(docx)
        if editable:
            mode = "explicit_docx_markers"
            docx_placed = {p["id"] for p in docx_positions if p["kind"] == "FIG"}
            if set(mapping) - docx_placed:
                booklet, booklet_missing, _, _ = _make_docx(None, figures, captions, resources, out_dir,
                    str(project.get("title") or "Research"), min(float(project.get("theme", {}).get("width_mm", 170)), 170))
                exports["docx_booklet"] = str(booklet)
                missing_images.extend(dict(item, output="figure_booklet") for item in booklet_missing)
                mode = "explicit_docx_markers_with_booklet"
    except ImportError:
        checks.append(_check("DOCX_GENERATION", "UNVERIFIED", "python-docx is unavailable", "DOCX output"))
    caption_conflicts = {c["id"]: c["conflicts"] for c in captions if c["conflicts"]}
    placed_figures = {p["id"] for p in positions if p["kind"] == "FIG" and p.get("placement_status") != "planned"}
    unplaced_figures = sorted(set(mapping) - placed_figures) if manuscript_path else []
    placement_plan = {"source_manuscript": manuscript_path.relative_to(root).as_posix() if manuscript_path else None,
                      "mode": mode, "positions": positions, "unresolved_markers": unresolved,
                      "unplaced_figures": [{"id": fid, "label": mapping[fid]["label"],
                                             "reason": "No explicit FIG marker; author must choose the manuscript position"}
                                            for fid in unplaced_figures],
                      "status": "UNVERIFIED" if unplaced_figures else "PASS",
                      "scope": "Explicit figure placement only; a complete booklet does not establish manuscript integration"}
    _write_json(out_dir / "placement-plan.json", placement_plan)
    exports["placement_plan"] = str(out_dir / "placement-plan.json")
    checks.extend([
        _check("MANUSCRIPT_MARKERS", "FAIL" if unresolved else "PASS", {"unresolved": unresolved, "positions": positions}, "explicit FIG/REF markers only"),
        _check("DOCX_IMAGES", "UNVERIFIED" if missing_images or not exports.get("docx") or unplaced_figures else "PASS", {"missing_images": missing_images, "unplaced_figures": unplaced_figures}, "supported raster previews inserted at explicit positions; fallback booklet is separate"),
        _check("MANUSCRIPT_FIGURE_COVERAGE", "UNVERIFIED" if unplaced_figures else "PASS", {"unplaced_figures": unplaced_figures}, "explicit figure placement, not all prose references"),
        _check("LATEX_COMPILE", "UNVERIFIED", "Snippets generated; no TeX compilation performed", "final LaTeX rendering"),
        _check("DOCX_RENDER", "UNVERIFIED", "DOCX generated; no final PDF/page render performed", "final layout, fonts and clipping"),
        _check("CAPTION_FACTS", "UNVERIFIED", {c["id"]: {"figure": c["missing_fields"], "panels": c["panel_facts"]} for c in captions}, "Per-figure and per-panel metadata copied without pooling n; not independently scientifically verified"),
        _check("CAPTION_METADATA_CONSISTENCY", "FAIL" if caption_conflicts else "PASS", caption_conflicts, "Explicit n declarations compared with saved numerical metadata; not a full prose audit"),
    ])
    metadata = {"mode": mode, "figure_map": mapping, "captions": captions, "resources": resources,
                "source_data_index": source_index, "evidence_index": evidence_index,
                "unresolved_markers": unresolved, "marker_positions": positions,
                "unplaced_figures": unplaced_figures,
                "caption_conflicts": caption_conflicts,
                "source_manuscript_hash": _hash(manuscript_path) if manuscript_path else None}
    result = {"kind": "manuscript", "exports": exports, "metadata": metadata, "checks": checks,
              "editable": {"docx": bool(exports.get("docx")), "latex": True},
              "inputs": [{"path": str(p), "sha256": _hash(p)} for p in input_paths if p.is_file()]}
    saved = _portable_record(result, root, out_dir)
    copied_by_hash = {entry["sha256"]: entry["path"] for entry in resources + source_index}
    saved["inputs"] = [{"source_project_path": p.relative_to(root).as_posix(), "sha256": _hash(p),
                        "copied_path": copied_by_hash.get(_hash(p))} for p in input_paths if p.is_file()]
    _write_json(out_dir / "manuscript-manifest.json", saved)
    return result

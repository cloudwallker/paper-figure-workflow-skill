"""Explicit claim/material/figure links; structural checks never infer science."""
from __future__ import annotations

from copy import deepcopy
import csv
from pathlib import Path
import re

from .contracts import dependencies, input_paths, topological_order
from .io import file_hash, object_hash, resolve_input, write_json


def _check(code, status, evidence, scope):
    return {"code": code, "status": status, "evidence": evidence, "scope": scope}


def audit_provenance(root: Path, project: dict) -> dict:
    """Inspect explicit bindings and actual files without mutating project state.

    Callers must refresh the project first when assessing complete production.
    AUTHOR_CONFIRMED is a supplied, evidence-bound author record, never an
    automatic scientific PASS. Claim prose/status cannot create confirmation.
    """
    root = Path(root).resolve()
    errors, source_errors, material_records = [], [], []
    def indexed(items, kind):
        result = {}
        for item in items:
            ident = str(item.get("id", "")) if isinstance(item, dict) else ""
            if not re.fullmatch(r"[A-Z][A-Z0-9_-]{1,63}", ident) or ident in result:
                errors.append({"kind": kind, "id": ident, "reason": "Invalid or duplicate stable ID"})
            else:
                result[ident] = item
        return result
    materials = indexed(project.get("materials", []), "material")
    claims = indexed(project.get("claims", []), "claim")
    figures = indexed(project.get("figures", []), "figure")
    def source(value, expected=None, owner=None):
        record = {"path": str(value).replace("\\", "/"), "recorded_sha256": expected, "sha256": None, "status": "FAIL", "owner": owner}
        try:
            path = resolve_input(root, str(value))
            record["path"] = path.relative_to(root).as_posix()
            record["sha256"] = file_hash(path)
            record["status"] = "FAIL" if expected and expected != record["sha256"] else "PASS" if expected else "UNVERIFIED"
            if record["status"] == "FAIL":
                source_errors.append(dict(record, reason="Source hash differs from recorded version"))
        except (ValueError, OSError) as exc:
            errors.append({"owner": owner, "path": record["path"], "reason": str(exc)})
            source_errors.append(dict(record, reason="Missing or unsafe source"))
        return record
    material_sources = {}
    for mid, material in materials.items():
        info = source(material.get("path", ""), material.get("sha256", material.get("hash")), mid)
        material_sources[mid] = info
        material_records.append(dict(deepcopy(material), current_source=info))
    try:
        topological_order(list(figures.values()))
        graph_valid = True
    except ValueError as exc:
        errors.append({"kind": "dependency", "reason": str(exc)})
        graph_valid = False
    direct_sources, direct_claims = {}, {}
    for fid, figure in figures.items():
        supplied = {}
        for item in figure.get("artifact", {}).get("inputs", []):
            if isinstance(item, dict) and item.get("path"):
                info = source(item["path"], item.get("sha256", item.get("hash")), fid)
                supplied[info["path"]] = info
        try:
            declared = input_paths(figure)
        except (TypeError, KeyError) as exc:
            errors.append({"figure_id": fid, "reason": "Malformed input declaration: " + str(exc)})
            declared = []
        for value in figure.get("inputs", []):
            if isinstance(value, dict):
                value = value.get("path") or value.get("material_id")
            if value in materials:
                declared.append(materials[value]["path"])
            elif isinstance(value, str):
                declared.append(value)
        for value in declared:
            info = source(value, owner=fid)
            supplied.setdefault(info["path"], info)
        direct_sources[fid] = supplied
        direct_claims[fid] = set(figure.get("claim_ids", []))
        for cid in direct_claims[fid] - set(claims):
            errors.append({"figure_id": fid, "claim_id": cid, "reason": "Unknown claim ID"})
    for cid, claim in claims.items():
        for mid in claim.get("material_ids", []):
            if mid not in materials:
                errors.append({"claim_id": cid, "material_id": mid, "reason": "Unknown evidence material ID"})
        for fid in claim.get("figure_ids", []):
            if fid not in figures:
                errors.append({"claim_id": cid, "figure_id": fid, "reason": "Unknown evidence figure ID"})
            else:
                direct_claims[fid].add(cid)
    def closure(fid):
        result, pending = [], [fid]
        while pending:
            current = pending.pop(0)
            if current in result or current not in figures:
                continue
            result.append(current)
            if graph_valid:
                pending.extend(dependencies(figures[current]))
        return result
    links, plan, unlinked = [], [], []
    for fid, figure in figures.items():
        children = closure(fid)
        linked_claims = sorted(set().union(*(direct_claims[x] for x in children)))
        observed = {path: record for child in children for path, record in direct_sources[child].items()}
        plan.append({"id": fid, "role": figure.get("role", "main"), "display_number": figure.get("display_number"),
                     "purpose": figure.get("purpose", figure.get("title", "")), "panels": deepcopy(figure.get("panels", [])),
                     "claim_ids": linked_claims, "source_inputs": list(observed.values())})
        author = figure.get("confirmations", {}).get("science", {})
        meaningful = str(author.get("evidence", "")).strip()
        meaningful = bool(meaningful) and not re.fullmatch(r"(NA|N/A|none|pass|通过|不适用)", meaningful, re.I)
        author_current = figure.get("status") == "BUILT" and bool(figure.get("fingerprint")) and bool(figure.get("artifact", {}).get("hashes")) and author.get("status") == "PASS" and author.get("actor") == "author" and meaningful and bool(author.get("at")) and author.get("fingerprint") == figure.get("fingerprint") and author.get("artifact_hash") == object_hash(figure.get("artifact", {}).get("hashes", {}))
        for cid in linked_claims:
            if cid not in claims:
                continue
            mids = claims[cid].get("material_ids", [])
            if not mids:
                unlinked.append({"claim_id": cid, "figure_id": fid, "reason": "No evidence material IDs supplied"})
            for mid in mids:
                if mid not in material_sources:
                    continue
                info = material_sources[mid]
                actual = observed.get(info["path"])
                status = "FAIL" if info["status"] == "FAIL" or actual and actual["status"] == "FAIL" else info["status"]
                links.append({"claim_id": cid, "claim_text": claims[cid].get("text", ""), "figure_id": fid,
                    "figure_number": figure.get("display_number"), "role": figure.get("role", "main"),
                    "panel_figure_ids": [x for x in children if x != fid and figures[x].get("role") == "panel"],
                    "material_id": mid, "source_path": info["path"], "source_sha256": info["sha256"],
                    "recorded_sha256": info["recorded_sha256"], "source_status": status,
                    "usage": "figure/renderer input" if actual else "explicit claim evidence; not a renderer input",
                    "scientific_status": "AUTHOR_CONFIRMED" if author_current and status == "PASS" and all(x["status"] != "FAIL" for x in observed.values()) else "UNVERIFIED",
                    "author_confirmation": deepcopy(author) if author_current else None})
    for cid in claims:
        if not any(row["claim_id"] == cid for row in links):
            unlinked.append({"claim_id": cid, "reason": "No linked figure/material evidence"})
    checks = [
        _check("PROVENANCE_STRUCTURE", "FAIL" if errors else "UNVERIFIED" if unlinked or not claims else "PASS", {"errors": errors, "unlinked": unlinked}, "Explicit stable claim/material/figure IDs and dependency links; no semantic inference"),
        _check("PROVENANCE_SOURCES", "FAIL" if source_errors else "PASS" if material_sources and all(x["status"] == "PASS" for x in material_sources.values()) else "UNVERIFIED", {"errors": source_errors, "materials": material_records}, "Actual local input files and supplied recorded SHA values"),
        _check("PROVENANCE_SCIENCE", "UNVERIFIED", {"author_records": [row for row in links if row["scientific_status"] == "AUTHOR_CONFIRMED"], "unconfirmed": [row for row in links if row["scientific_status"] != "AUTHOR_CONFIRMED"]}, "Scientific claim interpretation is not performed by this structural auditor; supplied author records are reported separately")]
    return {"kind": "provenance", "exports": {}, "metadata": {"materials": material_records, "claims": deepcopy(list(claims.values())), "links": links, "figure_plan": plan}, "checks": checks, "editable": {}, "inputs": []}


def export_provenance(root: Path, project: dict, out_dir: Path) -> dict:
    """Export a portable evidence map and planning inventory, preserving failures."""
    result = audit_provenance(root, project)
    out_dir = Path(out_dir).resolve()
    for path in [m.get("path") for m in project.get("materials", []) if m.get("path")]:
        source = resolve_input(Path(root), path)
        if source.is_relative_to(out_dir):
            raise ValueError("Provenance output must not contain or overwrite source materials")
    out_dir.mkdir(parents=True, exist_ok=True)
    write_json(out_dir / "evidence-map.json", result["metadata"])
    write_json(out_dir / "materials.json", result["metadata"]["materials"])
    columns = ["claim_id", "figure_id", "figure_number", "role", "panel_figure_ids", "material_id", "source_path", "source_sha256", "recorded_sha256", "source_status", "scientific_status", "usage"]
    with (out_dir / "evidence-map.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for link in result["metadata"]["links"]:
            row = dict(link, panel_figure_ids=";".join(link["panel_figure_ids"]))
            writer.writerow(row)
    lines = ["# Figure plan", "", str(project.get("title", "")), "", "This inventory reports explicit plans and sources; it does not validate scientific interpretation.", ""]
    for figure in result["metadata"]["figure_plan"]:
        lines += ["## " + str(figure["display_number"] or figure["role"]) + " (" + figure["id"] + ")", "", str(figure["purpose"]), "", "Claims: " + ", ".join(figure["claim_ids"]), ""]
        lines.extend("- Source: " + item["path"] + " [" + item["status"] + "]" for item in figure["source_inputs"])
        lines.append("")
    (out_dir / "figure-plan.md").write_text("\n".join(lines), encoding="utf-8")
    result["exports"] = {"evidence_map_json": str(out_dir / "evidence-map.json"), "evidence_map_csv": str(out_dir / "evidence-map.csv"), "materials_json": str(out_dir / "materials.json"), "figure_plan": str(out_dir / "figure-plan.md")}
    return result

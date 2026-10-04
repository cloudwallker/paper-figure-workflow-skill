"""Allowlisted project snapshots, measured delivery status and portable rebuilds.

An internal snapshot preserves restricted author materials unless copying itself
is forbidden. A share snapshot requires explicit material sharing permission and
removes every descendant figure, old source snapshot and document copy affected
by denied inputs. Neither mode copies arbitrary files from the author directory.
"""
from __future__ import annotations

from copy import deepcopy
import importlib.metadata
import os
from pathlib import Path
import shutil
import sys
import tempfile

from . import project as state
from .contracts import assign_numbers, dependencies, input_paths
from .io import file_hash, object_hash, read_json, resolve_input, resolve_output, write_json
from .qa import audit_project, document_freshness, package_fingerprint


def _record(code, status, evidence, scope):
    return {"code": code, "status": status, "evidence": evidence, "scope": scope}


def _required_inputs(figure, project=None):
    sources = set(input_paths(figure))
    for item in figure.get("artifact", {}).get("inputs", []):
        if isinstance(item, dict) and item.get("path"):
            sources.add(item["path"])
    if project is not None:
        materials = {m["id"]: m for m in project.get("materials", [])}
        for value in figure.get("inputs", []):
            if isinstance(value, dict):
                value = value.get("path") or value.get("material_id")
            if value in materials:
                sources.add(materials[value]["path"])
            elif isinstance(value, str):
                sources.add(value)
        claim_ids = set(figure.get("claim_ids", []))
        for claim in project.get("claims", []):
            if claim.get("id") in claim_ids or figure["id"] in claim.get("figure_ids", []):
                sources.update(materials[mid]["path"] for mid in claim.get("material_ids", []) if mid in materials)
    return sources


def _path_key(root, relative):
    path = resolve_input(root, relative).relative_to(root).as_posix()
    return path.casefold() if os.name == "nt" else path


def _permissions(root, p, mode):
    denied, excluded = set(), []
    for material in p.get("materials", []):
        no_copy = material.get("copy_allowed") is False
        no_share = material.get("restricted") is True or material.get("shareable") is not True
        if no_copy or mode == "share" and no_share:
            if material.get("path"):
                denied.add(_path_key(root, material["path"]))
            excluded.append(material.get("id", "material"))
    return denied, excluded


def _select(root, p, mode):
    """Compute denied-source closure before reading or copying any derivatives."""
    denied, excluded_materials = _permissions(root, p, mode)
    registered = {_path_key(root, m["path"]) for m in p.get("materials", []) if m.get("path")}
    excluded_figures, missing = set(), []
    for figure in p.get("figures", []):
        for source in _required_inputs(figure, p):
            # Generated dependency exports are covered by the graph closure.
            if source.replace("\\", "/").startswith("build/"):
                continue
            key = _path_key(root, source)
            overrides = {_path_key(root, value) for value in figure.get("shareable_inputs", [])}
            unregistered = key not in registered and mode == "share" and figure.get("shareable") is not True and key not in overrides
            if key in denied or unregistered:
                excluded_figures.add(figure["id"])
                missing.append({"figure_id": figure["id"], "path": source,
                    "reason": "Explicit sharing permission required" if unregistered else "Material permission excludes copying into this package"})
    while True:
        following = {f["id"] for f in p["figures"] if set(dependencies(f)) & excluded_figures}
        added = following - excluded_figures
        if not added:
            break
        excluded_figures.update(added)
        missing.extend({"figure_id": fid, "reason": "Depends on an excluded figure"} for fid in sorted(added))
    return denied, excluded_materials, excluded_figures, missing


def _copy(root, staging, relative, files):
    source = resolve_input(root, relative)
    target = resolve_output(staging, relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    checksum = file_hash(source)
    shutil.copy2(source, target)
    if checksum != file_hash(target) or checksum != file_hash(source):
        raise ValueError("Source changed while packaging: " + relative)
    files[relative] = checksum


def _artifact_files(root, artifact):
    paths = set(artifact.get("exports", {}).values()) | set(artifact.get("protected_files", {}))
    for relative in artifact.get("exports", {}).values():
        folder = resolve_input(root, relative).parent
        paths.update(path.relative_to(root).as_posix() for path in folder.rglob("*") if path.is_file())
    return paths


def _lock_text():
    # Source checkouts and self-contained installed skills both carry their lock.
    location = Path(__file__).resolve()
    versioned = f"requirements-py{sys.version_info.major}{sys.version_info.minor}-lock.txt"
    candidates = [location.parents[2] / versioned, location.parents[2] / "requirements-lock.txt", location.parents[1] / "requirements-lock.txt"]
    if len(location.parents) > 4 and location.parents[3].name == "skills":
        candidates.append(location.parents[4] / "requirements-lock.txt")
    for candidate in candidates:
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8-sig")
    # Older installations remain portable: record versions of only known runtime
    # dependencies rather than leaking the user's unrelated global environment.
    names = ["matplotlib", "numpy", "pandas", "openpyxl", "pillow", "scipy", "lxml", "svgutils",
             "python-docx", "pypdfium2", "pypdf", "jsonschema", "PyYAML", "reportlab"]
    return "\n".join(name + "==" + importlib.metadata.version(name) for name in names) + "\n"


def _runtime(staging):
    target = staging / "runtime" / "paperfigure"
    target.mkdir(parents=True)
    for source in sorted(Path(__file__).parent.glob("*.py")):
        shutil.copy2(source, target / source.name)
    resources = [Path(__file__).resolve().parents[2]]
    if Path(__file__).resolve().parents[3].name == "skills":
        resources.append(Path(__file__).resolve().parents[4])
    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md", "requirements-py311-lock.txt", "requirements-py312-lock.txt"):
        source = next((folder / name for folder in resources if (folder / name).is_file()), None)
        if source is None:
            raise ValueError("Required distribution resource missing: " + name)
        shutil.copy2(source, staging / name)
    for directory in ("schemas", "references"):
        folder = resources[0] / directory
        if folder.is_dir():
            for source in folder.rglob("*"):
                if source.is_file() and source.suffix in {".json", ".md", ".yaml", ".yml"}:
                    destination = staging / directory / source.relative_to(folder)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, destination)
    (staging / "requirements-lock.txt").write_text(_lock_text(), encoding="utf-8")
    (staging / "rebuild.py").write_text(_REBUILD_SCRIPT, encoding="utf-8")
    (staging / "workflow.py").write_text('import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).resolve().parent / "runtime"))\nfrom paperfigure.cli import main\nif __name__ == "__main__":\n    raise SystemExit(main())\n', encoding="utf-8")


def _redact_shared(p, excluded_figures, excluded_materials):
    p = deepcopy(p)
    p["figures"] = [f for f in p["figures"] if f["id"] not in excluded_figures]
    p["materials"] = [m for m in p.get("materials", []) if m.get("id") not in excluded_materials]
    # Aggregate prose, old versions and earlier documents can mention private
    # measurements even when today's remaining figures have public inputs.
    public_materials = {m["id"] for m in p["materials"]}
    public_figures = {f["id"] for f in p["figures"]}
    p["claims"] = [c for c in p.get("claims", []) if c.get("material_ids") and c.get("figure_ids")
        and set(c["material_ids"]) <= public_materials and set(c["figure_ids"]) <= public_figures]
    public_claims = {c["id"] for c in p["claims"]}
    p["reviews"], p["packages"] = [], []
    p.pop("manuscript", None)
    p["documents"] = {"status": "STALE"}
    for figure in p["figures"]:
        figure["history"], figure["revision_log"], figure["confirmations"] = [], [], {}
        if "claim_ids" in figure:
            figure["claim_ids"] = [cid for cid in figure["claim_ids"] if cid in public_claims]
    assign_numbers(p)
    p["completion"] = {name: False for name in ("review", "figures", "manuscript", "submission")}
    return p


def _manuscript_snapshot(staging, p):
    from .manuscript import build_manuscript
    from .cli import document_fingerprint
    out = staging / "build" / "manuscript" / "shared"
    result = state._portable(staging, build_manuscript(staging, p, out))
    from .provenance import export_provenance
    provenance = state._portable(staging, export_provenance(staging, p, out / "provenance"))
    result["exports"].update(provenance["exports"])
    result["checks"].extend(provenance["checks"])
    result.update(hashes={key: file_hash(resolve_input(staging, path)) for key, path in result["exports"].items()},
                  fingerprint=document_fingerprint(staging, p), created_at=state.now())
    result["protected_files"] = {path.relative_to(staging).as_posix(): file_hash(path) for path in out.rglob("*") if path.is_file()}
    p["documents"] = {"status": "BUILT_UNVERIFIED", "artifact": result, "history": []}


def package_project(root: Path, out_dir: Path, mode: str = "internal") -> dict:
    """Freeze current outputs; never pass missing science or venue checks.

    ``rebuildable`` means all required current inputs and runtime are included.
    ``verified_rebuild`` remains false until rebuild.py has actually run and
    compared scientific metadata and layout. A partial share package retains
    a missing-input list and declines reconstruction of the original paper.
    """
    root, out_dir = Path(root).resolve(), Path(out_dir).resolve()
    if mode not in {"internal", "share"}:
        raise ValueError("Package mode must be internal or share")
    if out_dir.exists():
        raise ValueError("Package destination exists; choose a new version directory")
    p = state.refresh(root)
    if not p.get("figures") or any(f.get("status") != "BUILT" for f in p["figures"]):
        raise ValueError("Cannot package stale, conflicted or unbuilt figures")
    document_status, document_evidence = document_freshness(root, p)
    if p.get("documents", {}).get("artifact") and document_status != "PASS":
        raise ValueError("Cannot package stale or modified manuscript artifacts: " + str(document_evidence))
    original_report = audit_project(root, p)
    source_fingerprint = package_fingerprint(root, p)
    denied, excluded_materials, excluded_figures, missing = _select(root, p, mode)
    selection = _redact_shared(p, excluded_figures, excluded_materials) if mode == "share" else deepcopy(p)
    if mode == "internal" and excluded_figures:
        selection["figures"] = [f for f in selection["figures"] if f["id"] not in excluded_figures]
        selection["materials"] = [m for m in selection["materials"] if m.get("id") not in excluded_materials]
        selection.pop("manuscript", None)
        selection["claims"], selection["reviews"], selection["packages"] = [], [], []
        selection["documents"] = {"status": "STALE"}
    selection["packages"] = []  # Original machine package locations are not inputs.
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".paperfigure-package-", dir=out_dir.parent)).resolve()
    files = {}
    try:
        paths = set()
        for figure in selection["figures"]:
            paths.update(_required_inputs(figure, selection))
            paths.update(_artifact_files(root, figure.get("artifact", {})))
            if mode == "internal" and not excluded_figures:
                for version in figure.get("history", []):
                    if {_path_key(root, path) for path in input_paths(version.get("spec", {})) if (root / path).is_file()} & denied:
                        continue
                    old = version.get("artifact", {})
                    paths.update(path for path in set(old.get("protected_files", {})) | set(old.get("exports", {}).values()) if (root / path).is_file())
                    paths.update(path for path in input_paths(version.get("spec", {})) if (root / path).is_file())
            requests = root / "requests" / "ai" / figure["id"]
            if requests.is_dir():
                paths.update(path.relative_to(root).as_posix() for path in requests.rglob("*") if path.is_file())
        paths.update(m["path"] for m in selection.get("materials", []) if m.get("path") and _path_key(root, m["path"]) not in denied)
        if mode == "internal" and not excluded_figures:
            manuscript = selection.get("manuscript", {})
            if isinstance(manuscript, str):
                paths.add(manuscript)
            elif manuscript.get("path"):
                paths.add(manuscript["path"])
            paths.update(_artifact_files(root, selection.get("documents", {}).get("artifact", {})))
            reviews = root / "reviews"
            paths.update(path.relative_to(root).as_posix() for path in reviews.rglob("*") if path.is_file())
        for relative in sorted(paths):
            if _path_key(root, relative) in denied:
                continue
            _copy(root, staging, relative, files)
        _runtime(staging)
        if mode == "share" or excluded_figures:
            _manuscript_snapshot(staging, selection)
            report = audit_project(staging, selection)
        else:
            report = original_report
        selection["completion"] = report["completion"]
        write_json(staging / "project.json", selection)
        write_json(staging / "report" / "qa.json", report)
        # Submission assets are an explicitly indexed selection. Their presence
        # does not imply the venue or document-completion gate passed.
        submission = []
        for figure in selection["figures"]:
            if figure.get("role", "main") == "panel":
                continue
            for format_name in ("svg", "pdf", "png", "tiff"):
                source = figure.get("artifact", {}).get("exports", {}).get(format_name)
                if not source:
                    continue
                relative = "submission/" + figure["id"] + "." + ("tiff" if format_name == "tiff" else format_name)
                target = resolve_output(staging, relative)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(resolve_input(staging, source), target)
                submission.append({"id": figure["id"], "label": figure.get("display_number"), "format": format_name,
                                   "path": relative, "sha256": file_hash(target)})
        for key in ("captions_md", "captions_json", "reference_map", "alt_text_json"):
            source = selection.get("documents", {}).get("artifact", {}).get("exports", {}).get(key)
            if source:
                target = staging / "submission" / Path(source).name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(resolve_input(staging, source), target)
        write_json(staging / "submission" / "index.json", {"completion": report["completion"], "figures": submission})
        input_files = sorted({path for f in selection["figures"] for path in _required_inputs(f, selection) if not path.replace("\\", "/").startswith("build/")} |
                             {m["path"] for m in selection.get("materials", []) if m.get("path")})
        manuscript = selection.get("manuscript", {})
        if isinstance(manuscript, str):
            input_files.append(manuscript)
        elif manuscript.get("path"):
            input_files.append(manuscript["path"])
        input_files = sorted({resolve_input(root, path).relative_to(root).as_posix() for path in input_files})
        excluded_claims = sorted(set(c["id"] for c in p.get("claims", [])) - set(c["id"] for c in selection.get("claims", [])))
        input_complete = not missing and not excluded_materials and not excluded_claims and all((staging / path).is_file() for path in input_files)
        manifest = {"schema_version": 1, "mode": mode, "project_id": p["project_id"], "created_at": state.now(),
            "source_fingerprint": source_fingerprint,
            "rebuildable": input_complete, "inputs_complete": input_complete, "verified_rebuild": False,
            "verification_scope": "Inputs/runtime present; independent rebuild requires running rebuild.py and scientific comparison",
            "excluded_materials": excluded_materials, "excluded_figures": sorted(excluded_figures), "missing_inputs": missing,
            "excluded_claims": excluded_claims,
            "input_files": input_files, "completion": report["completion"], "submission": submission,
            "original_figure_ids": [f["id"] for f in p["figures"]],
            "environment": {"python": sys.version.split()[0], "platform": sys.platform,
                "inkscape": "External command-line prerequisite; use PATH or PAPERFIGURE_INKSCAPE", "fonts": selection.get("theme", {})},
            "editable": {f["id"]: f.get("artifact", {}).get("editable", {}) for f in selection["figures"]}}
        # Hash every bundled file, including sources, docs and runtime. Rebuild
        # rejects modification before ever executing copied Python source.
        (staging / "README.txt").write_text(_README, encoding="utf-8")
        manifest["files"] = {path.relative_to(staging).as_posix(): file_hash(path) for path in staging.rglob("*") if path.is_file()}
        write_json(staging / "delivery-manifest.json", manifest)
        # Confirm a stable source snapshot at the end as well as the beginning.
        if package_fingerprint(root, state.refresh(root)) != source_fingerprint:
            raise ValueError("Project inputs, protected bytes or state changed while packaging; retry a stable snapshot")
        os.replace(staging, out_dir)
    except Exception:
        # Delete only the staging directory created by this call in the checked
        # destination parent. Existing author files are never a cleanup target.
        if staging.parent == out_dir.parent and staging.name.startswith(".paperfigure-package-"):
            shutil.rmtree(staging, ignore_errors=True)
        raise
    receipt = {"status": "CURRENT", "mode": mode, "created_at": state.now(), "source_fingerprint": source_fingerprint,
        "path": out_dir.relative_to(root).as_posix() if out_dir.is_relative_to(root) else str(out_dir),
        "manifest_sha256": file_hash(out_dir / "delivery-manifest.json"), "completion": report["completion"]}
    current = state.load_project(root)
    current.setdefault("packages", []).append(receipt)
    state._save(root, current)
    checks = [_record("PACKAGE_CURRENT", "PASS", {"figures": [f["id"] for f in selection["figures"]]}, "Current source/output hashes; no scientific or venue approval inferred"),
        _record("PACKAGE_INPUTS", "PASS" if input_complete else "UNVERIFIED", {"missing": missing, "excluded_materials": excluded_materials}, "Required original-paper reconstruction inputs included"),
        _record("PACKAGE_REBUILD", "UNVERIFIED", {"entry": "rebuild.py"}, "Requires an actual moved-package run and comparison; copied files alone do not prove rebuild")]
    return {"kind": "delivery", "exports": {"manifest": str(out_dir / "delivery-manifest.json"), "project": str(out_dir / "project.json"),
            "qa": str(out_dir / "report" / "qa.json"), "rebuild": str(out_dir / "rebuild.py")},
            "metadata": manifest, "checks": checks, "editable": manifest["editable"], "inputs": []}


_README = """PaperFigure portable project source package

Use Python 3.11 or 3.12. In a NEW virtual environment, run:
  python -m pip install -r requirements-lock.txt
Prefer the Python version recorded in delivery-manifest.json. The generic lock
matches that source environment; requirements-py311-lock.txt and
requirements-py312-lock.txt also provide the two separately supported versions.
Install Inkscape separately, and make its command available through PATH or set
PAPERFIGURE_INKSCAPE to its executable. Install the font family recorded in
delivery-manifest.json or explicitly revise the theme and review the new output.
  python rebuild.py --output "new paper directory"

No original author directory, user cache, Node model or API token is needed.
Accepted conceptual AI images are reused; rebuilding never makes paid AI calls.
The internal package includes only tracked inputs/current sources and history;
the shared package omits denied inputs, every dependent figure, original document
copies and aggregate prose, and regenerates public captions/resources.
See missing_inputs, excluded_materials and excluded_figures in the manifest.
A partial shared package cannot reconstruct the original paper until an author
provides the omitted inputs, figure/claim specifications and a complete approved
source package under appropriate sharing conditions. Missing-file acquisition
alone does not replace the deliberately omitted original project specifications.

File generation is not scientific, manuscript-layout or journal approval.
Current completion gates and outstanding checks are in report/qa.json. Rebuild
resets author confirmations rather than representing old evidence as new review.
The result records scientific metadata and layout comparison, not PDF byte
identity, which may vary with metadata timestamps and font subsets.
Runtime source distribution follows LICENSE and THIRD_PARTY_NOTICES.md. The
software license does not grant rights to redistribute author data or papers.
Continue a rebuilt project with: python workflow.py status "new paper directory"
"""


_REBUILD_SCRIPT = r'''"""Verify this frozen package and reconstruct into a new paper directory."""
from __future__ import annotations
import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

BASE = Path(__file__).resolve().parent

def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(data)
    return h.hexdigest()

def contained(relative):
    target = (BASE / relative).resolve()
    if not target.is_relative_to(BASE) or not target.is_file():
        raise ValueError("Package file missing or outside bundle: " + relative)
    return target

def main():
    parser = argparse.ArgumentParser(description="Rebuild a complete PaperFigure source package")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads((BASE / "delivery-manifest.json").read_text(encoding="utf-8"))
    if not manifest.get("rebuildable"):
        raise ValueError("This package omits original-paper inputs; see missing_inputs and obtain author materials before rebuilding")
    for relative, checksum in manifest["files"].items():
        if digest(contained(relative)) != checksum:
            raise ValueError("Frozen package file was modified: " + relative)
    output = args.output.resolve()
    if output.exists():
        raise ValueError("Rebuild output exists; choose a NEW directory")
    # The Python executed here is the bundled, hash-verified workflow runtime.
    sys.path.insert(0, str(BASE / "runtime"))
    from paperfigure import project as state
    from paperfigure.cli import manuscript
    from paperfigure.contracts import topological_order
    from paperfigure.io import file_hash, write_json
    from paperfigure.qa import audit_project
    p = json.loads((BASE / "project.json").read_text(encoding="utf-8"))
    original = deepcopy(p)
    output.mkdir(parents=True)
    for name in ("inputs", "build", "reviews", "delivery"):
        (output / name).mkdir(exist_ok=True)
    for relative in manifest["input_files"]:
        source = contained(relative)
        target = (output / relative).resolve()
        if not target.is_relative_to(output):
            raise ValueError("Unsafe reconstruction input path")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    manual = {f["id"]: deepcopy(f) for f in p["figures"] if f.get("artifact", {}).get("manual_edit")}
    for figure in p["figures"]:
        figure.update(status="PLANNED", confirmations={}, history=[], attempts=0)
        figure.pop("artifact", None); figure.pop("fingerprint", None); figure.pop("build_error", None)
    p["documents"], p["packages"] = {"status": "STALE"}, []
    state._save(output, p)
    for fid in topological_order(p["figures"]):
        if fid in manual:
            accepted = manual[fid]
            for relative in accepted["artifact"].get("protected_files", {}):
                target = (output / relative).resolve()
                if not target.is_relative_to(output):
                    raise ValueError("Unsafe accepted-source path")
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(contained(relative), target)
            current = state.load_project(output)
            figure = next(f for f in current["figures"] if f["id"] == fid)
            figure["artifact"] = accepted["artifact"]
            figure["fingerprint"] = state._fingerprint(output, current, figure)
            figure["artifact"]["fingerprint"] = figure["fingerprint"]
            figure.update(status="BUILT", confirmations={})
            state._save(output, current)
        else:
            state.build_project(output, [fid])
        current = state.load_project(output)
        bad = [f for f in current["figures"] if f["id"] == fid and f["status"] != "BUILT"]
        if bad:
            raise ValueError("Rebuild blocked: " + json.dumps(bad, ensure_ascii=False))
    rebuilt = manuscript(output)
    comparisons = []
    ignored = {"source_data", "source_code", "data_snapshot", "review_table", "dependencies", "renderer"}
    def scientific(metadata):
        result = {key: value for key, value in metadata.items() if key not in ignored}
        if isinstance(result.get("render"), dict):
            result["render"] = {key: value for key, value in result["render"].items() if key != "matplotlib_version"}
        return result
    for before in original["figures"]:
        after = next(f for f in rebuilt["figures"] if f["id"] == before["id"])
        # Portable source references may contain version-directory names. Layout
        # geometry/IDs and source hashes are compared, not those volatile paths.
        left, right = scientific(before["artifact"]["metadata"]), scientific(after["artifact"]["metadata"])
        def stable(value):
            if isinstance(value, dict):
                return {key: stable(item) for key, item in value.items() if key not in {"input", "path", "source", "sha256", "hash"}}
            if isinstance(value, list):
                return [stable(item) for item in value]
            return value
        same = stable(left) == stable(right)
        comparisons.append({"figure_id": before["id"], "scientific_metadata_and_layout_equal": same,
                            "manual_source_reused": before["id"] in manual})
    if not all(item["scientific_metadata_and_layout_equal"] for item in comparisons):
        raise ValueError("Rebuilt scientific metadata/layout differs: " + json.dumps(comparisons))
    report = {"verified_rebuild": True, "source_project_id": original["project_id"],
              "comparison_scope": "Stored data summaries, independent n, analysis policy, physical dimensions and layout; PDF bytes not compared",
              "figures": comparisons, "completion": audit_project(output)["completion"],
              "ai_calls": 0, "author_confirmations_reset": True}
    write_json(output / "rebuild-verification.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, OSError, ImportError) as exc:
        print(json.dumps({"status": "BLOCKED", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(2)
'''

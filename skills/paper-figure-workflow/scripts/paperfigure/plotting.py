"""Scientific plotting facade with project-safe inputs and portable sources."""

from __future__ import annotations

import copy
from importlib.metadata import version
import json
from pathlib import Path
import shutil

from . import _plot_engine as engine


def profile_table(path: Path, sheet: str | int = 0) -> dict:
    """Inspect CSV/TSV/XLSX values, types, missing cells and cached-formula cells.

    Literal NA and identifier zeroes are preserved. XLSX sheet is an index or
    exact name; formulas without stored values require external recalculation.
    """
    return engine.profile(Path(path), sheet)


def render_plot(spec: dict, project_dir: Path, out_dir: Path, theme: dict | None = None) -> dict:
    """Render an explicit plot specification without mutating project state.

    Required: plot_type, data.path and mapping. Summary plots declare experimental
    unit, aggregation and error.type; CI adds level/method. Duplicate technical
    rows require unit_aggregation; paired rows always require unique unit/group.
    Missing cells default to error; drop/complete_cases are explicit and logged.
    Lines and timecourses declare sort_x. Effects supply interval type/source.
    SVG/PDF/PNG, numeric metadata and an independent source bundle are returned.
    Scientific assumptions and visual review remain UNVERIFIED.
    """
    from .io import artifact_result, file_hash, resolve_input, write_json

    project_dir, out_dir = Path(project_dir).resolve(), Path(out_dir).resolve()
    if out_dir == project_dir:
        raise ValueError("out_dir must be a dedicated artifact directory, not the project source root")
    data = spec.get("data")
    if isinstance(data, str):
        data = {"path": data}
    if not isinstance(data, dict) or not data.get("path"):
        raise ValueError("data.path is required")
    input_path = resolve_input(project_dir, data["path"])
    if out_dir == input_path or out_dir in input_path.parents:
        raise ValueError("out_dir may not contain the original input data")
    input_hash = file_hash(input_path)
    table = engine.read_table(input_path, data.get("sheet", 0))
    metadata = engine.prepare(spec, table)
    metadata.update(source_data={"path": data["path"], "hash": input_hash, "sheet": table["sheet"]},
                    renderer="matplotlib", independent_n_definition="distinct declared experimental unit; technical rows explicitly aggregated",
                    source_code="source/plot.py", data_snapshot=f"source/original_data{input_path.suffix.lower()}",
                    review_table="source/plot_data.csv")
    exports = engine.draw(spec, metadata, out_dir, theme)
    packages = ["matplotlib", "numpy"]
    if input_path.suffix.lower() == ".xlsx":
        packages.append("openpyxl")
    if spec.get("error", {}).get("type") == "ci" and spec["error"].get("method") == "t":
        packages.append("scipy")
    metadata["dependencies"] = {package: version(package) for package in packages}
    source_dir = out_dir / "source"
    source_dir.mkdir(parents=True, exist_ok=True)
    engine.write_snapshot(table, source_dir / "plot_data.csv")
    original_snapshot = source_dir / f"original_data{input_path.suffix.lower()}"
    shutil.copy2(input_path, original_snapshot)
    if file_hash(original_snapshot) != input_hash:
        raise ValueError("Input data changed while rendering; retry using a stable source snapshot")
    shutil.copy2(Path(engine.__file__), source_dir / "plot_runtime.py")
    portable_spec = copy.deepcopy(spec)
    portable_spec["data"] = {"path": original_snapshot.name, "sheet": data.get("sheet", 0)}
    write_json(source_dir / "plot_spec.json", portable_spec)
    write_json(source_dir / "theme.json", dict(theme or {}))
    (source_dir / "plot.py").write_text(_PORTABLE_SCRIPT, encoding="utf-8")
    (source_dir / "requirements.txt").write_text(
        "".join(f"{package}=={package_version}\n" for package, package_version in metadata["dependencies"].items()), encoding="utf-8")
    (source_dir / "README.txt").write_text(
        "Portable plot source. Run: python plot.py --output-dir rebuilt\n"
        "Install the recorded runtime versions with: python -m pip install -r requirements.txt\n"
        "Dependencies: matplotlib, numpy; openpyxl for the original XLSX, scipy for Student-t CI.\n"
        "plot_data.csv is an unfiltered snapshot. plot_spec.json records every analysis convention.\n"
        "Rebuilding reads original_data with the recorded sheet, preserving Excel cell types and explicit missing tokens.\n"
        "This rebuilds rendering and declared summaries; author scientific judgments remain unverified.\n", encoding="utf-8")
    checks = [
        {"code": "data_mapping", "status": "PASS", "evidence": {"mapping": metadata["mapping"], "rows": metadata["row_count"], "excluded": metadata["excluded"]}, "scope": "Declared columns, numeric values, missing policy, and independent-unit counting"},
        {"code": "numeric_summary", "status": "PASS", "evidence": {"metadata": "metadata.json"}, "scope": "Calculated descriptive summaries or consistency of supplied interval bounds; no hypothesis tests"},
        {"code": "statistical_assumptions", "status": "UNVERIFIED", "evidence": {"analysis": metadata["analysis"]}, "scope": "Author must verify experimental-unit meaning, independence, and the selected analysis assumptions"},
        {"code": "visual_review", "status": "UNVERIFIED", "evidence": {"preview": exports["png"]}, "scope": "Actual preview readability and correspondence to the intended scientific claim"},
        {"code": "render", "status": "PASS", "evidence": {"exports": list(exports), "dimensions": metadata["render"]}, "scope": "Matplotlib generated SVG, PDF and PNG files; no universal journal compliance claim"},
    ]
    if metadata["plot_type"] == "effects":
        checks.append({"code": "supplied_analysis", "status": "UNVERIFIED", "evidence": metadata["interval"], "scope": "Supplied estimates/intervals are plotted unchanged; external analysis correctness is not validated"})
    if metadata["source_formula_cells"]:
        checks.append({"code": "spreadsheet_formula_cache", "status": "UNVERIFIED", "evidence": {"cells": metadata["source_formula_cells"]}, "scope": "Stored spreadsheet formula results were used; author must verify recalculation and freshness"})
    write_json(out_dir / "metadata.json", metadata)
    result = artifact_result("plot", out_dir, exports, metadata, checks)
    result["editable"] = {"level": "rebuildable", "source": "source/plot.py", "svg_text": True,
                          "scope": "Data, code and specifications can be changed and rebuilt; SVG text remains editable"}
    result["inputs"] = [{"path": data["path"], "hash": input_hash}]
    return result


_PORTABLE_SCRIPT = '''"""Rebuild this plot from its local source snapshot, outside the Skill package."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import plot_runtime

parser = argparse.ArgumentParser(description="Rebuild a PaperFigure plot source bundle")
parser.add_argument("--output-dir", default="rebuilt")
args = parser.parse_args()
base = Path(__file__).resolve().parent
spec = json.loads((base / "plot_spec.json").read_text(encoding="utf-8"))
theme = json.loads((base / "theme.json").read_text(encoding="utf-8"))
table = plot_runtime.read_table(base / spec["data"]["path"], spec["data"].get("sheet", 0))
metadata = plot_runtime.prepare(spec, table)
plot_runtime.draw(spec, metadata, Path(args.output_dir).resolve(), theme)
'''

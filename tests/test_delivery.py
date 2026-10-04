"""Real-file QA and portable/restricted delivery behavior."""
from __future__ import annotations

import importlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/paper-figure-workflow/scripts"
sys.path.insert(0, str(SCRIPTS))
from paperfigure import project as state
from paperfigure.io import write_json


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="交付 校验 ")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "原作者 论文"
        state.init_project(self.root, "合成材料验证")
        (self.root / "inputs/data.csv").write_text("unit,group,value\nU1,A,2\nU2,A,4\n", encoding="utf-8")

    def module(self, name):
        try:
            return importlib.import_module("paperfigure." + name)
        except ModuleNotFoundError as exc:
            self.fail(f"Required delivery module missing: {exc}")

    def add_plot(self, fid="F001", path="inputs/data.csv", role="main"):
        state.add_figure(self.root, {"id": fid, "role": role, "type": "plot", "plot_type": "group",
            "data": {"path": path}, "mapping": {"unit": "unit", "group": "group", "value": "value"},
            "aggregation": "mean", "error": {"type": "sd"}, "units": {"value": "mg"},
            "width_mm": 80, "height_mm": 60, "dpi": 150, "caption": "Recorded measured response."})

    def build(self):
        p = state.build_project(self.root)
        self.assertTrue(all(f["status"] == "BUILT" for f in p["figures"]), p)
        return p

    def manuscript(self):
        from paperfigure.cli import manuscript
        return manuscript(self.root)

    def statuses(self, result):
        return {c["code"]: c["status"] for c in result["checks"]}

    def test_claims_and_missing_author_evidence_cannot_complete_submission(self):
        self.add_plot()
        p = self.build()
        p["claims"] = [{"id": "C001", "status": "PASS", "text": "Everything is scientifically verified"}]
        p["completion"] = {"submission": True}
        write_json(self.root / "project.json", p)
        result = self.module("qa").audit_project(self.root)
        self.assertFalse(result["completion"]["figures"])
        self.assertFalse(result["completion"]["submission"])
        self.assertEqual(self.statuses(result)["CLAIMS_EVIDENCE"], "UNVERIFIED")
        self.assertEqual(self.statuses(result)["AUTHOR_SCIENCE_F001"], "UNVERIFIED")
        self.assertEqual(state.load_project(self.root)["figures"][0]["confirmations"], {})

    def test_na_without_reason_and_science_na_even_with_reason_do_not_bypass(self):
        self.add_plot()
        p = self.build()
        p["figures"][0]["artifact"]["checks"].append({"code": "pretend", "status": "NA", "scope": "science"})
        p["figures"][0]["confirmations"]["science"] = {"status": "NA", "reason": "Time is short"}
        write_json(self.root / "project.json", p)
        result = self.module("qa").audit_project(self.root)
        self.assertEqual(self.statuses(result)["CHECK_SCHEMA_F001"], "FAIL")
        self.assertFalse(result["completion"]["submission"])
        self.assertNotEqual(self.statuses(result)["AUTHOR_SCIENCE_F001"], "PASS")

    def test_author_confirmation_is_bound_to_current_inputs_and_non_author_is_rejected(self):
        self.add_plot()
        self.build()
        state.confirm(self.root, "F001", "science", "作者核对实验单位U1/U2与独立n=2及SD定义")
        result = self.module("qa").audit_project(self.root)
        self.assertEqual(self.statuses(result)["AUTHOR_SCIENCE_F001"], "PASS")
        p = state.load_project(self.root)
        p["figures"][0]["confirmations"]["science"]["actor"] = "agent"
        write_json(self.root / "project.json", p)
        self.assertNotEqual(self.statuses(self.module("qa").audit_project(self.root))["AUTHOR_SCIENCE_F001"], "PASS")
        (self.root / "inputs/data.csv").write_text("unit,group,value\nU1,A,20\nU2,A,4\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.module("delivery").package_project(self.root, self.base / "旧输入包")
        self.assertFalse((self.base / "旧输入包").exists())

    def test_modified_output_cannot_be_packaged(self):
        self.add_plot()
        p = self.build()
        png = self.root / p["figures"][0]["artifact"]["exports"]["png"]
        Image.new("RGB", (20, 20), "red").save(png)
        with self.assertRaises(ValueError):
            self.module("delivery").package_project(self.root, self.base / "旧导出包")

    def test_export_audit_reads_actual_dimensions_and_dpi_despite_optimistic_metadata(self):
        self.add_plot()
        p = self.build()
        figure = p["figures"][0]
        figure["artifact"]["metadata"]["dpi"] = 600
        report = self.module("qa").audit_exports(self.root, figure, {"dpi": 300})
        self.assertEqual(self.statuses(report)["EXPORT_DIMENSIONS_F001"], "PASS")
        self.assertEqual(self.statuses(report)["EXPORT_DPI_F001"], "FAIL")
        self.assertLess(report["metadata"]["png"]["effective_dpi"][0], 152)
        self.assertAlmostEqual(report["metadata"]["pdf"]["width_mm"], 80, places=1)

    def test_raster_source_effective_dpi_is_checked_inside_vector_export(self):
        Image.new("RGB", (100, 50), "gray").save(self.root / "inputs/image.png")
        state.add_figure(self.root, {"id": "F001", "type": "image", "input": "inputs/image.png", "width_mm": 80})
        p = self.build()
        report = self.module("qa").audit_exports(self.root, p["figures"][0], {"dpi": 300})
        self.assertEqual(self.statuses(report)["EXPORT_RASTER_DPI_F001"], "FAIL")
        self.assertLess(report["metadata"]["svg"]["raster_layers"][0]["effective_dpi"][0], 32)

    def test_actual_heatmap_svg_base64_whitespace_is_decoded_but_invalid_bytes_rejected(self):
        import re
        from paperfigure.composition import _read_svg, SVG_NS, XLINK_NS

        (self.root / "inputs/matrix.csv").write_text(
            "row,column,value\nR1,C1,2\nR1,C2,4\nR2,C1,6\nR2,C2,8\n", encoding="utf-8")
        state.add_figure(self.root, {"id": "S001", "role": "supplement", "type": "plot",
            "plot_type": "heatmap", "data": {"path": "inputs/matrix.csv"},
            "mapping": {"row": "row", "column": "column", "value": "value"},
            "width_mm": 80, "height_mm": 60, "dpi": 300, "caption": "Measured matrix values."})
        figure = self.build()["figures"][0]
        svg = self.root / figure["artifact"]["exports"]["svg"]
        original = svg.read_text(encoding="utf-8")
        node = _read_svg(svg, self.root)[0]
        href = next(node.iter(f"{{{SVG_NS}}}image")).get(f"{{{XLINK_NS}}}href")
        self.assertRegex(href.split(";base64,", 1)[1], r"[ \t\r\n\f\v]")
        report = self.module("qa").audit_exports(self.root, figure, {"dpi": 300})
        self.assertEqual(self.statuses(report)["EXPORT_DIMENSIONS_S001"], "PASS", report)
        self.assertEqual(self.statuses(report)["EXPORT_RASTER_DPI_S001"], "PASS", report)
        self.assertTrue(report["metadata"]["svg"]["raster_layers"])
        for invalid in ("!", "\u00a0"):
            with self.subTest(invalid=repr(invalid)):
                svg.write_text(re.sub(r"(;base64,)", lambda match: match[1] + invalid,
                    original, count=1), encoding="utf-8")
                rejected = self.module("qa").audit_exports(self.root, figure, {"dpi": 300})
                self.assertEqual(self.statuses(rejected)["EXPORT_DIMENSIONS_S001"], "FAIL")
                self.assertNotIn("svg", rejected["metadata"])

    def test_image_batch_disagreement_is_not_hidden_by_individual_pass_checks(self):
        for index, window in enumerate(([0, 255], [0, 200]), 1):
            path = f"inputs/image{index}.png"
            Image.new("L", (400, 200), 80).save(self.root / path)
            state.add_figure(self.root, {"id": f"F00{index}", "type": "image", "input": path,
                "width_mm": 30, "crop": [0, 0, 400, 200], "window": window, "batch_id": "same-run",
                "batch_policy": {"crop": [0, 0, 400, 200], "window": window},
                "calibration": {"units_per_pixel": index * 0.5, "unit": "um", "source": "scope calibration"}})
        self.build()
        report = self.module("qa").audit_project(self.root)
        self.assertEqual(self.statuses(report)["IMAGE_BATCH_same-run"], "FAIL")
        self.assertFalse(report["completion"]["figures"])

    def test_internal_source_package_rebuilds_after_move_without_original_directory(self):
        self.add_plot()
        self.build()
        self.manuscript()
        result = self.module("delivery").package_project(self.root, self.base / "内部 源包")
        self.assertEqual(result["kind"], "delivery")
        self.assertTrue(result["metadata"]["rebuildable"])
        moved = self.base / "干净位置" / "搬迁包"
        shutil.copytree(self.base / "内部 源包", moved)
        shutil.rmtree(self.root)
        for needed in ("project.json", "runtime/paperfigure/project.py", "requirements-lock.txt", "rebuild.py"):
            self.assertTrue((moved / needed).is_file(), needed)
        self.assertNotIn(str(self.root), (moved / "project.json").read_text(encoding="utf-8"))
        env = dict(os.environ)
        env.pop("PYTHONPATH", None)
        output = self.base / "全新 重建"
        completed = subprocess.run([sys.executable, str(moved / "rebuild.py"), "--output", str(output)],
            cwd=self.base, capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        rebuilt = json.loads((output / "project.json").read_text(encoding="utf-8"))
        figure = rebuilt["figures"][0]
        self.assertEqual(figure["status"], "BUILT")
        self.assertEqual(figure["artifact"]["metadata"]["n"], 2)
        self.assertEqual(figure["artifact"]["metadata"]["summaries"][0]["estimate"], 3)
        self.assertIn("<text", (output / figure["artifact"]["exports"]["svg"]).read_text(encoding="utf-8"))
        self.assertTrue(rebuilt["documents"]["artifact"]["exports"]["docx"])

    def test_share_excludes_restricted_material_all_descendants_and_source_snapshots(self):
        self.add_plot("F001")
        (self.root / "inputs/restricted.csv").write_text("unit,group,value\nPRIVATE_SUBJECT,A,17\nPRIVATE_SUBJECT_2,A,19\n", encoding="utf-8")
        self.add_plot("F002", "inputs/restricted.csv", "panel")
        state.add_figure(self.root, {"id": "F003", "type": "composition", "width_mm": 100, "height_mm": 70,
            "panels": [{"id": "a", "figure_id": "F002", "x_mm": 0, "y_mm": 0, "width_mm": 100, "height_mm": 70}]})
        p = state.load_project(self.root)
        p["materials"] = [{"id": "M001", "path": "inputs/data.csv", "shareable": True},
                          {"id": "M002", "path": "inputs/restricted.csv", "restricted": True}]
        write_json(self.root / "project.json", p)
        self.build()
        self.manuscript()
        output = self.base / "共享包"
        result = self.module("delivery").package_project(self.root, output, "share")
        self.assertFalse(result["metadata"]["rebuildable"])
        self.assertEqual(set(result["metadata"]["excluded_figures"]), {"F002", "F003"})
        self.assertEqual(result["metadata"]["excluded_materials"], ["M002"])
        shared = json.loads((output / "project.json").read_text(encoding="utf-8"))
        self.assertEqual([f["id"] for f in shared["figures"]], ["F001"])
        self.assertFalse(any("F002" in p.parts or "F003" in p.parts for p in output.rglob("*")))
        for path in output.rglob("*"):
            if path.is_file() and path.suffix in {".csv", ".json", ".txt", ".py", ".md", ".svg"}:
                self.assertNotIn("PRIVATE_SUBJECT", path.read_text(encoding="utf-8"), str(path))
        self.assertFalse(any(p.name == "restricted.csv" or p.name == "original_data.csv" and "F002" in p.parts for p in output.rglob("*")))

    def test_shareable_false_also_excludes_source_and_document_copies(self):
        self.add_plot()
        p = state.load_project(self.root)
        p["materials"] = [{"id": "M001", "path": "inputs/data.csv", "shareable": False}]
        write_json(self.root / "project.json", p)
        self.build()
        self.manuscript()
        result = self.module("delivery").package_project(self.root, self.base / "全受限", "share")
        self.assertEqual(result["metadata"]["excluded_figures"], ["F001"])
        self.assertFalse((self.base / "全受限" / "inputs/data.csv").exists())
        self.assertFalse((self.base / "全受限" / "build/F001").exists())

    def test_unsupported_requested_format_is_not_passed_just_because_key_exists(self):
        self.add_plot()
        p = self.build()
        f = p["figures"][0]
        f["artifact"]["exports"]["tiff"] = "inputs/missing.tiff"
        report = self.module("qa").audit_exports(self.root, f, {"dpi": 100, "formats": ["tiff"]})
        self.assertEqual(self.statuses(report)["EXPORT_FORMATS_F001"], "FAIL")

    def test_scientific_na_with_reason_and_failed_artifact_check_block_figures(self):
        self.add_plot()
        self.build()
        for layer in ("science", "visual", "technical"):
            state.confirm(self.root, "F001", layer, "Reviewed declared units, mapping, n and actual output against source")
        p = state.load_project(self.root)
        p["profile"]["dpi"] = 100
        write_json(self.root / "project.json", p)
        self.build()
        for layer in ("science", "visual", "technical"):
            state.confirm(self.root, "F001", layer, "Reviewed declared units, mapping, n and actual output against source")
        p = state.load_project(self.root)
        p["figures"][0]["artifact"]["checks"].append({"code": "data_mapping", "status": "NA", "reason": "Busy", "evidence": {}, "scope": "Critical mapping"})
        p["figures"][0]["artifact"]["checks"].append({"code": "label_clipping", "status": "FAIL", "evidence": {"label": "outside"}, "scope": "Visible label outside canvas"})
        write_json(self.root / "project.json", p)
        report = self.module("qa").audit_project(self.root)
        self.assertEqual(self.statuses(report)["CHECK_SCHEMA_F001"], "FAIL")
        self.assertFalse(report["completion"]["figures"])

    def test_package_does_not_copy_untracked_secrets_or_tool_cache(self):
        self.add_plot()
        self.build()
        (self.root / ".env").write_text("TOKEN=SYNTHETIC_LOCAL_SECRET", encoding="utf-8")
        (self.root / "inputs/untracked.txt").write_text("SYNTHETIC_LOCAL_SECRET", encoding="utf-8")
        out = self.base / "allowlist package"
        self.module("delivery").package_project(self.root, out)
        self.assertFalse((out / ".env").exists())
        self.assertFalse((out / "inputs/untracked.txt").exists())

    def test_package_refuses_existing_target_and_keeps_its_contents(self):
        self.add_plot()
        self.build()
        out = self.base / "existing"
        out.mkdir()
        sentinel = out / "keep.txt"
        sentinel.write_text("keep", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.module("delivery").package_project(self.root, out)
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep")

    def test_mixed_composition_measures_embedded_raster_at_nested_final_viewport(self):
        Image.new("RGB", (800, 400), "gray").save(self.root / "inputs/image.png")
        state.add_figure(self.root, {"id": "F001", "type": "image", "role": "panel", "input": "inputs/image.png", "width_mm": 50})
        state.add_figure(self.root, {"id": "F002", "type": "composition", "width_mm": 100, "height_mm": 50,
            "panels": [{"id": "a", "figure_id": "F001", "x_mm": 0, "y_mm": 0, "width_mm": 100, "height_mm": 50}]})
        p = self.build()
        report = self.module("qa").audit_exports(self.root, p["figures"][1], {"dpi": 150})
        self.assertEqual(self.statuses(report)["EXPORT_RASTER_DPI_F002"], "PASS")
        dpi = report["metadata"]["svg"]["raster_layers"][0]["effective_dpi"]
        self.assertAlmostEqual(dpi[0], 203.2, places=1)
        self.assertAlmostEqual(dpi[1], 203.2, places=1)

    def test_current_caption_and_reference_outputs_required_for_figure_completion(self):
        self.add_plot()
        p = state.load_project(self.root)
        p["profile"]["dpi"] = 100
        write_json(self.root / "project.json", p)
        self.build()
        for layer in ("science", "visual", "technical"):
            state.confirm(self.root, "F001", layer, "Source columns/unit/n/error and physical-size figure inspected")
        report = self.module("qa").audit_project(self.root)
        self.assertFalse(report["completion"]["figures"])
        self.assertFalse(report["completion"]["review"])
        self.manuscript()
        report = self.module("qa").audit_project(self.root)
        self.assertTrue(report["completion"]["figures"])
        self.assertTrue(report["completion"]["review"])
        self.assertFalse(report["completion"]["manuscript"])
        self.assertFalse(report["completion"]["submission"])

    def test_modified_latex_resource_invalidates_manuscript_and_package(self):
        self.add_plot()
        self.build()
        p = self.manuscript()
        doc = p["documents"]["artifact"]
        resource = next((self.root / doc["exports"]["latex"]).parent.glob("resources/*/*.pdf"))
        doc["protected_files"] = {resource.relative_to(self.root).as_posix(): self.module("qa").file_hash(resource)}
        write_json(self.root / "project.json", p)
        resource.write_bytes(b"modified")
        report = self.module("qa").audit_project(self.root)
        self.assertEqual(self.statuses(report)["MANUSCRIPT_FRESHNESS"], "FAIL")
        with self.assertRaises(ValueError):
            self.module("delivery").package_project(self.root, self.base / "bad-resource")

    def test_shared_permission_matches_windows_separators_even_with_figure_override(self):
        self.add_plot()
        p = state.load_project(self.root)
        p["figures"][0]["shareable"] = True
        p["materials"] = [{"id": "M001", "path": "inputs\\data.csv", "restricted": True}]
        write_json(self.root / "project.json", p)
        self.build()
        result = self.module("delivery").package_project(self.root, self.base / "separator-policy", "share")
        self.assertEqual(result["metadata"]["excluded_figures"], ["F001"])
        self.assertFalse((self.base / "separator-policy" / "inputs/data.csv").exists())

    def test_accepted_manual_source_is_reused_in_rebuild(self):
        self.add_plot()
        p = self.build()
        svg = self.root / p["figures"][0]["artifact"]["exports"]["svg"]
        svg.write_text(svg.read_text(encoding="utf-8").replace("</svg>", "<!-- accepted source review -->\n</svg>"), encoding="utf-8")
        p = state.adopt_edit(self.root, "F001", "Accepted source review annotation; rendered geometry unchanged")
        self.manuscript()
        result = self.module("delivery").package_project(self.root, self.base / "manual-source")
        completed = subprocess.run([sys.executable, result["exports"]["rebuild"], "--output", str(self.base / "manual-rebuilt")],
            cwd=self.base, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        rebuilt = state.load_project(self.base / "manual-rebuilt")
        frozen = self.base / "manual-rebuilt" / rebuilt["figures"][0]["artifact"]["exports"]["svg"]
        self.assertIn("accepted source review", frozen.read_text(encoding="utf-8"))
        verification = json.loads((self.base / "manual-rebuilt/rebuild-verification.json").read_text(encoding="utf-8"))
        self.assertTrue(verification["figures"][0]["manual_source_reused"])

    def test_declared_target_geometry_is_measured_separately_from_figure_spec(self):
        self.add_plot()
        p = self.build()
        report = self.module("qa").audit_exports(self.root, p["figures"][0], {"dpi": 100, "width_mm": 90, "max_height_mm": 55})
        self.assertEqual(self.statuses(report)["EXPORT_DIMENSIONS_F001"], "PASS")
        self.assertEqual(self.statuses(report)["EXPORT_TARGET_SIZE_F001"], "FAIL")

    def test_intermediate_vector_panel_uses_its_own_preview_spec(self):
        self.add_plot(role="panel")
        p = self.build()
        report = self.module("qa").audit_exports(self.root, p["figures"][0], {"dpi": 300, "width_mm": 180})
        self.assertEqual(self.statuses(report)["EXPORT_DPI_F001"], "PASS")
        self.assertEqual(self.statuses(report)["EXPORT_TARGET_SIZE_F001"], "PASS")

    def test_package_receipt_becomes_stale_but_frozen_bundle_remains_unchanged(self):
        self.add_plot()
        self.build()
        result = self.module("delivery").package_project(self.root, self.base / "receipt")
        frozen = Path(result["exports"]["manifest"])
        checksum = self.module("qa").file_hash(frozen)
        p = state.load_project(self.root)
        self.assertEqual(p["packages"][-1]["status"], "CURRENT")
        (self.root / "inputs/data.csv").write_text("unit,group,value\nU1,A,20\nU2,A,4\n", encoding="utf-8")
        p = state.refresh(self.root)
        self.assertEqual(p["packages"][-1]["status"], "STALE")
        self.assertEqual(self.module("qa").file_hash(frozen), checksum)

    def test_manuscript_final_gates_only_require_selected_document_route(self):
        self.add_plot()
        self.build()
        p = self.manuscript()
        report = self.module("qa").audit_project(self.root)
        pending = next(c for c in report["checks"] if c["code"] == "MANUSCRIPT_FINAL_VERIFICATION")["evidence"]["pending"]
        self.assertIn("DOCX_RENDER", pending)
        self.assertNotIn("LATEX_COMPILE", pending)
        p["manuscript"] = {"delivery_format": "latex"}
        write_json(self.root / "project.json", p)
        report = self.module("qa").audit_project(self.root)
        pending = next(c for c in report["checks"] if c["code"] == "MANUSCRIPT_FINAL_VERIFICATION")["evidence"]["pending"]
        self.assertIn("LATEX_COMPILE", pending)
        self.assertNotIn("DOCX_RENDER", pending)

    def test_handwritten_verified_flags_and_pass_checks_do_not_prove_final_render(self):
        self.add_plot()
        self.build()
        p = self.manuscript()
        p["documents"]["status"] = "VERIFIED"
        for check in p["documents"]["artifact"]["checks"]:
            check.update(status="PASS", evidence={"claim": "All checks allegedly pass"})
        write_json(self.root / "project.json", p)
        report = self.module("qa").audit_project(self.root)
        self.assertEqual(self.statuses(report)["MANUSCRIPT_RENDER_EVIDENCE"], "UNVERIFIED")
        self.assertEqual(self.statuses(report)["MANUSCRIPT_FINAL_VERIFICATION"], "UNVERIFIED")

    def test_bundled_runtime_carries_license_notices_and_versioned_locks(self):
        self.add_plot()
        self.build()
        out = self.base / "licensed bundle"
        result = self.module("delivery").package_project(self.root, out)
        self.assertIn("MIT License", (out / "LICENSE").read_text(encoding="utf-8"))
        self.assertTrue((out / "THIRD_PARTY_NOTICES.md").is_file())
        self.assertTrue((out / "requirements-py311-lock.txt").is_file())
        self.assertTrue((out / "requirements-py312-lock.txt").is_file())
        self.assertIn("LICENSE", result["metadata"]["files"])

    def test_render_registry_rechecks_frozen_bytes_and_actual_full_page_coverage(self):
        from reportlab.pdfgen import canvas
        self.add_plot()
        p = state.load_project(self.root)
        p["profile"]["dpi"] = 100
        write_json(self.root / "project.json", p)
        self.build()
        p = self.manuscript()
        pdf = self.root / "reviews/contract-fixture.pdf"
        document = canvas.Canvas(str(pdf), pagesize=(595, 842))
        document.drawString(30, 812, "Figure 1 - synthetic contract fixture")
        document.drawImage(str(self.root / p["figures"][0]["artifact"]["exports"]["png"]),
            30, 842 - 60 - 60 / 25.4 * 72, width=80 / 25.4 * 72, height=60 / 25.4 * 72)
        document.save()
        record = {"route": "docx", "source_export": "docx", "source_sha256": self.module("qa").file_hash(self.root / p["documents"]["artifact"]["exports"]["docx"]),
            "rendered_pdf": "reviews/contract-fixture.pdf", "rendered_sha256": self.module("qa").file_hash(pdf), "reviewer": "agent",
            "renderer": "synthetic evidence-contract fixture; does not claim actual Word rendering", "reviewed_pages": [1],
            "checks": {key: "Synthetic contract page inspected, no production layout claim" for key in ("readability", "panel_order", "references", "physical_size")},
            "captions_review": {"F001": "Synthetic n=2 and SD caption metadata checked for this contract fixture"}}
        record_path = self.root / "reviews/contract-record.json"
        write_json(record_path, record)
        p = self.module("verification").verify_manuscript(self.root, record_path, "Evidence contract test only; actual Word layout remains separately required")
        report = self.module("qa").audit_project(self.root)
        self.assertEqual(self.statuses(report)["MANUSCRIPT_RENDER_EVIDENCE"], "PASS")
        self.assertFalse(report["completion"]["manuscript"])
        entry = p["documents"]["artifact"]["verification_records"][-1]
        saved = self.root / entry["path"]
        changed = json.loads(saved.read_text(encoding="utf-8"))
        changed["reviewed_pages"] = []
        write_json(saved, changed)
        entry["sha256"] = self.module("qa").file_hash(saved)
        p["documents"]["artifact"]["protected_files"][entry["path"]] = entry["sha256"]
        write_json(self.root / "project.json", p)
        report = self.module("qa").audit_project(self.root)
        self.assertEqual(self.statuses(report)["MANUSCRIPT_RENDER_EVIDENCE"], "UNVERIFIED")

    def test_provenance_source_hash_failure_is_reported_and_blocks_completion(self):
        self.add_plot()
        p = state.load_project(self.root)
        p["materials"] = [{"id": "M001", "path": "inputs/data.csv", "sha256": "0" * 64}]
        write_json(self.root / "project.json", p)
        self.build()
        report = self.module("qa").audit_project(self.root)
        self.assertEqual(self.statuses(report)["PROVENANCE_SOURCES"], "FAIL")
        self.assertFalse(report["completion"]["figures"])

    def test_actual_cross_figure_color_conflict_is_reported(self):
        (self.root / "inputs/data.csv").write_text("unit,group,value\nU1,A,2\nU2,A,4\nU3,B,3\nU4,B,5\n", encoding="utf-8")
        self.add_plot("F001")
        self.add_plot("F002")
        p = state.load_project(self.root)
        p["figures"][0]["order"] = ["A", "B"]
        p["figures"][1]["order"] = ["B", "A"]
        write_json(self.root / "project.json", p)
        self.build()
        report = self.module("qa").audit_project(self.root)
        self.assertEqual(self.statuses(report)["CROSS_FIGURE_COLORS"], "FAIL")
        self.assertFalse(report["completion"]["figures"])

    def test_restricted_claim_evidence_excludes_figure_even_when_renderer_input_is_public(self):
        self.add_plot("F001")
        self.add_plot("F002")
        (self.root / "inputs/private-note.txt").write_text("PRIVATE_SUBJECT claim interpretation", encoding="utf-8")
        p = state.load_project(self.root)
        p["materials"] = [{"id": "M001", "path": "inputs/data.csv", "shareable": True},
                          {"id": "M002", "path": "inputs/private-note.txt", "restricted": True}]
        p["claims"] = [{"id": "C002", "text": "Private interpretation", "material_ids": ["M002"], "figure_ids": ["F002"]}]
        write_json(self.root / "project.json", p)
        self.build()
        result = self.module("delivery").package_project(self.root, self.base / "claim-privacy", "share")
        self.assertEqual(result["metadata"]["excluded_figures"], ["F002"])


if __name__ == "__main__":
    unittest.main()

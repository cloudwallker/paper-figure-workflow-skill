"""Synthetic local images exercise AI request persistence, never a model API."""
from __future__ import annotations

import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "paper-figure-workflow" / "scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    ai = importlib.import_module("paperfigure.ai")
    external = importlib.import_module("paperfigure.external")
except ModuleNotFoundError as exc:
    if exc.name not in {"paperfigure.ai", "paperfigure.external"}:
        raise
    ai = external = None

from paperfigure import project
from paperfigure.io import file_hash


class AITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="paperfigure AI ")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "paper"
        project.init_project(self.root, "合成测试论文")
        project.add_figure(self.root, {"id": "AI01", "type": "ai", "purpose": "conceptual", "width_mm": 40, "dpi": 96,
                                      "annotations": [{"id": "label", "text": "示意", "x_mm": 2, "y_mm": 5}]})

    def module(self):
        self.assertIsNotNone(ai, "AI implementation is not available yet")
        return ai

    def image(self, name="synthetic.png", color="#336699"):
        from PIL import Image
        path = Path(self.tmp.name) / name
        Image.new("RGB", (120, 60), color).save(path)
        return path

    def request(self, **kwargs):
        return self.module().prepare_request(self.root, "AI01", "画一张概念机制示意插画", True, **kwargs)

    def test_missing_host_capability_is_persistently_blocked(self):
        request = self.module().prepare_request(self.root, "AI01", "概念插画", False)
        self.assertEqual(request["status"], "BLOCKED")
        self.assertIn("图像生成", request["reason"])
        path = self.root / request["request_path"]
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["status"], "BLOCKED")
        self.assertEqual((path.parent / "prompt.txt").read_text(encoding="utf-8"), "概念插画")

    def test_prepared_request_is_a_host_task_with_no_claimed_api_execution(self):
        request = self.request()
        self.assertEqual(request["status"], "PENDING")
        self.assertEqual(request["round"], 1)
        self.assertEqual(request["provider"], "native")
        self.assertEqual(request["host_task"]["tool"], "image_gen.imagegen")
        self.assertFalse(request["api_executed"])
        self.assertTrue(request["request_id"])

    def test_pending_resume_preserves_identity_and_round_without_duplicate_task(self):
        first = self.request()
        self.module().mark_dispatched(self.root, "AI01", "synthetic-dispatch-checkpoint")
        resumed = self.request()
        self.assertEqual(resumed["request_id"], first["request_id"])
        self.assertEqual(resumed["round"], 1)
        self.assertEqual(resumed["phase"], "dispatched")
        self.assertFalse(resumed["should_dispatch"])

    def test_provider_cannot_be_switched_during_a_request_or_retry(self):
        self.request()
        with self.assertRaisesRegex(ValueError, "provider|提供方"):
            self.request(provider="other")
        with self.assertRaisesRegex(ValueError, "provider|提供方"):
            self.module().retry_request(self.root, "AI01", "synthetic failure", provider="other")

    def test_retry_needs_evidence_and_stops_at_recorded_round_budget(self):
        self.request(max_rounds=2)
        with self.assertRaisesRegex(ValueError, "evidence|依据"):
            self.module().retry_request(self.root, "AI01", "")
        second = self.module().retry_request(self.root, "AI01", "synthetic generation failed")
        self.assertEqual(second["round"], 2)
        stopped = self.module().retry_request(self.root, "AI01", "synthetic second generation failed")
        self.assertEqual(stopped["status"], "BLOCKED")
        self.assertEqual(stopped["round"], 2)
        self.assertEqual(len(stopped["failed_rounds"]), 2)

    def test_experimental_evidence_generation_route_is_rejected(self):
        project.revise(self.root, "AI01", {"purpose": "experimental_evidence"}, "合成禁用路线测试")
        with self.assertRaisesRegex(ValueError, "证据|实验|evidence"):
            self.request()
        project.add_figure(self.root, {"id": "IMG1", "type": "image", "input": "inputs/missing.png"})
        with self.assertRaisesRegex(ValueError, "ai|AI|实验|证据"):
            self.module().prepare_request(self.root, "IMG1", "改实验图片", True)

    def test_accept_copies_hashes_and_invalidates_existing_revision_without_generating(self):
        request = self.request()
        original = self.image()
        checksum = file_hash(original)
        accepted = self.module().accept_result(self.root, "AI01", original, "合成图片，仅验证导入流程")
        spec = next(f for f in project.load_project(self.root)["figures"] if f["id"] == "AI01")
        self.assertEqual(accepted["status"], "ACCEPTED")
        self.assertEqual(spec["accepted_image"]["sha256"], checksum)
        self.assertTrue((self.root / spec["accepted_image"]["path"]).is_file())
        self.assertEqual(file_hash(original), checksum)
        self.assertEqual(spec["status"], "STALE")
        self.assertEqual(spec["accepted_image"]["request_id"], request["request_id"])
        self.assertTrue(spec["revision_log"])

    def test_accept_requires_nonempty_review_evidence_and_readable_raster(self):
        self.request()
        with self.assertRaisesRegex(ValueError, "evidence|依据"):
            self.module().accept_result(self.root, "AI01", self.image(), "")
        invalid = Path(self.tmp.name) / "invalid.png"
        invalid.write_text("not a bitmap", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.module().accept_result(self.root, "AI01", invalid, "合成无效输入")

    def test_accepted_raster_render_has_live_overlay_and_rejects_changed_hash(self):
        self.request()
        self.module().accept_result(self.root, "AI01", self.image(), "合成导入测试")
        spec = next(f for f in project.load_project(self.root)["figures"] if f["id"] == "AI01")
        artifact = self.module().render_accepted(spec, self.root, self.root / "build" / "AI01" / "test", {"font_family": "Microsoft YaHei"})
        self.assertEqual(artifact["kind"], "ai")
        self.assertEqual(artifact["metadata"]["accepted_sha256"], spec["accepted_image"]["sha256"])
        self.assertTrue(artifact["editable"]["raster_content"])
        self.assertIn("text", artifact["editable"])
        science = next(check for check in artifact["checks"] if check["code"] == "ai_scientific_review")
        self.assertEqual(science["status"], "UNVERIFIED")
        (self.root / spec["accepted_image"]["path"]).write_bytes(self.image("changed.png", "#aa3300").read_bytes())
        with self.assertRaisesRegex(ValueError, "hash|哈希|SHA"):
            self.module().render_accepted(spec, self.root, self.root / "build" / "changed")

    def test_accept_same_result_is_idempotent_and_old_accepted_file_survives(self):
        self.request()
        first_image = self.image()
        self.module().accept_result(self.root, "AI01", first_image, "合成接受一")
        before = project.load_project(self.root)["figures"][0]
        self.module().accept_result(self.root, "AI01", first_image, "合成接受一")
        self.assertEqual(len(project.load_project(self.root)["figures"][0]["revision_log"]), len(before["revision_log"]))
        self.module().prepare_request(self.root, "AI01", "返修概念插画配色", True)
        self.module().accept_result(self.root, "AI01", self.image("second.png", "#aa3300"), "合成接受二")
        after = project.load_project(self.root)["figures"][0]
        self.assertNotEqual(after["accepted_image"]["sha256"], before["accepted_image"]["sha256"])
        self.assertTrue((self.root / before["accepted_image"]["path"]).is_file())

    def test_external_svg_preserves_source_and_does_not_claim_scientific_pass(self):
        self.module()
        path = self.root / "inputs" / "external.svg"
        path.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40mm" height="20mm" viewBox="0 0 40 20"><text x="3" y="10">External</text></svg>', encoding="utf-8")
        checksum = file_hash(path)
        artifact = external.render_external({"id": "EXT1", "type": "external", "input": "inputs/external.svg", "dpi": 96,
                                             "provenance": {"source": "synthetic fixture", "license": "test only", "evidence": "constructed locally"}},
                                            self.root, self.root / "build" / "external")
        self.assertEqual(artifact["kind"], "external")
        self.assertEqual(file_hash(path), checksum)
        self.assertTrue(artifact["editable"]["text"])
        science = next(check for check in artifact["checks"] if check["code"] == "external_scientific_review")
        self.assertEqual(science["status"], "UNVERIFIED")
        self.assertEqual(artifact["metadata"]["source_sha256"], checksum)

    def test_external_active_svg_and_path_escape_are_rejected(self):
        self.module()
        path = self.root / "inputs" / "active.svg"
        path.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40mm" height="20mm"><script>invalid</script></svg>', encoding="utf-8")
        with self.assertRaises(ValueError):
            external.render_external({"id": "EXT1", "type": "external", "input": "inputs/active.svg"}, self.root, self.root / "build" / "active")
        with self.assertRaises(ValueError):
            external.render_external({"id": "EXT1", "type": "external", "input": "../escape.png"}, self.root, self.root / "build" / "escape")

    def test_missing_acceptance_hash_cannot_be_used_for_ai_rebuild(self):
        path = self.root / "inputs" / "unreviewed.png"
        path.write_bytes(self.image().read_bytes())
        with self.assertRaisesRegex(ValueError, "SHA|hash|哈希"):
            self.module().render_accepted({"id": "AI01", "type": "ai", "purpose": "conceptual",
                                          "accepted_image": {"path": "inputs/unreviewed.png"}},
                                         self.root, self.root / "build" / "unreviewed")

    def test_external_provider_recovers_only_with_an_explicit_tool(self):
        first = self.module().prepare_request(self.root, "AI01", "概念插画", False, provider="configured")
        still_blocked = self.module().prepare_request(self.root, "AI01", "概念插画", True, provider="configured")
        self.assertEqual(still_blocked["status"], "BLOCKED")
        available = self.module().prepare_request(self.root, "AI01", "概念插画",
                                                 {"available": True, "tool": "configured.imagegen"}, provider="configured")
        self.assertEqual(available["request_id"], first["request_id"])
        self.assertEqual(available["status"], "PENDING")
        self.assertEqual(available["host_task"]["tool"], "configured.imagegen")
        self.assertEqual(available["capability"]["tool"], "configured.imagegen")
        self.assertTrue(available["should_dispatch"])

    def test_host_tool_identity_cannot_change_while_request_is_pending(self):
        self.module().prepare_request(self.root, "AI01", "概念插画", {"available": True, "tool": "one.imagegen"}, provider="configured")
        with self.assertRaisesRegex(ValueError, "tool|工具"):
            self.module().prepare_request(self.root, "AI01", "概念插画", {"available": True, "tool": "two.imagegen"}, provider="configured")

    def test_blank_structured_review_evidence_is_rejected(self):
        self.request()
        for evidence in ({"review": None}, {"review": []}, {"review": {"text": " "}}):
            with self.subTest(evidence=evidence), self.assertRaisesRegex(ValueError, "evidence|依据"):
                self.module().accept_result(self.root, "AI01", self.image(), evidence)

    def test_tampered_persistent_request_cannot_write_another_request_history(self):
        request = self.request()
        path = self.root / request["request_path"]
        value = json.loads(path.read_text(encoding="utf-8"))
        value["request_id"] = "../../escape"
        value["status"] = "CANCELLED"
        path.write_text(json.dumps(value), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "request|请求"):
            self.request()
        self.assertFalse((self.root / "requests" / "escape.json").exists())

    def test_cancelled_request_cannot_be_dispatched_accepted_or_retried(self):
        self.request()
        self.module().cancel_request(self.root, "AI01", "用户终止合成请求测试")
        for operation in (
            lambda: self.module().mark_dispatched(self.root, "AI01", "合成调用检查点"),
            lambda: self.module().retry_request(self.root, "AI01", "合成失败"),
            lambda: self.module().accept_result(self.root, "AI01", self.image(), "合成接受"),
        ):
            with self.assertRaises(ValueError):
                operation()

    def test_external_svg_local_image_resources_are_frozen_and_hash_recorded(self):
        raster = self.root / "inputs" / "image.png"
        raster.write_bytes(self.image().read_bytes())
        svg = self.root / "inputs" / "linked.svg"
        svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40mm" height="20mm"><image href="image.png" x="0" y="0" width="40" height="20"/><text x="2" y="5">label</text></svg>', encoding="utf-8")
        original = file_hash(svg)
        artifact = external.render_external({"id": "EXT1", "type": "external", "input": "inputs/linked.svg", "dpi": 96,
                                             "resources": [{"href": "image.png", "path": "inputs/image.png"}],
                                             "provenance": {"source": "constructed synthetic SVG"}},
                                            self.root, self.root / "build" / "linked")
        self.assertEqual(file_hash(svg), original)
        frozen = Path(artifact["exports"]["svg"]).read_text(encoding="utf-8")
        self.assertIn("data:image/png;base64,", frozen)
        self.assertNotIn('href="image.png"', frozen)
        resource = artifact["metadata"]["local_resources"][0]
        self.assertEqual(resource["sha256"], file_hash(raster))
        self.assertIn("inputs/image.png", [item["path"] for item in artifact["inputs"]])
        self.assertTrue((self.root / "build" / "linked" / "source" / "resources" / "image.png").exists())

    def test_external_svg_rejects_remote_css_active_events_and_entity_references(self):
        variants = [
            '<rect onload="fetch(\'https://invalid.local\')"/>',
            '<style>@import url("https://invalid.local/style.css");</style>',
            '<rect style="fill:url(https://invalid.local/pattern.svg#p)"/>',
            '<image href="data:text/html;base64,PGh0bWw+"/>',
            '<image href="data:image/svg+xml;base64,PHN2Zz48c2NyaXB0Lz48L3N2Zz4="/>',
            '<animate href="#shape" attributeName="href" to="https://invalid.local/image.png"/>',
        ]
        for index, content in enumerate(variants):
            path = self.root / "inputs" / f"unsafe{index}.svg"
            path.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40mm" height="20mm">' + content + '</svg>', encoding="utf-8")
            with self.subTest(content=content), self.assertRaises(ValueError):
                external.render_external({"id": "EXT1", "type": "external", "input": f"inputs/unsafe{index}.svg"},
                                         self.root, self.root / "build" / f"unsafe{index}")

    def test_external_resources_must_be_declared_local_rasters_and_cannot_escape(self):
        svg = self.root / "inputs" / "linked.svg"
        svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40mm" height="20mm"><image href="image.png"/></svg>', encoding="utf-8")
        for resources in ([], [{"href": "image.png", "path": "../escape.png"}],
                          [{"href": "https://invalid.local/x.png", "path": "inputs/image.png"}]):
            with self.subTest(resources=resources), self.assertRaises(ValueError):
                external.render_external({"id": "EXT1", "type": "external", "input": "inputs/linked.svg", "resources": resources},
                                         self.root, self.root / "build" / "invalid-resource")

    def test_resource_bytes_and_provenance_hash_cannot_diverge_during_import(self):
        raster = self.root / "inputs" / "image.png"
        raster.write_bytes(self.image().read_bytes())
        replacement = self.image("new.png", "#880011").read_bytes()
        svg = self.root / "inputs" / "linked.svg"
        svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40mm" height="20mm"><image href="image.png" width="40" height="20"/></svg>', encoding="utf-8")
        actual_read = Path.read_bytes
        def changing_input(path):
            content = actual_read(path)
            if path.resolve() == raster.resolve():
                raster.write_bytes(replacement)
            return content
        with mock.patch.object(Path, "read_bytes", changing_input), self.assertRaisesRegex(ValueError, "changed|变化"):
            external.render_external({"id": "EXT1", "type": "external", "input": "inputs/linked.svg", "dpi": 96,
                                      "resources": [{"href": "image.png", "path": "inputs/image.png"}]},
                                     self.root, self.root / "build" / "changed-resource")


if __name__ == "__main__":
    unittest.main()

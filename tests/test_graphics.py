"""Object, image provenance, and mixed-composition behavior contracts."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "paper-figure-workflow" / "scripts"
sys.path.insert(0, str(SCRIPTS))


class GraphicWorkflowTests(unittest.TestCase):
    def test_nested_svg_viewports_have_measured_dpi_but_rotation_remains_unknown(self):
        import base64
        import io
        from lxml import etree
        from paperfigure.composition import _raster_layers
        pixels = io.BytesIO()
        Image.new("RGB", (800, 400), "gray").save(pixels, format="PNG")
        href = "data:image/png;base64," + base64.b64encode(pixels.getvalue()).decode("ascii")
        xml = f'<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="50mm" viewBox="0 0 100 50"><svg x="0" y="0" width="100" height="50" viewBox="0 0 50 25"><image width="50" height="25" href="{href}"/></svg></svg>'
        root = etree.fromstring(xml.encode())
        measured = _raster_layers(root, [0, 0, 100, 50], 100, 50)[0]
        self.assertEqual(measured["resolution_status"], "PASS")
        self.assertAlmostEqual(measured["effective_dpi"][0], 203.2, places=2)
        root[0].set("transform", "rotate(15)")
        unknown = _raster_layers(root, [0, 0, 100, 50], 100, 50)[0]
        self.assertEqual(unknown["resolution_status"], "UNVERIFIED")
        self.assertIsNone(unknown["effective_dpi"])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="paperfigure 中文 ")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.input_dir = self.root / "原始 图片"
        self.input_dir.mkdir()

    def diagram_spec(self):
        return {
            "id": "F001", "width_mm": 120, "height_mm": 55,
            "nodes": [
                {"id": "treatment", "label": "Treatment", "x": 10, "y": 15, "width": 35, "height": 15},
                {"id": "response", "label": "Response", "x": 75, "y": 15, "width": 35, "height": 15},
            ],
            "edges": [{"id": "effect", "source": "treatment", "target": "response", "relation": "inhibits", "label": "inhibition"}],
            "forbidden_edges": [{"source": "response", "target": "treatment"}],
        }

    def test_diagram_retains_live_objects_direction_and_drawio_ids(self):
        from paperfigure.graphics import render_diagram
        result = render_diagram(self.diagram_spec(), self.root, self.root / "diagram")
        svg = ET.parse(result["exports"]["svg"]).getroot()
        self.assertEqual(svg.attrib["width"], "120mm")
        elements = {element.attrib.get("id"): element for element in svg.iter()}
        self.assertIn("treatment", elements)
        self.assertIn("response", elements)
        self.assertIn("effect", elements)
        self.assertEqual(elements["effect"].attrib["data-source"], "treatment")
        self.assertEqual(elements["effect"].attrib["data-target"], "response")
        self.assertEqual(elements["effect"].attrib["data-relation"], "inhibits")
        self.assertIn("Treatment", [node.text for node in svg.iter("{http://www.w3.org/2000/svg}text")])
        self.assertEqual(len(list(svg.iter("{http://www.w3.org/2000/svg}image"))), 0)
        cells = {cell.attrib["id"]: cell for cell in ET.parse(result["exports"]["drawio"]).iter("mxCell")}
        self.assertEqual(cells["effect"].attrib["source"], "treatment")
        self.assertEqual(cells["effect"].attrib["target"], "response")
        self.assertEqual(cells["treatment"].attrib["value"], "Treatment")
        self.assertEqual(result["editable"]["text"], "live")
        self.assertTrue(Path(result["exports"]["pdf"]).exists())
        self.assertTrue(Path(result["exports"]["png"]).exists())

    def test_diagram_rejects_forbidden_and_dangling_relationships(self):
        from paperfigure.graphics import render_diagram
        forbidden = self.diagram_spec()
        forbidden["edges"].append({"id": "wrong", "source": "response", "target": "treatment"})
        with self.assertRaises(ValueError):
            render_diagram(forbidden, self.root, self.root / "forbidden")
        dangling = self.diagram_spec()
        dangling["edges"][0]["target"] = "absent"
        with self.assertRaises(ValueError):
            render_diagram(dangling, self.root, self.root / "dangling")

    def test_inhibition_bar_does_not_hide_under_target_node_outline(self):
        from paperfigure.graphics import render_diagram
        result = render_diagram(self.diagram_spec(), self.root, self.root / "inhibition")
        edge = next(node for node in ET.parse(result["exports"]["svg"]).iter() if node.attrib.get("id") == "effect")
        endpoint_x = float(edge.attrib["d"].split()[-2])
        self.assertLess(endpoint_x, 74.5, "Inhibition T-bar must remain visibly outside the target node at x=75mm")

    def test_image_preserves_original_and_separate_calibrated_overlay(self):
        from paperfigure.images import standardize_image
        original = self.input_dir / "field.png"
        Image.new("RGB", (200, 100), color=(40, 80, 120)).save(original)
        before = hashlib.sha256(original.read_bytes()).hexdigest()
        spec = {
            "id": "F005", "input": "原始 图片/field.png", "width_mm": 80,
            "crop": [20, 10, 180, 90], "batch_id": "batch-1",
            "batch_policy": {"crop": [20, 10, 180, 90], "window": None},
            "calibration": {"units_per_pixel": 0.5, "unit": "um", "source": "microscope calibration 2026-01"},
            "scale_bar": {"length": 20, "unit": "um"},
            "annotations": [{"id": "roi", "text": "ROI", "x_mm": 5, "y_mm": 8}],
        }
        result = standardize_image(spec, self.root, self.root / "image")
        self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(), before)
        self.assertEqual(result["metadata"]["original_sha256"], before)
        self.assertEqual(result["metadata"]["display_pixels"], [160, 80])
        self.assertEqual(result["metadata"]["scale_bar"]["length_pixels"], 40)
        overlay = ET.parse(result["exports"]["overlay_svg"]).getroot()
        self.assertEqual(len(list(overlay.iter("{http://www.w3.org/2000/svg}image"))), 0)
        self.assertIn("ROI", [node.text for node in overlay.iter("{http://www.w3.org/2000/svg}text")])
        embedded = next(ET.parse(result["exports"]["svg"]).iter("{http://www.w3.org/2000/svg}image"))
        self.assertTrue(embedded.attrib["href"].startswith("data:image/png;base64,"))

    def test_unknown_scale_and_inconsistent_batch_are_rejected(self):
        from paperfigure.images import standardize_image
        Image.new("L", (100, 50), 100).save(self.input_dir / "field.png")
        with self.assertRaises(ValueError):
            standardize_image({"id": "F1", "input": "原始 图片/field.png", "scale_bar": {"length": 10, "unit": "um"}}, self.root, self.root / "unknown")
        with self.assertRaises(ValueError):
            standardize_image({"id": "F1", "input": "原始 图片/field.png", "crop": [0, 0, 50, 50], "batch_id": "same", "batch_policy": {"crop": [0, 0, 80, 50], "window": None}}, self.root, self.root / "batch")

    def test_native_16bit_requires_window_and_records_display_transform(self):
        from paperfigure.images import standardize_image
        original = self.input_dir / "native.tiff"
        image = Image.new("I;16", (2, 2))
        image.putdata([0, 1000, 2000, 4000])
        image.save(original)
        with self.assertRaises(ValueError):
            standardize_image({"id": "F16", "input": "原始 图片/native.tiff"}, self.root, self.root / "no-window")
        result = standardize_image({"id": "F16", "input": "原始 图片/native.tiff", "window": [0, 2000]}, self.root, self.root / "window")
        with Image.open(result["exports"]["display_png"]) as displayed:
            self.assertEqual([displayed.getpixel(point) for point in [(0, 0), (1, 0), (0, 1), (1, 1)]], [0, 128, 255, 255])
        self.assertEqual(result["metadata"]["window"], [0, 2000])
        self.assertEqual(result["metadata"]["original_mode"], "I;16")

    def test_composition_keeps_vectors_embeddings_and_final_resolution(self):
        from paperfigure.graphics import render_diagram
        from paperfigure.images import standardize_image
        from paperfigure.composition import compose_figure
        diagram = render_diagram(self.diagram_spec(), self.root, self.root / "diagram")
        Image.new("RGB", (300, 150), color="navy").save(self.input_dir / "field.png")
        image = standardize_image({"id": "IMG", "input": "原始 图片/field.png", "width_mm": 50}, self.root, self.root / "image")
        spec = {"id": "MIX", "width_mm": 160, "height_mm": 70, "dpi": 300,
                "panels": [
                    {"id": "method", "label": "A", "figure_id": "F001", "x_mm": 2, "y_mm": 12, "width_mm": 100, "height_mm": 46},
                    {"id": "field", "label": "B", "figure_id": "IMG", "x_mm": 106, "y_mm": 12, "width_mm": 50, "height_mm": 25},
                ]}
        result = compose_figure(spec, self.root, self.root / "mix", artifacts={"F001": diagram, "IMG": image})
        svg = ET.parse(result["exports"]["svg"]).getroot()
        self.assertEqual(svg.attrib["width"], "160mm")
        live = [node.text for node in svg.iter("{http://www.w3.org/2000/svg}text")]
        self.assertIn("Treatment", live)
        self.assertIn("A", live)
        self.assertIn("B", live)
        self.assertEqual(len(list(svg.iter("{http://www.w3.org/2000/svg}image"))), 1)
        self.assertAlmostEqual(result["metadata"]["panels"][1]["raster_layers"][0]["effective_dpi"][0], 152.4, places=2)
        with Image.open(result["exports"]["png"]) as preview:
            self.assertAlmostEqual(preview.width / 300 * 25.4, 160, delta=0.15)
        layout = json.loads(Path(result["exports"]["layout"]).read_text(encoding="utf-8"))
        self.assertEqual([panel["id"] for panel in layout["panels"]], ["method", "field"])
        moved = self.root / "moved source"
        shutil.copytree(self.root / "mix", moved)
        svg_text = (moved / "MIX.svg").read_text(encoding="utf-8")
        self.assertNotIn(str(self.root), svg_text)
        self.assertNotIn("file:", svg_text)
        from paperfigure.io import export_svg
        rebuilt = export_svg(moved / "MIX.svg", moved / "rebuilt", 160, 300)
        with Image.open(rebuilt["png"]) as preview:
            self.assertAlmostEqual(preview.width / 300 * 25.4, 160, delta=0.15)

    def test_composition_rejects_source_escape_and_overlapping_panels(self):
        from paperfigure.composition import compose_figure
        with self.assertRaises(ValueError):
            compose_figure({"id": "BAD", "width_mm": 100, "height_mm": 50, "panels": [{"id": "p", "input": "../escape.svg", "x_mm": 0, "y_mm": 0, "width_mm": 10, "height_mm": 10}]}, self.root, self.root / "bad")
        source = self.input_dir / "vector.svg"
        source.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10mm" height="10mm" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>', encoding="utf-8")
        with self.assertRaises(ValueError):
            compose_figure({"id": "BAD", "width_mm": 100, "height_mm": 50, "panels": [{"id": "a", "input": "原始 图片/vector.svg", "x_mm": 0, "y_mm": 0, "width_mm": 30, "height_mm": 30}, {"id": "b", "input": "原始 图片/vector.svg", "x_mm": 15, "y_mm": 15, "width_mm": 30, "height_mm": 30}]}, self.root, self.root / "overlap")

    def test_image_rejects_export_filename_that_would_overwrite_original(self):
        from paperfigure.images import standardize_image
        out_dir = self.root / "same output"
        out_dir.mkdir()
        original = out_dir / "F005.png"
        Image.new("L", (100, 50), 100).save(original)
        before = original.read_bytes()
        with self.assertRaisesRegex(ValueError, "overwrite"):
            standardize_image({"id": "F005", "input": "same output/F005.png"}, self.root, out_dir)
        self.assertEqual(original.read_bytes(), before)

    def test_diagram_rejects_ids_colliding_with_internal_layers(self):
        from paperfigure.graphics import render_diagram
        spec = self.diagram_spec()
        spec["nodes"][0]["id"] = "relationships"
        spec["edges"][0]["source"] = "relationships"
        spec["forbidden_edges"][0]["target"] = "relationships"
        with self.assertRaisesRegex(ValueError, "identifier|reserved"):
            render_diagram(spec, self.root, self.root / "collision")

    def test_composition_embeds_linked_image_and_rejects_external_resources(self):
        from paperfigure.composition import compose_figure
        Image.new("RGB", (40, 20), "orange").save(self.input_dir / "linked.png")
        source = self.input_dir / "linked.svg"
        source.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40mm" height="20mm" viewBox="0 0 40 20"><image width="40" height="20" href="linked.png"/><text x="2" y="5">live</text></svg>', encoding="utf-8")
        spec = {"id": "LINK", "width_mm": 50, "height_mm": 30, "panels": [{"id": "p", "input": "原始 图片/linked.svg", "x_mm": 1, "y_mm": 6, "width_mm": 40, "height_mm": 20}]}
        result = compose_figure(spec, self.root, self.root / "linked composition")
        image = next(ET.parse(result["exports"]["svg"]).iter("{http://www.w3.org/2000/svg}image"))
        self.assertTrue(image.attrib["href"].startswith("data:image/png;base64,"))
        self.assertEqual(len(result["inputs"]), 2)
        source.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40mm" height="20mm"><image width="40" height="20" href="https://example.org/image.png"/></svg>', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "project-relative"):
            compose_figure(spec, self.root, self.root / "external composition")

    def test_composition_rejects_dangling_svg_references(self):
        from paperfigure.composition import compose_figure
        source = self.input_dir / "dangling.svg"
        source.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10mm" height="10mm" viewBox="0 0 10 10"><use href="#missing"/></svg>', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "reference"):
            compose_figure({"id": "MISS", "width_mm": 20, "height_mm": 20, "panels": [{"id": "p", "input": "原始 图片/dangling.svg", "x_mm": 0, "y_mm": 5, "width_mm": 10, "height_mm": 10}]}, self.root, self.root / "missing ref")


if __name__ == "__main__":
    unittest.main()

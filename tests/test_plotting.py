"""Hand-checked statistical and portable artifact contracts for plotting."""

from __future__ import annotations

import csv
import importlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "paper-figure-workflow" / "scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    plotting = importlib.import_module("paperfigure.plotting")
except ModuleNotFoundError as exc:
    if exc.name not in {"paperfigure", "paperfigure.plotting"}:
        raise
    plotting = None


class PlottingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="paperfigure plots ")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.output = self.root / "output"

    def module(self):
        self.assertIsNotNone(plotting, "plotting implementation is not available yet")
        return plotting

    def test_semantic_palette_survives_reversed_group_order(self):
        self.table(self.basic_rows())
        theme = {'semantic_colors': {'A': '#112233', 'B': '#aabbcc'}}
        first = self.module().render_plot(self.spec(order=['A', 'B']), self.root, self.output, theme)
        second = self.module().render_plot(self.spec(order=['B', 'A']), self.root, self.root / 'reversed', theme)
        self.assertEqual(first['metadata']['render']['semantic_colors'], theme['semantic_colors'])
        self.assertEqual(second['metadata']['render']['semantic_colors'], theme['semantic_colors'])
        for result in (first, second):
            svg = Path(result['exports']['svg']).read_text(encoding='utf-8').lower()
            self.assertIn('#112233', svg)
            self.assertIn('#aabbcc', svg)

    def test_paired_line_endpoints_are_the_actual_individual_points(self):
        from unittest.mock import patch
        from matplotlib.axes import Axes
        self.table([['组别','数值','样本'],['before',1,'u1'],['after',3,'u1'],
                    ['before',2,'u2'],['after',4,'u2']])
        lines, collections = [], []
        old_plot, old_scatter = Axes.plot, Axes.scatter
        def plot(ax, *args, **kwargs):
            result = old_plot(ax, *args, **kwargs)
            lines.extend(result)
            return result
        def scatter(ax, *args, **kwargs):
            result = old_scatter(ax, *args, **kwargs)
            collections.append(result)
            return result
        with patch.object(Axes, 'plot', plot), patch.object(Axes, 'scatter', scatter):
            self.render(self.spec('paired', order=['before','after'], error={'type':'none'}))
        dots = {tuple(map(float, point)) for collection in collections for point in collection.get_offsets()}
        endpoints = {tuple(map(float, point)) for line in lines if len(line.get_xdata()) == 2
                     for point in zip(line.get_xdata(), line.get_ydata())}
        self.assertEqual(endpoints, dots)

    def table(self, rows, name="data.csv", delimiter=","):
        path = self.root / name
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle, delimiter=delimiter)
            writer.writerows(rows)
        return path

    def spec(self, plot_type="group", **extra):
        result = {
            "type": "plot", "plot_type": plot_type, "data": {"path": "data.csv"},
            "mapping": {"group": "组别", "value": "数值", "unit": "样本"},
            "aggregation": "mean", "error": {"type": "sd"},
            "width_mm": 100, "height_mm": 65, "dpi": 100,
        }
        result.update(extra)
        return result

    def render(self, spec):
        return self.module().render_plot(spec, self.root, self.output)

    def basic_rows(self):
        return [["组别", "数值", "样本"], ["A", 1, "a1"], ["A", 3, "a2"],
                ["B", -1, "b1"], ["B", -1, "b2"]]

    def test_profile_keeps_chinese_columns_missing_and_literal_na(self):
        path = self.table([["组别", "数值", "样本"], ["NA", 1, "001"], ["A", "", "002"]])
        profile = self.module().profile_table(path)
        self.assertEqual(profile["row_count"], 2)
        self.assertEqual(profile["column_names"], ["组别", "数值", "样本"])
        columns = {item["name"]: item for item in profile["columns"]}
        self.assertEqual(columns["数值"]["missing_count"], 1)
        self.assertEqual(columns["组别"]["missing_count"], 0)
        self.assertEqual(columns["样本"]["values"], ["001", "002"])

    def test_profile_tsv_and_named_xlsx_sheet(self):
        self.module()
        import openpyxl
        path = self.table([["x", "y"], [1, 2]], "data.tsv", "\t")
        self.assertEqual(plotting.profile_table(path)["row_count"], 1)
        book = openpyxl.Workbook()
        book.active.title = "ignored"
        sheet = book.create_sheet("实验数据")
        sheet.append(["组别", "数值", "样本"])
        sheet.append(["A", 4, "u1"])
        xlsx = self.root / "sample.xlsx"
        book.save(xlsx)
        self.assertEqual(plotting.profile_table(xlsx, "实验数据")["column_names"], ["组别", "数值", "样本"])
        self.assertEqual(plotting.profile_table(xlsx, 1)["row_count"], 1)

    def test_profile_rejects_duplicate_column_headers(self):
        path = self.table([["x", "x"], [1, 2]])
        with self.assertRaisesRegex(ValueError, "duplicate|重复"):
            self.module().profile_table(path)

    def test_uncalculated_xlsx_formula_cannot_be_mistaken_for_missing(self):
        self.module()
        import openpyxl
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.append(["组别", "数值", "样本"])
        sheet.append(["A", "=1+2", "u1"])
        sheet.append(["A", 4, "u2"])
        path = self.root / "formula.xlsx"
        book.save(path)
        with self.assertRaisesRegex(ValueError, "formula|公式|cached|缓存"):
            plotting.profile_table(path)
        with self.assertRaisesRegex(ValueError, "formula|公式|cached|缓存"):
            self.render(self.spec(data={"path": path.name}, missing_policy="drop", error={"type": "none"}))

    def test_cached_excel_formulas_are_recorded_for_author_review(self):
        self.module()
        import openpyxl
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.append(["组别", "数值", "样本"])
        sheet.append(["A", "=1+2", "u1"])
        sheet.append(["A", 5, "u2"])
        path = self.root / "cached.xlsx"
        book.save(path)
        with zipfile.ZipFile(path) as archive:
            contents = {name: archive.read(name) for name in archive.namelist()}
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        xml = ET.fromstring(contents["xl/worksheets/sheet1.xml"])
        cell = next(cell for cell in xml.iter(ns + "c") if cell.get("r") == "B2")
        cell.find(ns + "v").text = "3"
        contents["xl/worksheets/sheet1.xml"] = ET.tostring(xml)
        with zipfile.ZipFile(path, "w") as archive:
            for name, content in contents.items():
                archive.writestr(name, content)
        result = self.render(self.spec(data={"path": path.name}))
        self.assertEqual(result["metadata"]["summaries"][0]["estimate"], 4)
        self.assertEqual(result["metadata"]["source_formula_cells"], ["B2"])
        check = next(check for check in result["checks"] if check["code"] == "spreadsheet_formula_cache")
        self.assertEqual(check["status"], "UNVERIFIED")

    def test_group_mean_sd_records_independent_n_and_negative_results(self):
        self.table(self.basic_rows())
        result = self.render(self.spec())
        summaries = result["metadata"]["summaries"]
        self.assertEqual([item["n"] for item in summaries], [2, 2])
        self.assertEqual([item["estimate"] for item in summaries], [2, -1])
        self.assertAlmostEqual(summaries[0]["error"], math.sqrt(2))
        self.assertEqual(summaries[1]["error"], 0)
        self.assertEqual(result["metadata"]["mapping"]["unit"], "样本")
        self.assertFalse(any(item["code"] == "significance" for item in result["checks"]))

    def test_group_technical_rows_need_explicit_unit_aggregation(self):
        self.table([["组别", "数值", "样本"], ["A", 1, "a1"], ["A", 3, "a1"], ["A", 6, "a2"]])
        with self.assertRaisesRegex(ValueError, "unit_aggregation|独立"):
            self.render(self.spec())
        result = self.render(self.spec(unit_aggregation="mean"))
        item = result["metadata"]["summaries"][0]
        self.assertEqual(item["n"], 2)
        self.assertEqual(item["raw_count"], 3)
        self.assertEqual(item["unit_values"], [2, 6])
        self.assertEqual(item["estimate"], 4)

    def test_group_repeated_units_across_groups_are_not_independent(self):
        self.table([["组别", "数值", "样本"], ["A", 1, "s1"], ["B", 2, "s1"]])
        with self.assertRaisesRegex(ValueError, "paired|配对|independent"):
            self.render(self.spec())

    def test_group_requires_independent_unit_and_explicit_error_definition(self):
        self.table(self.basic_rows())
        spec = self.spec()
        spec["mapping"].pop("unit")
        with self.assertRaisesRegex(ValueError, "unit|独立"):
            self.render(spec)
        spec = self.spec()
        spec.pop("error")
        with self.assertRaisesRegex(ValueError, "error|误差"):
            self.render(spec)

    def test_mean_sem_and_student_t_ci_have_hand_checked_limits(self):
        self.table([["组别", "数值", "样本"], ["A", 1, "a1"], ["A", 3, "a2"], ["A", 5, "a3"]])
        sem = self.render(self.spec(error={"type": "sem"}))["metadata"]["summaries"][0]
        self.assertAlmostEqual(sem["error"], 1.1547005383792515)
        ci = self.render(self.spec(error={"type": "ci", "method": "t", "level": 0.95}))["metadata"]["summaries"][0]
        self.assertAlmostEqual(ci["lower"], -1.968275423439091, places=7)
        self.assertAlmostEqual(ci["upper"], 7.968275423439091, places=7)

    def test_median_bootstrap_ci_is_explicit_seeded_and_sem_rejected(self):
        self.table([["组别", "数值", "样本"], ["A", 1, "a1"], ["A", 3, "a2"], ["A", 9, "a3"]])
        error = {"type": "ci", "method": "bootstrap", "level": 0.95, "seed": 42, "n_resamples": 500}
        result = self.render(self.spec(aggregation="median", error=error))
        item = result["metadata"]["summaries"][0]
        self.assertEqual(item["estimate"], 3)
        self.assertEqual((item["lower"], item["upper"]), (1, 9))
        with self.assertRaisesRegex(ValueError, "mean|均值"):
            self.render(self.spec(aggregation="median", error={"type": "sem"}))

    def test_missing_values_are_rejected_until_drop_is_explicit_and_logged(self):
        self.table([["组别", "数值", "样本"], ["A", 1, "a1"], ["A", "", "a2"], ["A", 3, "a3"]])
        with self.assertRaisesRegex(ValueError, "missing|缺失"):
            self.render(self.spec())
        result = self.render(self.spec(missing_policy="drop"))
        self.assertEqual(result["metadata"]["summaries"][0]["n"], 2)
        self.assertEqual(result["metadata"]["excluded"][0]["row"], 3)
        self.assertEqual(result["metadata"]["excluded"][0]["columns"], ["数值"])

    def test_one_unit_cannot_have_sd_or_sem_but_can_show_no_error(self):
        self.table([["组别", "数值", "样本"], ["A", 1, "a1"]])
        with self.assertRaisesRegex(ValueError, "n|样本"):
            self.render(self.spec())
        result = self.render(self.spec(error={"type": "none"}))
        self.assertEqual(result["metadata"]["summaries"][0]["n"], 1)

    def test_paired_matches_units_independent_of_input_row_order(self):
        self.table([["组别", "数值", "样本"], ["before", 1, "s1"], ["after", 9, "s2"],
                    ["before", 4, "s2"], ["after", 3, "s1"]])
        result = self.render(self.spec("paired", order=["before", "after"], error={"type": "none"}))
        self.assertEqual(result["metadata"]["n"], 2)
        self.assertEqual(result["metadata"]["pairs"], [{"unit": "s1", "values": [1, 3]}, {"unit": "s2", "values": [4, 9]}])

    def test_paired_rejects_duplicate_or_unmatched_units(self):
        self.table([["组别", "数值", "样本"], ["before", 1, "s1"], ["before", 2, "s1"], ["after", 3, "s1"]])
        with self.assertRaisesRegex(ValueError, "duplicate|重复"):
            self.render(self.spec("paired", error={"type": "none"}))
        self.table([["组别", "数值", "样本"], ["before", 1, "s1"], ["after", 3, "s1"], ["before", 4, "s2"]])
        with self.assertRaisesRegex(ValueError, "unmatched|配对|匹配"):
            self.render(self.spec("paired", error={"type": "none"}))
        result = self.render(self.spec("paired", error={"type": "none"}, pair_policy="complete_cases"))
        self.assertEqual(result["metadata"]["n"], 1)
        self.assertEqual(result["metadata"]["excluded_units"], ["s2"])

    def test_scatter_retains_all_numeric_coordinates_and_unit_n(self):
        self.table([["x", "y", "subject"], [3, -1, "u1"], [1, 0, "u1"], [2, 4, "u2"]])
        result = self.render(self.spec("scatter", mapping={"x": "x", "y": "y", "unit": "subject"}))
        self.assertEqual(result["metadata"]["n"], 2)
        self.assertEqual(result["metadata"]["observation_count"], 3)
        self.assertEqual([p["x"] for p in result["metadata"]["points"]], [3, 1, 2])

    def test_line_requires_explicit_ordering_and_keeps_series(self):
        self.table([["x", "y", "series"], [3, 1, "A"], [1, 4, "A"], [2, -2, "B"]])
        spec = self.spec("line", mapping={"x": "x", "y": "y", "series": "series"})
        with self.assertRaisesRegex(ValueError, "order|排序"):
            self.render(spec)
        result = self.render({**spec, "sort_x": True})
        self.assertEqual([p["x"] for p in result["metadata"]["points"]], [1, 3, 2])
        self.assertEqual(result["metadata"]["n"], None)

    def test_timecourse_counts_repeated_units_at_each_timepoint(self):
        self.table([["time", "value", "unit", "group"], [0, 1, "s1", "A"], [0, 3, "s2", "A"],
                    [1, 2, "s1", "A"], [1, 6, "s2", "A"]])
        result = self.render(self.spec("timecourse", mapping={"x": "time", "value": "value", "unit": "unit", "group": "group"}, sort_x=True))
        self.assertEqual([s["estimate"] for s in result["metadata"]["summaries"]], [2, 4])
        self.assertEqual([s["n"] for s in result["metadata"]["summaries"]], [2, 2])
        self.assertEqual(result["metadata"]["n"], 2)

    def test_heatmap_preserves_matrix_and_rejects_duplicate_cells(self):
        rows = [["row", "col", "value"], ["r1", "c1", 1], ["r1", "c2", -1], ["r2", "c1", 0], ["r2", "c2", 2]]
        self.table(rows)
        spec = self.spec("heatmap", mapping={"row": "row", "column": "col", "value": "value"})
        result = self.render(spec)
        self.assertEqual(result["metadata"]["matrix"], [[1, -1], [0, 2]])
        self.table(rows + [["r1", "c1", 7]])
        with self.assertRaisesRegex(ValueError, "duplicate|重复"):
            self.render(spec)

    def test_effect_intervals_use_supplied_numbers_without_significance_gate(self):
        self.table([["label", "effect", "low", "high"], ["negative", -0.2, -0.8, 0.4], ["zero", 0, -1, 1]])
        spec = self.spec("effects", mapping={"label": "label", "estimate": "effect", "lower": "low", "upper": "high"}, interval={"type": "ci", "level": 0.95, "source": "author analysis"})
        result = self.render(spec)
        self.assertEqual(result["metadata"]["effects"][0]["estimate"], -0.2)
        self.assertEqual(result["metadata"]["effects"][0]["upper"], 0.4)
        statuses = {item["code"]: item["status"] for item in result["checks"]}
        self.assertEqual(statuses["supplied_analysis"], "UNVERIFIED")

    def test_supplied_intervals_reject_invalid_bounds(self):
        self.table([["label", "effect", "low", "high"], ["invalid", 2, 3, 4]])
        with self.assertRaisesRegex(ValueError, "interval|区间"):
            self.render(self.spec("effects", mapping={"label": "label", "estimate": "effect", "lower": "low", "upper": "high"}, interval={"type": "ci", "level": 0.95, "source": "author"}))

    def test_non_numeric_values_are_not_silently_cleaned(self):
        self.table([["组别", "数值", "样本"], ["A", "not-a-number", "s1"]])
        with self.assertRaisesRegex(ValueError, "numeric|数值"):
            self.render(self.spec(missing_policy="drop"))

    def test_source_bundle_rebuilds_after_move_without_project_package(self):
        self.table(self.basic_rows())
        result = self.render(self.spec())
        self.assertEqual(set(result["exports"]).intersection({"png", "pdf", "svg"}), {"png", "pdf", "svg"})
        for name in ("png", "pdf", "svg"):
            path = Path(result["exports"][name])
            if not path.is_absolute():
                path = self.output / path
            self.assertTrue(path.is_file())
            self.assertGreater(path.stat().st_size, 100)
        moved = self.root / "clean moved source"
        shutil.copytree(self.output / "source", moved)
        self.table([["changed", "data"], [1, 9]])
        env = dict(os.environ, PYTHONPATH="")
        rerun = subprocess.run([sys.executable, str(moved / "plot.py"), "--output-dir", str(moved / "rerun")], cwd=moved, env=env, capture_output=True, text=True)
        self.assertEqual(rerun.returncode, 0, rerun.stderr)
        metadata = json.loads((moved / "rerun" / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual([s["estimate"] for s in metadata["summaries"]], [2, -1])

    def test_xlsx_source_rebuild_preserves_sheet_and_numeric_missing_tokens(self):
        self.module()
        import openpyxl
        book = openpyxl.Workbook()
        book.active.title = "ignored"
        sheet = book.create_sheet("实验数据")
        for row in [["组别", "数值", "样本"], ["A", 0, "u1"], ["A", 2, "u2"], ["A", 4, "u3"]]:
            sheet.append(row)
        path = self.root / "experiment.xlsx"
        book.save(path)
        result = self.render(self.spec(data={"path": path.name, "sheet": "实验数据"}, missing_policy="drop", missing_tokens=[0]))
        expected = result["metadata"]["summaries"][0]
        moved = self.root / "xlsx moved source"
        shutil.copytree(self.output / "source", moved)
        rerun = subprocess.run([sys.executable, str(moved / "plot.py"), "--output-dir", str(moved / "rerun")], cwd=moved,
                               env=dict(os.environ, PYTHONPATH=""), capture_output=True, text=True)
        self.assertEqual(rerun.returncode, 0, rerun.stderr)
        metadata = json.loads((moved / "rerun" / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata["summaries"][0]["n"], expected["n"])
        self.assertEqual(metadata["summaries"][0]["estimate"], expected["estimate"])
        self.assertEqual(metadata["excluded"], result["metadata"]["excluded"])

    def test_input_path_escape_and_output_equal_source_are_rejected(self):
        self.table(self.basic_rows())
        with self.assertRaises((ValueError, RuntimeError)):
            self.render(self.spec(data={"path": "../escape.csv"}))
        with self.assertRaises((ValueError, RuntimeError)):
            self.module().render_plot(self.spec(), self.root, self.root)

    def test_source_requirements_pin_only_used_dependencies(self):
        self.table(self.basic_rows())
        self.render(self.spec())
        requirements = (self.output / "source" / "requirements.txt").read_text(encoding="utf-8")
        self.assertRegex(requirements, r"matplotlib==[0-9]")
        self.assertRegex(requirements, r"numpy==[0-9]")
        self.assertNotIn("openpyxl", requirements)
        self.assertNotIn("scipy", requirements)

    def test_svg_text_and_export_dimensions_follow_explicit_theme(self):
        self.table(self.basic_rows())
        result = self.render(self.spec(labels={"x": "组别", "y": "数值"}))
        svg = ET.parse(result["exports"]["svg"]).getroot()
        self.assertTrue(list(svg.iter("{http://www.w3.org/2000/svg}text")))
        self.assertAlmostEqual(float(svg.get("width").removesuffix("pt")), 100 / 25.4 * 72, places=4)
        self.assertAlmostEqual(float(svg.get("height").removesuffix("pt")), 65 / 25.4 * 72, places=4)
        if sys.platform == "win32":
            from matplotlib import font_manager
            if "Microsoft YaHei" in {font.name for font in font_manager.fontManager.ttflist}:
                self.assertEqual(result["metadata"]["render"]["font_family"], "Microsoft YaHei")
        with self.assertRaisesRegex(ValueError, "font_family|font"):
            self.module().render_plot(self.spec(), self.root, self.output, theme={"font_family": "PaperFigure nonexistent font"})


if __name__ == "__main__":
    unittest.main()

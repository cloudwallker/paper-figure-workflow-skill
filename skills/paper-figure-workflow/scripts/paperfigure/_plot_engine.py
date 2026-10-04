"""Portable plotting runtime; deliberately independent of the project package.

Input identifiers and missing values are preserved. All numerical conventions are
explicit and the plotted values are exported as metadata for author review.
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
import statistics


PLOT_TYPES = {"group", "paired", "scatter", "line", "timecourse", "heatmap", "effects"}


def read_table(path: Path, sheet=0) -> dict:
    path = Path(path)
    suffix = path.suffix.lower()
    formula_cells = []
    if suffix in {".csv", ".tsv"}:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            records = list(csv.reader(handle, delimiter="\t" if suffix == ".tsv" else ","))
        sheet_name = None
    elif suffix == ".xlsx":
        import openpyxl
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            if isinstance(sheet, bool):
                raise ValueError("sheet must be a worksheet name or integer index")
            if isinstance(sheet, int):
                if sheet < 0 or sheet >= len(book.sheetnames):
                    raise ValueError("XLSX sheet index is out of range")
                worksheet = book[book.sheetnames[sheet]]
            else:
                if sheet not in book.sheetnames:
                    raise ValueError(f"XLSX worksheet not found: {sheet}")
                worksheet = book[sheet]
            sheet_name = worksheet.title
            records = list(worksheet.iter_rows(values_only=True))
        finally:
            book.close()
        formula_book = openpyxl.load_workbook(path, read_only=True, data_only=False)
        try:
            for row_number, formula_row in enumerate(formula_book[sheet_name].iter_rows(), start=1):
                for column_number, cell in enumerate(formula_row, start=1):
                    if cell.data_type == "f":
                        if records[row_number - 1][column_number - 1] is None:
                            raise ValueError(f"XLSX formula {cell.coordinate} has no cached value / 公式缺少计算缓存; recalculate and save in the spreadsheet application")
                        formula_cells.append(cell.coordinate)
        finally:
            formula_book.close()
    else:
        raise ValueError("Supported tables are CSV, TSV and XLSX")
    if not records:
        raise ValueError("Table is empty")
    headers = [str(value) if value is not None else "" for value in records[0]]
    if any(not value.strip() for value in headers):
        raise ValueError("Empty column headers are not allowed")
    if len(set(headers)) != len(headers):
        raise ValueError("duplicate column headers / 重复列名")
    rows = []
    for row_number, values in enumerate(records[1:], start=2):
        if len(values) != len(headers):
            raise ValueError(f"Row {row_number} has {len(values)} cells; expected {len(headers)}")
        rows.append({name: value for name, value in zip(headers, values)})
    return {"headers": headers, "rows": rows, "sheet": sheet_name, "formula_cells": formula_cells}


def is_missing(value, tokens=()) -> bool:
    return value is None or value == "" or (isinstance(value, float) and math.isnan(value)) or value in tokens


def numeric(value, column, row) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"Row {row}: column {column} must contain numeric / 数值 values") from None
    if not math.isfinite(result):
        raise ValueError(f"Row {row}: column {column} contains a non-finite numeric value")
    return result


def profile(path: Path, sheet=0) -> dict:
    table = read_table(path, sheet)
    columns = []
    for name in table["headers"]:
        values = [row[name] for row in table["rows"]]
        present = [value for value in values if not is_missing(value)]
        numeric_values = []
        for value in present:
            try:
                number = float(value)
                if math.isfinite(number):
                    numeric_values.append(number)
            except (ValueError, TypeError):
                pass
        columns.append({
            "name": name, "missing_count": len(values) - len(present),
            "nonmissing_count": len(present), "numeric_count": len(numeric_values),
            "dtype": "numeric" if present and len(numeric_values) == len(present) else "text",
            "unique_count": len({str(value) for value in present}),
            "values": present[:20],
            "min": min(numeric_values) if numeric_values else None,
            "max": max(numeric_values) if numeric_values else None,
        })
    return {"path": str(path), "sheet": table["sheet"], "row_count": len(table["rows"]),
            "column_names": table["headers"], "columns": columns,
            "formula_cells": table["formula_cells"],
            "cleaning": "none; empty cells only; literal NA strings are preserved"}


def write_snapshot(table: dict, path: Path) -> None:
    with Path(path).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(table["headers"])
        for row in table["rows"]:
            writer.writerow([row[name] for name in table["headers"]])


def _unique(values):
    return list(dict.fromkeys(values))


def _order(values, requested, label="order"):
    observed = _unique(values)
    if requested is None:
        return observed
    if len(requested) != len(set(requested)) or set(requested) != set(observed):
        raise ValueError(f"{label} must contain every observed category exactly once")
    return list(requested)


def _summary(group, values, units, raw_count, spec):
    aggregate = spec.get("aggregation")
    if aggregate not in {"mean", "median"}:
        raise ValueError("Explicit aggregation='mean' or 'median' is required")
    error = spec.get("error")
    if not isinstance(error, dict) or error.get("type") not in {"none", "sd", "sem", "ci"}:
        raise ValueError("Explicit error definition / 误差约定 is required")
    n = len(values)
    if not n:
        raise ValueError("No independent units remain")
    estimate = statistics.mean(values) if aggregate == "mean" else statistics.median(values)
    item = {"group": group, "n": n, "raw_count": raw_count, "units": units,
            "unit_values": values, "estimate": estimate, "aggregation": aggregate,
            "error_type": error["type"], "error": None, "lower": None, "upper": None}
    if error["type"] == "none":
        return item
    if n < 2:
        raise ValueError("n must be at least 2 for SD, SEM or a calculated CI / 样本不足")
    sd = statistics.stdev(values)
    item["sd"] = sd
    if error["type"] == "sd":
        item["error"] = sd
    elif error["type"] == "sem":
        if aggregate != "mean":
            raise ValueError("SEM is defined for the mean / 均值; median needs a different convention")
        item["error"] = sd / math.sqrt(n)
    else:
        level = error.get("level")
        if not isinstance(level, (int, float)) or not 0 < level < 1:
            raise ValueError("CI requires an explicit level between 0 and 1")
        method = error.get("method")
        if method == "t":
            if aggregate != "mean":
                raise ValueError("Student-t CI is defined for the mean / 均值")
            from scipy.stats import t
            radius = float(t.ppf((1 + level) / 2, n - 1)) * sd / math.sqrt(n)
            item.update(lower=estimate - radius, upper=estimate + radius, error=radius)
        elif method == "bootstrap":
            import numpy as np
            seed = error.get("seed")
            count = error.get("n_resamples")
            if not isinstance(seed, int) or isinstance(seed, bool) or not isinstance(count, int) or count < 100:
                raise ValueError("bootstrap CI requires integer seed and n_resamples >= 100")
            if count > 100000:
                raise ValueError("n_resamples exceeds the v1 limit of 100000")
            rng = np.random.default_rng(seed)
            values_array = np.asarray(values, dtype=float)
            statistics_array = np.empty(count)
            # Bounded memory even when there are many independent units.
            for start in range(0, count, 250):
                size = min(250, count - start)
                draws = rng.choice(values_array, size=(size, n), replace=True)
                function = np.mean if aggregate == "mean" else np.median
                statistics_array[start:start + size] = function(draws, axis=1)
            tail = (1 - level) * 50
            lower, upper = np.percentile(statistics_array, [tail, 100 - tail], method="linear")
            item.update(lower=float(lower), upper=float(upper), error=None,
                        bootstrap={"seed": seed, "n_resamples": count, "method": "percentile", "quantile": "linear"})
        else:
            raise ValueError("CI method must be explicitly 't' or 'bootstrap'")
        item.update(ci_level=level, ci_method=method)
    if item["lower"] is None:
        item.update(lower=estimate - item["error"], upper=estimate + item["error"])
    return item


def _unit_values(rows, spec):
    by_unit = {}
    for row in rows:
        by_unit.setdefault(row["unit"], []).append(row["value"])
    duplicates = any(len(values) > 1 for values in by_unit.values())
    method = spec.get("unit_aggregation")
    if duplicates and method not in {"mean", "median"}:
        raise ValueError("Repeated technical rows need explicit unit_aggregation before independent n is counted")
    if method is not None and method not in {"mean", "median"}:
        raise ValueError("unit_aggregation must be 'mean' or 'median'")
    values = []
    for observations in by_unit.values():
        if len(observations) == 1:
            values.append(observations[0])
        elif method == "mean":
            values.append(statistics.mean(observations))
        else:
            values.append(statistics.median(observations))
    return values, list(by_unit)


def prepare(spec: dict, table: dict) -> dict:
    plot_type = spec.get("plot_type", spec.get("kind"))
    if plot_type not in PLOT_TYPES:
        raise ValueError(f"Unsupported plot_type: {plot_type}")
    mapping = spec.get("mapping")
    if not isinstance(mapping, dict):
        raise ValueError("mapping must be provided")
    required = {
        "group": ["group", "value", "unit"], "paired": ["group", "value", "unit"],
        "scatter": ["x", "y"], "line": ["x", "y"],
        "timecourse": ["x", "value", "unit"], "heatmap": ["row", "column", "value"],
        "effects": ["label", "estimate", "lower", "upper"],
    }[plot_type]
    for role in required:
        if role not in mapping:
            raise ValueError(f"mapping.{role} is required; independent unit must be specified for summaries")
    for role, column in mapping.items():
        if column not in table["headers"]:
            raise ValueError(f"Column for mapping.{role} not found: {column}")
    policy = spec.get("missing_policy", "error")
    if policy not in {"error", "drop"}:
        raise ValueError("missing_policy must be 'error' or explicitly 'drop'")
    if spec.get("transforms"):
        raise ValueError("Transforms must be supplied as verified analysis data in v1; none are silently applied")
    tokens = spec.get("missing_tokens", [])
    numeric_roles = {"value", "x", "y", "estimate", "lower", "upper", "n"}
    rows, excluded = [], []
    for index, raw in enumerate(table["rows"], start=2):
        missing = [column for column in dict.fromkeys(mapping.values()) if is_missing(raw[column], tokens)]
        if missing:
            if policy == "error":
                raise ValueError(f"Row {index}: missing / 缺失 values in {', '.join(missing)}; choose missing_policy explicitly")
            excluded.append({"row": index, "columns": missing, "reason": "missing required mapped value"})
            continue
        row = {"source_row": index}
        for role, column in mapping.items():
            row[role] = numeric(raw[column], column, index) if role in numeric_roles else str(raw[column])
        rows.append(row)
    if not rows:
        raise ValueError("No observations remain")
    result = {"plot_type": plot_type, "mapping": dict(mapping), "row_count": len(table["rows"]),
              "observation_count": len(rows), "missing_policy": policy, "missing_tokens": tokens,
              "excluded": excluded, "n": None, "units": spec.get("units", {}),
              "source_formula_cells": table["formula_cells"],
              "analysis": {key: spec.get(key) for key in ("aggregation", "unit_aggregation", "error", "interval", "pair_policy")},
              "cleaning": "none beyond explicitly recorded missing_policy"}
    if plot_type == "group":
        groups = _order([row["group"] for row in rows], spec.get("order"))
        ownership = {}
        for row in rows:
            if row["unit"] in ownership and ownership[row["unit"]] != row["group"]:
                raise ValueError("Units repeat across groups: use paired/repeated-measure analysis, not independent groups")
            ownership[row["unit"]] = row["group"]
        summaries = []
        for group in groups:
            observations = [row for row in rows if row["group"] == group]
            values, units = _unit_values(observations, spec)
            summaries.append(_summary(group, values, units, len(observations), spec))
        result.update(summaries=summaries, order=groups, n=sum(item["n"] for item in summaries))
    elif plot_type == "paired":
        groups = _order([row["group"] for row in rows], spec.get("order"))
        if len(groups) != 2:
            raise ValueError("paired v1 requires exactly two groups / 配对")
        cells = {}
        for row in rows:
            key = (row["unit"], row["group"])
            if key in cells:
                raise ValueError("duplicate unit/group measurement / 配对单位重复")
            cells[key] = row["value"]
        units = _unique([row["unit"] for row in rows])
        unmatched = [unit for unit in units if any((unit, group) not in cells for group in groups)]
        pair_policy = spec.get("pair_policy", "error")
        if pair_policy not in {"error", "complete_cases"}:
            raise ValueError("pair_policy must be error or complete_cases")
        if unmatched and pair_policy != "complete_cases":
            raise ValueError(f"unmatched units / 配对不完整: {', '.join(unmatched)}")
        units = [unit for unit in units if unit not in unmatched]
        if not units:
            raise ValueError("No matched independent units remain")
        pairs = [{"unit": unit, "values": [cells[(unit, group)] for group in groups]} for unit in units]
        summaries = [_summary(group, [pair["values"][i] for pair in pairs], units, len(units), spec)
                     for i, group in enumerate(groups)]
        result.update(n=len(pairs), pairs=pairs, summaries=summaries, order=groups, excluded_units=unmatched,
                      excluded_pair_rows=[row["source_row"] for row in rows if row["unit"] in unmatched])
    elif plot_type in {"scatter", "line"}:
        series = _unique([row.get("series", row.get("group", "all")) for row in rows])
        if plot_type == "line" and not isinstance(spec.get("sort_x"), bool):
            raise ValueError("line ordering must be explicit: sort_x true or false / 排序")
        points = []
        for label in series:
            observations = [row for row in rows if row.get("series", row.get("group", "all")) == label]
            if plot_type == "line" and spec["sort_x"]:
                observations = sorted(observations, key=lambda row: row["x"])
            points.extend({**row, "series": label} for row in observations)
        result.update(points=points, series=series, n=len({row["unit"] for row in rows}) if "unit" in mapping else None,
                      sort_x=spec.get("sort_x") if plot_type == "line" else None)
    elif plot_type == "timecourse":
        if not isinstance(spec.get("sort_x"), bool):
            raise ValueError("timecourse ordering must be explicit: sort_x true or false")
        series = _unique([row.get("series", row.get("group", "all")) for row in rows])
        summaries = []
        for label in series:
            observations = [row for row in rows if row.get("series", row.get("group", "all")) == label]
            times = _unique([row["x"] for row in observations])
            if spec["sort_x"]:
                times.sort()
            for time in times:
                at_time = [row for row in observations if row["x"] == time]
                values, units = _unit_values(at_time, spec)
                item = _summary(label, values, units, len(at_time), spec)
                item.update(x=time, series=label)
                summaries.append(item)
        result.update(summaries=summaries, series=series, n=len({row["unit"] for row in rows}),
                      repeated_measure_design="timepoints share units; no independence test or longitudinal model was inferred")
    elif plot_type == "heatmap":
        row_order = _order([row["row"] for row in rows], spec.get("row_order"), "row_order")
        column_order = _order([row["column"] for row in rows], spec.get("column_order"), "column_order")
        cells = {}
        for row in rows:
            key = (row["row"], row["column"])
            if key in cells:
                raise ValueError("duplicate heatmap cell / 重复矩阵单元格")
            cells[key] = row["value"]
        missing_cells = [[row, col] for row in row_order for col in column_order if (row, col) not in cells]
        if missing_cells and spec.get("matrix_missing_policy") != "mask":
            raise ValueError("Missing matrix cells require explicit matrix_missing_policy='mask'")
        result.update(matrix=[[cells.get((row, col)) for col in column_order] for row in row_order],
                      row_order=row_order, column_order=column_order, masked_cells=missing_cells)
    else:
        interval = spec.get("interval")
        if not isinstance(interval, dict) or not interval.get("type") or not interval.get("source"):
            raise ValueError("Supplied interval needs an explicit type and source / 区间依据")
        if interval["type"] == "ci" and not 0 < interval.get("level", 0) < 1:
            raise ValueError("Supplied confidence interval requires explicit level")
        for row in rows:
            if not row["lower"] <= row["estimate"] <= row["upper"]:
                raise ValueError("Supplied interval / 区间 must enclose its estimate with lower <= upper")
            if "n" in row and (row["n"] < 1 or not row["n"].is_integer()):
                raise ValueError("Supplied n must be a positive integer")
        result.update(effects=rows, interval=interval)
    return result


def _errorbars(summaries):
    if all(item["error_type"] == "none" for item in summaries):
        return None
    return [[max(0, item["estimate"] - item["lower"]) for item in summaries],
            [max(0, item["upper"] - item["estimate"]) for item in summaries]]


def draw(spec: dict, metadata: dict, out_dir: Path, theme=None) -> dict:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    import numpy as np
    theme = dict(theme or {})
    width = float(spec.get("width_mm", theme.get("width_mm", 120)))
    height = float(spec.get("height_mm", theme.get("height_mm", 80)))
    dpi = int(spec.get("dpi", theme.get("dpi", 300)))
    if not math.isfinite(width) or not math.isfinite(height) or width <= 0 or height <= 0 or dpi < 72:
        raise ValueError("Physical dimensions must be positive and dpi >= 72")
    installed = {font.name for font in font_manager.fontManager.ttflist}
    requested_font = theme.get("font_family")
    if requested_font:
        if requested_font not in installed:
            raise ValueError(f"Requested font_family is unavailable: {requested_font}")
        font = requested_font
    else:
        font = next((candidate for candidate in ("Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Arial Unicode MS", "DejaVu Sans") if candidate in installed), "DejaVu Sans")
    colors = theme.get("colors", ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00"])
    if not isinstance(colors, list) or not colors:
        colors = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00"]
    semantic = theme.get('semantic_colors', {})
    if not isinstance(semantic, dict):
        raise ValueError('semantic_colors must map a declared group/series name to a color')
    from matplotlib.colors import to_hex
    applied_colors = {}
    def color_for(name, index):
        color = to_hex(semantic.get(str(name), colors[index % len(colors)]))
        applied_colors[str(name)] = color
        return color
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    exports = {}
    rc = {"font.family": font, "font.size": theme.get("font_size", 9), "svg.fonttype": "none",
          "pdf.fonttype": 42, "axes.unicode_minus": False, "text.usetex": False,
          "axes.spines.top": False, "axes.spines.right": False}
    with plt.rc_context(rc):
        fig, ax = plt.subplots(figsize=(width / 25.4, height / 25.4), layout="constrained")
        try:
            kind = metadata["plot_type"]
            if kind in {"group", "paired"}:
                items = metadata["summaries"]
                x = list(range(len(items)))
                for index, item in enumerate(items):
                    color = color_for(metadata['order'][index], index)
                    ax.errorbar([index], [item['estimate']], yerr=_errorbars([item]), fmt='o', color=color, capsize=3)
                    # Deterministic offset reveals raw independent-unit values.
                    values = item["unit_values"]
                    offsets = np.linspace(-0.08, 0.08, len(values)) if len(values) > 1 else [0]
                    ax.scatter([index + offset for offset in offsets], values, s=14, color=color, alpha=0.7)
                if kind == "paired":
                    pair_offsets = np.linspace(-0.08, 0.08, len(metadata['pairs'])) if len(metadata['pairs']) > 1 else [0]
                    for offset, pair in zip(pair_offsets, metadata["pairs"]):
                        ax.plot([position + offset for position in x], pair["values"], color="#666666", alpha=0.45, linewidth=0.8)
                ax.set_xticks(x, metadata["order"])
            elif kind in {"scatter", "line"}:
                for index, series in enumerate(metadata["series"]):
                    points = [point for point in metadata["points"] if point["series"] == series]
                    function = ax.scatter if kind == "scatter" else ax.plot
                    function([p["x"] for p in points], [p["y"] for p in points], label=series, color=color_for(series, index))
                if len(metadata["series"]) > 1:
                    ax.legend()
            elif kind == "timecourse":
                for index, series in enumerate(metadata["series"]):
                    items = [item for item in metadata["summaries"] if item["series"] == series]
                    ax.errorbar([item["x"] for item in items], [item["estimate"] for item in items], yerr=_errorbars(items), fmt="o-", capsize=3, label=series, color=color_for(series, index))
                if len(metadata["series"]) > 1:
                    ax.legend()
            elif kind == "heatmap":
                matrix = np.asarray([[np.nan if value is None else value for value in row] for row in metadata["matrix"]], dtype=float)
                image = ax.imshow(np.ma.masked_invalid(matrix), aspect="auto", cmap=spec.get("cmap", "viridis"), vmin=spec.get("vmin"), vmax=spec.get("vmax"))
                ax.set_xticks(range(len(metadata["column_order"])), metadata["column_order"])
                ax.set_yticks(range(len(metadata["row_order"])), metadata["row_order"])
                fig.colorbar(image, ax=ax, label=spec.get("colorbar_label", ""))
            else:
                effects = metadata["effects"]
                y = list(range(len(effects)))
                xerror = [[item["estimate"] - item["lower"] for item in effects], [item["upper"] - item["estimate"] for item in effects]]
                ax.errorbar([item["estimate"] for item in effects], y, xerr=xerror, fmt="o", color=colors[0], capsize=3)
                ax.axvline(spec.get("reference_value", 0), color="#666666", linewidth=0.8, linestyle="--")
                ax.set_yticks(y, [item["label"] for item in effects])
                ax.invert_yaxis()
            labels = spec.get("labels", {})
            ax.set_xlabel(labels.get("x", spec.get("xlabel", "")))
            ax.set_ylabel(labels.get("y", spec.get("ylabel", "")))
            if spec.get("title"):
                ax.set_title(spec["title"])
            for limit in ("xlim", "ylim"):
                if limit in spec:
                    bounds = spec[limit]
                    if not isinstance(bounds, (list, tuple)) or len(bounds) != 2 or not all(math.isfinite(float(value)) for value in bounds):
                        raise ValueError(f"{limit} requires two finite bounds")
                    getattr(ax, f"set_{limit}")(bounds)
            for fmt in ("svg", "pdf", "png"):
                path = out_dir / f"plot.{fmt}"
                fig.savefig(path, format=fmt, dpi=dpi)
                if fmt == 'svg':
                    # Matplotlib emits this fixed declaration. Strip it from our
                    # generated document; consumers never need to load its DTD.
                    import re
                    svg = path.read_text(encoding='utf-8')
                    svg = re.sub(r'<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1\.1//EN"\s+"http://www\.w3\.org/Graphics/SVG/1\.1/DTD/svg11\.dtd">', '', svg, count=1)
                    if '<!DOCTYPE' in svg.upper() or '<!ENTITY' in svg.upper():
                        raise ValueError('Unexpected SVG declaration in generated plot')
                    path.write_text(svg, encoding='utf-8')
                exports[fmt] = str(path)
        finally:
            plt.close(fig)
    metadata["render"] = {"width_mm": width, "height_mm": height, "dpi": dpi, "font_family": font,
                          "svg_text": "live text", "pdf_font_embedding": "TrueType", "matplotlib_version": matplotlib.__version__,
                          "semantic_colors": applied_colors}
    (out_dir / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    return exports

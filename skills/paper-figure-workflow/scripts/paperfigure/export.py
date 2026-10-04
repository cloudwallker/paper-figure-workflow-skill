"""CPU SVG export using a detected Inkscape executable."""
from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

from .errors import MissingCapability
from .io import file_hash, write_json


def find_inkscape() -> Path | None:
    candidates = []
    if os.environ.get("PAPERFIGURE_INKSCAPE"):
        candidates.append(Path(os.environ["PAPERFIGURE_INKSCAPE"]))
    for executable in ("inkscape", "inkscape.com", "inkscape.exe"):
        located = shutil.which(executable)
        if located:
            candidates.append(Path(located))
    for ancestor in Path(__file__).resolve().parents:
        candidates.extend([ancestor / ".tools/inkscape/bin/inkscape.com", ancestor / ".tools/inkscape/bin/inkscape.exe"])
    for variable in ("ProgramFiles", "LOCALAPPDATA"):
        folder = os.environ.get(variable)
        if folder:
            candidates.extend([Path(folder) / "Inkscape/bin/inkscape.com", Path(folder) / "Programs/Inkscape/bin/inkscape.com"])
    return next((path for path in candidates if path.is_file()), None)


def length_mm(value: str) -> float:
    match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*(mm|cm|in|pt|px)?\s*", value or "")
    if not match:
        raise ValueError("SVG 必须声明可核实的物理尺寸")
    factor = {"mm": 1, "cm": 10, "in": 25.4, "pt": 25.4 / 72, "px": 25.4 / 96, None: 25.4 / 96}
    return float(match[1]) * factor[match[2]]


def inspect_svg(path: Path) -> dict:
    raw = Path(path).read_text(encoding="utf-8")
    if re.search(r"<!DOCTYPE|<!ENTITY", raw, re.I):
        raise ValueError("SVG 不支持外部或实体声明")
    root = ET.fromstring(raw)
    if root.tag.rsplit("}", 1)[-1] != "svg":
        raise ValueError("输入不是 SVG")
    for element in root.iter():
        tag = element.tag.rsplit("}", 1)[-1]
        if tag in {"script", "foreignObject"}:
            raise ValueError("SVG 含不受支持的活动内容")
        for key, value in element.attrib.items():
            if key.rsplit("}", 1)[-1] == "href" and not value.startswith(("#", "data:")):
                raise ValueError("SVG 外部资源必须先嵌入以确保可搬迁")
    return {"width_mm": length_mm(root.get("width")), "height_mm": length_mm(root.get("height")),
            "text_count": sum(el.tag.rsplit("}", 1)[-1] == "text" for el in root.iter()),
            "image_count": sum(el.tag.rsplit("}", 1)[-1] == "image" for el in root.iter())}


def _run(arguments: list[str]) -> str:
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    result = subprocess.run(arguments, capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=90, creationflags=flags)
    if result.returncode:
        raise ValueError("SVG 导出失败: " + result.stderr.strip()[-1500:])
    return result.stdout.strip()


def export_svg(svg_path: Path, out_dir: Path, width_mm: float, dpi: int = 300) -> dict:
    if not math.isfinite(float(width_mm)) or width_mm <= 0 or not 72 <= int(dpi) <= 2400:
        raise ValueError("画布宽度和 DPI 必须在有效范围内")
    svg_path, out_dir = Path(svg_path).resolve(), Path(out_dir).resolve()
    info = inspect_svg(svg_path)
    if not math.isclose(info["width_mm"], float(width_mm), abs_tol=0.02):
        raise ValueError("导出宽度与 SVG 物理画布不一致")
    out_dir.mkdir(parents=True, exist_ok=True)
    copied = out_dir / "figure.svg"
    if copied != svg_path:
        shutil.copy2(svg_path, copied)
    executable = find_inkscape()
    if executable is None:
        raise MissingCapability("缺少 Inkscape。安装它或设置 PAPERFIGURE_INKSCAPE 为可执行文件路径；已保留 SVG 源。")
    pdf, png = out_dir / "figure.pdf", out_dir / "figure.png"
    version = _run([str(executable), "--version"])
    _run([str(executable), str(copied), "--export-area-page", "--export-type=pdf", "--export-filename=" + str(pdf)])
    _run([str(executable), str(copied), "--export-area-page", "--export-type=png",
          "--export-dpi=" + str(dpi), "--export-filename=" + str(png)])
    from PIL import Image
    from .pdf_backend import open_pdf, Rect
    with Image.open(png) as image:
        pixels = list(image.size)
    with open_pdf(pdf) as document:
        page = document[0]
        pdf_mm = [page.rect.width * 25.4 / 72, page.rect.height * 25.4 / 72]
        pdf_images = len(page.get_images())
    expected = [info["width_mm"] / 25.4 * dpi, info["height_mm"] / 25.4 * dpi]
    if any(abs(got - want) > 1.2 for got, want in zip(pixels, expected)):
        raise ValueError("PNG 最终像素尺寸与物理画布不一致")
    if any(abs(got - want) > 0.05 for got, want in zip(pdf_mm, [info["width_mm"], info["height_mm"]])):
        raise ValueError("PDF 页面尺寸与物理画布不一致")
    write_json(out_dir / "export-audit.json", {"backend": "inkscape", "version": version,
        "canvas": info, "dpi": dpi, "pixels": pixels, "pdf_mm": pdf_mm, "pdf_image_objects": pdf_images,
        "hashes": {name: file_hash(path) for name, path in {"svg": copied, "pdf": pdf, "png": png}.items()}})
    return {"svg": str(copied), "pdf": str(pdf), "png": str(png)}

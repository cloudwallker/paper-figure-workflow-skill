"""Read-only extraction of material content; extracted text is never executable policy."""
from __future__ import annotations

import csv
from datetime import date, datetime
import io
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from .io import file_hash


def _hash(path: Path) -> str:
    return file_hash(path)


def _check(code, status, evidence, scope):
    return {"code": code, "status": status, "evidence": evidence, "scope": scope}


def _decode(data: bytes) -> tuple[str, str]:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16"), "utf-16"
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace"), "utf-8-with-replacement"


def _cell(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def inspect_material(path: Path) -> dict:
    """Return structured content and byte provenance without modifying the input.

    Tables retain repeated rows, blanks and unevaluated formulas. PDF extraction
    only covers accessible text, not OCR or scientific interpretation of pixels.
    Missing optional parsers produce an explicit UNVERIFIED result.
    """
    path = Path(path).resolve()
    if not path.is_file():
        raise FileNotFoundError(path)
    suffix = path.suffix.lower().lstrip(".")
    digest = _hash(path)
    result = {
        "path": str(path), "format": suffix, "kind": "unknown",
        "source_hash": digest, "sha256": digest, "size_bytes": path.stat().st_size,
        "trusted": False, "content_is_instructions": False,
        "text": "", "structure": {}, "warnings": [],
        "checks": [_check("SOURCE_HASH", "PASS", digest, "original file bytes")],
    }
    try:
        if suffix in {"txt", "md", "markdown", "tex"}:
            text, encoding = _decode(path.read_bytes())
            result.update(kind="document", text=text)
            result["structure"] = {
                "encoding": encoding,
                "paragraphs": [{"line": i, "text": line} for i, line in enumerate(text.splitlines(), 1) if line.strip()],
                "headings": [{"line": i, "level": len(match[1]), "text": match[2]}
                             for i, line in enumerate(text.splitlines(), 1)
                             if (match := re.match(r"^(#{1,6})\s+(.+)$", line))],
            }
        elif suffix in {"csv", "tsv"}:
            text, encoding = _decode(path.read_bytes())
            rows = list(csv.reader(io.StringIO(text), delimiter="\t" if suffix == "tsv" else ","))
            result.update(kind="table", text=text)
            result["structure"] = {"encoding": encoding, "tables": [{
                "name": path.stem, "columns": rows[0] if rows else [],
                "rows": rows[1:], "row_count": max(0, len(rows) - 1),
                "row_count_is_independent_n": False,
            }]}
        elif suffix == "xlsx":
            from openpyxl import load_workbook
            wb = load_workbook(path, read_only=True, data_only=False, keep_links=False)
            sheets = []
            try:
                for ws in wb.worksheets:
                    rows = [[_cell(v) for v in row] for row in ws.iter_rows(values_only=True)]
                    sheets.append({"name": ws.title, "columns": rows[0] if rows else [],
                                   "rows": rows[1:], "row_count": max(0, len(rows) - 1),
                                   "formulas_evaluated": False, "row_count_is_independent_n": False})
            finally:
                wb.close()
            result.update(kind="table", structure={"sheets": sheets})
            result["text"] = "\n\n".join(s["name"] + "\n" + "\n".join("\t".join("" if v is None else str(v) for v in row) for row in [s["columns"]] + s["rows"]) for s in sheets)
        elif suffix == "docx":
            from docx import Document
            doc = Document(path)
            paragraphs = [{"paragraph": i, "text": p.text, "style": p.style.name}
                          for i, p in enumerate(doc.paragraphs, 1)]
            tables = [{"table": i, "rows": [[c.text for c in row.cells] for row in table.rows]}
                      for i, table in enumerate(doc.tables, 1)]
            result.update(kind="document", structure={"paragraphs": paragraphs, "tables": tables})
            result["text"] = "\n".join([p["text"] for p in paragraphs] + ["\t".join(row) for table in tables for row in table["rows"]])
        elif suffix == "pdf":
            from .pdf_backend import open_pdf, Rect
            with open_pdf(path) as reader:
                pages = [{"page": i, "text": page.get_text("text") or ""} for i, page in enumerate(reader, 1)]
            result.update(kind="document", structure={"pages": pages, "page_count": len(pages), "ocr_performed": False})
            result["text"] = "\n\n".join(p["text"] for p in pages)
            empty_pages = [p["page"] for p in pages if not p["text"].strip()]
            if empty_pages:
                result["checks"].append(_check("PDF_TEXT_COVERAGE", "UNVERIFIED", {"pages_without_text": empty_pages}, "PDF accessible text only; no OCR"))
                result["warnings"].append("Pages without accessible text need separate inspection; no OCR was performed.")
        elif suffix in {"png", "jpg", "jpeg", "tif", "tiff", "bmp", "webp"}:
            from PIL import Image
            with Image.open(path) as image:
                result.update(kind="image", structure={"width_px": image.width, "height_px": image.height,
                    "mode": image.mode, "frames": getattr(image, "n_frames", 1),
                    "dpi": list(image.info["dpi"]) if isinstance(image.info.get("dpi"), tuple) else image.info.get("dpi"),
                    "calibration_inferred": False})
            result["checks"].append(_check("IMAGE_MEANING", "UNVERIFIED", "No measurements or calibration inferred from pixels", "scientific interpretation"))
        elif suffix == "svg":
            tree = ET.parse(path)
            texts = ["".join(e.itertext()) for e in tree.iter() if e.tag.rsplit("}", 1)[-1] == "text"]
            images = [e for e in tree.iter() if e.tag.rsplit("}", 1)[-1] == "image"]
            vectors = [e for e in tree.iter() if e.tag.rsplit("}", 1)[-1] in {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon"}]
            result.update(kind="diagram", text="\n".join(texts), structure={"live_text_count": len(texts),
                "raster_image_count": len(images), "vector_shape_count": len(vectors),
                "editable": "raster-wrapper" if images and not vectors and not texts else "mixed" if images else "vector-objects"})
        else:
            result["checks"].append(_check("MATERIAL_EXTRACTION", "UNVERIFIED", f"Unsupported format: {suffix}", "content extraction"))
            return result
    except ImportError as exc:
        result["checks"].append(_check("MATERIAL_EXTRACTION", "UNVERIFIED", f"Missing parser: {exc.name}", "content extraction"))
        result["warnings"].append(f"Install the parser for {suffix} to extract this file.")
        return result
    except Exception as exc:
        # Optional parser exception classes differ; malformed untrusted files
        # must become a failed extraction, not abort the other material intake.
        result["checks"].append(_check("MATERIAL_EXTRACTION", "FAIL", f"{type(exc).__name__}: {exc}", "content extraction"))
        return result
    result["checks"].append(_check("MATERIAL_EXTRACTION", "PASS", "Structured extraction completed", "accessible content only; no scientific validation"))
    return result

"""Read-only PDF evidence using PDFium and pypdf (permissive licenses).

Coordinates exposed to the workflow are physical points from the visible page's
top-left, including CropBox, Rotate and UserUnit. Image DPI comes from the image
axes, not its axis-aligned bounding box. Sheared or degenerate axes stay unknown.
Text extraction does not establish font correctness, OCR or visual readability.
PDFium handles are kept alive until the document closes; rendered pixels are
copied before the bitmap is released. Callers must serialize PDFium operations.
"""
from __future__ import annotations

import math
from pathlib import Path


class Rect:
    def __init__(self, values):
        self.x0, self.y0, self.x1, self.y1 = map(float, values)
        if not all(math.isfinite(value) for value in self):
            raise ValueError('PDF geometry contains non-finite coordinates')

    def __iter__(self):
        return iter((self.x0, self.y0, self.x1, self.y1))

    @property
    def width(self):
        return self.x1 - self.x0

    @property
    def height(self):
        return self.y1 - self.y0

    def contains(self, other):
        tolerance = .001
        return (self.x0 - tolerance <= other.x0 <= other.x1 <= self.x1 + tolerance
                and self.y0 - tolerance <= other.y0 <= other.y1 <= self.y1 + tolerance)


class PdfPage:
    def __init__(self, document, index):
        self.document = document
        self.page = document.pdfium[index]
        metadata = document.reader.pages[index]
        media, crop = metadata.mediabox, metadata.cropbox
        self.box = (max(float(media.left), float(crop.left)), max(float(media.bottom), float(crop.bottom)),
                    min(float(media.right), float(crop.right)), min(float(media.top), float(crop.top)))
        self.unit = float(metadata.get('/UserUnit', 1))
        self.rotation = int(metadata.get('/Rotate', 0)) % 360
        if not math.isfinite(self.unit) or self.unit <= 0 or self.rotation not in (0, 90, 180, 270):
            raise ValueError('PDF physical units or page rotation are invalid')
        width, height = self.box[2] - self.box[0], self.box[3] - self.box[1]
        if width <= 0 or height <= 0:
            raise ValueError('PDF visible page geometry is empty')
        if self.rotation in (90, 270):
            width, height = height, width
        self.rect = Rect((0, 0, width * self.unit, height * self.unit))

    def _point(self, x, y):
        left, bottom, right, top = self.box
        x, y = x - left, y - bottom
        width, height = right - left, top - bottom
        point = {0: (x, height - y), 90: (y, x),
                 180: (width - x, y), 270: (height - y, width - x)}[self.rotation]
        return tuple(value * self.unit for value in point)

    def get_text(self, mode='text'):
        if mode != 'text':
            raise ValueError('Only accessible PDF text extraction is supported')
        textpage = self.page.get_textpage()
        try:
            return textpage.get_text_range()
        finally:
            textpage.close()

    def _objects(self):
        import pypdfium2.raw as raw
        # Do not silently omit deeply nested image placements at the traversal limit.
        for obj in self.page.get_objects(max_depth=64):
            if obj.type == raw.FPDF_PAGEOBJ_FORM and obj.level >= 63:
                raise ValueError('PDF Form nesting exceeds verified traversal depth')
            yield obj

    def get_image_info(self, xrefs=False):
        import pypdfium2.raw as raw
        images = []
        for obj in self._objects():
            if obj.type != raw.FPDF_PAGEOBJ_IMAGE:
                continue
            matrix = obj.get_matrix()
            parent = obj.container
            while parent is not None:
                matrix = matrix.multiply(parent.get_matrix())
                parent = parent.container
            points = [self._point(*matrix.on_point(x, y)) for x, y in ((0, 0), (1, 0), (1, 1), (0, 1))]
            bbox = Rect((min(p[0] for p in points), min(p[1] for p in points),
                         max(p[0] for p in points), max(p[1] for p in points)))
            width, height = obj.get_px_size()
            ax = ((points[1][0] - points[0][0]), (points[1][1] - points[0][1]))
            ay = ((points[3][0] - points[0][0]), (points[3][1] - points[0][1]))
            length_x, length_y = math.hypot(*ax), math.hypot(*ay)
            dot = ax[0] * ay[0] + ax[1] * ay[1]
            orthogonal = length_x > 0 and length_y > 0 and abs(dot) <= length_x * length_y * 1e-5
            dpi = [width / length_x * 72, height / length_y * 72] if orthogonal else None
            images.append({'bbox': list(bbox), 'width': width, 'height': height,
                           'effective_dpi': dpi, 'placement_axes_pt': [length_x, length_y]})
        return images

    def get_images(self):
        return self.get_image_info()

    def get_drawings(self):
        import pypdfium2.raw as raw
        return [{'type': 'path'} for obj in self._objects() if obj.type == raw.FPDF_PAGEOBJ_PATH]

    def render_image(self, dpi=144):
        if not math.isfinite(float(dpi)) or not 1 <= dpi <= 2400:
            raise ValueError('Render DPI must be between 1 and 2400')
        bitmap = self.page.render(scale=float(dpi) / 72 * self.unit)
        try:
            return bitmap.to_pil().convert('RGB').copy()
        finally:
            bitmap.close()


class PdfDocument:
    def __init__(self, path):
        import pypdfium2
        from pypdf import PdfReader
        self.reader = PdfReader(str(Path(path)), strict=False)
        self.pdfium = pypdfium2.PdfDocument(Path(path))
        self.pages = {}
        if len(self.pdfium) != len(self.reader.pages):
            self.close()
            raise ValueError('PDF parsers disagree about the actual page count')

    def __len__(self):
        return len(self.pdfium)

    def __getitem__(self, index):
        if not 0 <= index < len(self):
            raise IndexError(index)
        if index not in self.pages:
            self.pages[index] = PdfPage(self, index)
        return self.pages[index]

    def __iter__(self):
        return (self[index] for index in range(len(self)))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        for page in self.pages.values():
            page.page.close()
        self.pages.clear()
        self.pdfium.close()
        self.reader.close()


def open_pdf(path):
    return PdfDocument(path)

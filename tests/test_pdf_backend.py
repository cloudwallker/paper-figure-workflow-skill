"""Independent PDF fixtures protect the workflow's measured evidence contract."""
import importlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/paper-figure-workflow/scripts'))


class PdfBackendTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        try:
            self.backend = importlib.import_module('paperfigure.pdf_backend')
        except ImportError as exc:
            self.fail(f'Permissively licensed PDF evidence backend is unavailable: {exc}')

    def fixture(self, name='fixture.pdf', nested=False, shear=False):
        path = self.root / name
        pdf = canvas.Canvas(str(path), pagesize=(300, 200))
        pdf.drawString(20, 180, 'Figure 1 - accessible text')
        pdf.line(10, 10, 290, 10)
        image = ImageReader(Image.new('RGB', (600, 300), 'steelblue'))
        if nested:
            pdf.beginForm('image-form', 0, 0, 100, 100)
            pdf.drawImage(image, 0, 0, width=72, height=36)
            pdf.endForm()
            pdf.saveState()
            pdf.translate(20, 98)
            pdf.scale(2, 2)
            pdf.doForm('image-form')
            pdf.restoreState()
        elif shear:
            pdf.saveState()
            pdf.transform(1, 0, .5, 1, 0, 0)
            pdf.drawImage(image, 20, 98, width=144, height=72)
            pdf.restoreState()
        else:
            pdf.drawImage(image, 20, 98, width=144, height=72)
        pdf.showPage()
        pdf.showPage()
        pdf.save()
        return path

    def test_accessible_text_and_blank_page_keep_page_locators(self):
        from paperfigure.intake import inspect_material
        with self.backend.open_pdf(self.fixture()) as document:
            self.assertEqual(len(document), 2)
            self.assertIn('Figure 1', document[0].get_text())
            self.assertEqual(document[1].get_text().strip(), '')
            self.assertEqual((document[0].rect.width, document[0].rect.height), (300, 200))
        result = inspect_material(self.root / 'fixture.pdf')
        coverage = next(c for c in result['checks'] if c['code'] == 'PDF_TEXT_COVERAGE')
        self.assertEqual(coverage['status'], 'UNVERIFIED')
        self.assertEqual(coverage['evidence']['pages_without_text'], [2])

    def test_real_image_pixels_and_nested_placement_preserve_effective_dpi(self):
        for nested in (False, True):
            with self.subTest(nested=nested), self.backend.open_pdf(self.fixture(nested=nested)) as document:
                images = document[0].get_image_info()
                self.assertEqual(len(images), 1)
                image = images[0]
                self.assertEqual((image['width'], image['height']), (600, 300))
                for actual, expected in zip(image['bbox'], (20, 30, 164, 102)):
                    self.assertAlmostEqual(actual, expected, delta=.001)
                self.assertEqual(image['effective_dpi'], [300, 300])

    def test_sheared_image_resolution_is_unknown_instead_of_passing(self):
        with self.backend.open_pdf(self.fixture(shear=True)) as document:
            self.assertIsNone(document[0].get_image_info()[0]['effective_dpi'])

    def test_pdf_audit_does_not_replace_unknown_dpi_with_bbox_ratio(self):
        from pypdf import PdfReader, PdfWriter
        from paperfigure.qa import audit_exports
        source = self.fixture(shear=True)
        writer = PdfWriter()
        writer.add_page(PdfReader(source).pages[0])
        pdf = self.root / 'single-page.pdf'
        writer.write(pdf)
        audit = audit_exports(self.root, {'id': 'F001', 'artifact': {'exports': {'pdf': 'single-page.pdf'}}}, {'dpi': 100})
        check = next(c for c in audit['checks'] if c['code'] == 'EXPORT_RASTER_DPI_F001')
        self.assertEqual(check['status'], 'UNVERIFIED')

    def test_crop_rotate_and_userunit_are_measured_in_physical_points(self):
        from pypdf import PdfReader, PdfWriter
        from pypdf.generic import FloatObject, NameObject, RectangleObject
        writer = PdfWriter()
        page = writer.add_page(PdfReader(self.fixture()).pages[0])
        page.cropbox = RectangleObject((10, 20, 250, 180))
        page.rotate(90)
        page[NameObject('/UserUnit')] = FloatObject(2)
        path = self.root / 'transformed.pdf'
        writer.write(path)
        with self.backend.open_pdf(path) as document:
            page = document[0]
            self.assertEqual((page.rect.width, page.rect.height), (320, 480))
            image = page.get_image_info()[0]
            for actual, expected in zip(image['bbox'], (156, 20, 300, 308)):
                self.assertAlmostEqual(actual, expected, delta=.001)
            self.assertEqual(image['effective_dpi'], [150, 150])
            self.assertTrue(page.rect.contains(self.backend.Rect(image['bbox'])))
            self.assertEqual(page.render_image(dpi=72).size, (320, 480))

    def test_raster_content_does_not_count_as_vector_paths(self):
        with self.backend.open_pdf(self.fixture()) as document:
            self.assertEqual(len(document[0].get_drawings()), 1)
            self.assertEqual(len(document[1].get_drawings()), 0)

    def test_render_uses_actual_canvas_and_copies_pixels_before_closing(self):
        with self.backend.open_pdf(self.fixture()) as document:
            image = document[0].render_image(dpi=144)
        self.assertEqual(image.size, (600, 400))
        self.assertNotEqual(image.getpixel((50, 80)), (255, 255, 255))
        buffer = io.BytesIO()
        image.save(buffer, format='PNG')
        self.assertGreater(len(buffer.getvalue()), 100)


if __name__ == '__main__':
    unittest.main()

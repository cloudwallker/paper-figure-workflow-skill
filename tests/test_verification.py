import importlib
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/paper-figure-workflow/scripts'))
from paperfigure import project
from paperfigure.cli import manuscript
from paperfigure.io import file_hash, write_json
try:
    api = importlib.import_module('paperfigure.verification')
except ImportError:
    api = None


class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(api, '最终稿件证据导入模块尚不存在')
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        project.init_project(self.root, '合成文稿验证')
        project.add_figure(self.root, {'id': 'F001', 'type': 'plot', 'plot_type': 'scatter',
            'data': {'path': 'inputs/data.csv'}, 'mapping': {'x': 'x', 'y': 'y'},
            'width_mm': 80, 'height_mm': 40, 'caption': '测试图注，非实际科学结果'})
        (self.root / 'inputs/data.csv').write_text('x,y\n1,2\n2,3\n', encoding='utf-8')
        project.build_project(self.root)
        p = manuscript(self.root)
        self.source = p['documents']['artifact']['exports']['docx']
        from reportlab.pdfgen import canvas
        pdf = self.root / 'reviews/fixture.pdf'
        doc = canvas.Canvas(str(pdf), pagesize=(595, 842))
        doc.drawString(30, 812, 'Figure 1 - synthetic verification fixture')
        figure = p['figures'][0]
        doc.drawImage(str(self.root / figure['artifact']['exports']['png']), 30, 842 - 60 - 40 / 25.4 * 72,
                      width=80 / 25.4 * 72, height=40 / 25.4 * 72)
        doc.save()
        self.record = {'route': 'docx', 'source_export': 'docx', 'source_sha256': file_hash(self.root / self.source),
            'rendered_pdf': 'reviews/fixture.pdf', 'rendered_sha256': file_hash(pdf), 'reviewer': 'agent',
            'renderer': 'unit-test synthetic fixture; not actual DOCX rendering', 'reviewed_pages': [1],
            'checks': {'readability': 'test record', 'panel_order': 'test record', 'references': 'test record',
                       'physical_size': 'test record'}, 'captions_review': {'F001': 'test caption source matched'}}

    def run_record(self):
        record = self.root / 'reviews/evidence.json'
        write_json(record, self.record)
        return api.verify_manuscript(self.root, record, '合成证据合同测试，不是实际Word排版验收')

    def replace_render(self, text='Figure 1', width_mm=80, shear=False, x=30):
        from reportlab.pdfgen import canvas
        p = project.load_project(self.root)
        pdf = self.root / 'reviews/fixture.pdf'
        document = canvas.Canvas(str(pdf), pagesize=(595, 842))
        if text:
            document.drawString(30, 812, text)
        if shear:
            document.transform(1, 0, .25, 1, 0, 0)
        document.drawImage(str(self.root / p['figures'][0]['artifact']['exports']['png']),
            x, 842 - 60 - 40 / 25.4 * 72, width=width_mm / 25.4 * 72, height=40 / 25.4 * 72)
        document.save()
        self.record['rendered_sha256'] = file_hash(pdf)

    def test_image_only_render_cannot_claim_reference_text_verification(self):
        self.replace_render(text='')
        with self.assertRaisesRegex(ValueError, 'caption'):
            self.run_record()

    def test_low_dpi_or_out_of_page_image_cannot_claim_final_verification(self):
        for parameters, reason in (({'width_mm': 160}, 'DPI'), ({'x': 500}, '越界')):
            with self.subTest(parameters=parameters):
                self.replace_render(**parameters)
                with self.assertRaisesRegex(ValueError, reason):
                    self.run_record()

    def test_sheared_image_keeps_final_render_unverified(self):
        self.replace_render(shear=True, x=-160)
        with self.assertRaisesRegex(ValueError, '不可核实'):
            self.run_record()

    def test_stale_source_and_incomplete_page_review_are_rejected(self):
        self.record['source_sha256'] = '0' * 64
        with self.assertRaises(ValueError):
            self.run_record()
        self.record['source_sha256'] = file_hash(self.root / self.source)
        self.record['reviewed_pages'] = []
        with self.assertRaises(ValueError):
            self.run_record()

    def test_unrelated_render_and_missing_caption_review_are_rejected(self):
        self.record['captions_review'] = {}
        with self.assertRaises(ValueError):
            self.run_record()

    def test_verified_record_is_bound_but_cannot_claim_science_or_submission(self):
        p = self.run_record()
        checks = {c['code']: c['status'] for c in p['documents']['artifact']['checks']}
        self.assertEqual(checks['DOCX_RENDER'], 'PASS')
        self.assertEqual(checks['LATEX_COMPILE'], 'UNVERIFIED')
        self.assertFalse(p['completion']['submission'])
        self.assertEqual(p['figures'][0]['confirmations'], {})
        from paperfigure.qa import document_freshness
        self.assertEqual(document_freshness(self.root, p)[0], 'PASS')
        (self.root / self.source).write_bytes(b'changed draft')
        self.assertEqual(document_freshness(self.root, project.load_project(self.root))[0], 'FAIL')


if __name__ == '__main__':
    unittest.main()

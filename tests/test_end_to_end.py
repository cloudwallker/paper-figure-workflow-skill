"""A complete synthetic paper, followed by data/revision/numbering changes."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/paper-figure-workflow/scripts'))
spec = importlib.util.spec_from_file_location('demo_builder', ROOT / 'examples/full-paper/make_demo.py')
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)
from paperfigure import project
from paperfigure.cli import manuscript


class FullPaperTests(unittest.TestCase):
    def test_paper_build_manuscript_and_local_revisions(self):
        with tempfile.TemporaryDirectory(prefix='全篇 paper ') as temp:
            root = Path(temp) / '论文 项目'
            demo.create_demo(root)
            p = project.build_project(root)
            blocked = [(f['id'], f.get('build_error')) for f in p['figures'] if f['status'] != 'BUILT']
            self.assertEqual(blocked, [])
            self.assertEqual(len([f for f in p['figures'] if f['role'] == 'main']), 6)
            self.assertEqual(len([f for f in p['figures'] if f['role'] == 'supplement']), 2)
            p = manuscript(root)
            captions = p['documents']['artifact']['metadata']['captions']
            self.assertEqual(len(captions), 8)
            self.assertFalse(p['completion']['submission'])
            hashes = {f['id']: f['artifact']['build_id'] for f in p['figures']}
            data = root / 'inputs/scatter.csv'
            data.write_text(data.read_text(encoding='utf-8-sig').replace('0.9500000000000001', '1.05'), encoding='utf-8-sig')
            # Use an explicit new row value rather than relying on a float's textual spelling.
            import csv
            with data.open(encoding='utf-8-sig') as handle:
                rows = list(csv.reader(handle))
            rows[1][2] = str(float(rows[1][2]) + 1)
            with data.open('w', encoding='utf-8-sig', newline='') as handle:
                csv.writer(handle).writerows(rows)
            p = project.refresh(root)
            self.assertEqual({f['id'] for f in p['figures'] if f['status'] == 'STALE'}, {'P_SCATTER', 'F004'})
            self.assertEqual(p['documents']['status'], 'STALE')
            p = project.build_project(root, only=['F004'])
            self.assertNotEqual(next(f for f in p['figures'] if f['id'] == 'F004')['artifact']['build_id'], hashes['F004'])
            self.assertEqual(next(f for f in p['figures'] if f['id'] == 'F002')['artifact']['build_id'], hashes['F002'])
            order = [f['id'] for f in p['figures']]
            order[0], order[1] = order[1], order[0]
            project.reorder_figures(root, order)
            p = manuscript(root)
            mapping = p['documents']['artifact']['metadata']['figure_map']
            self.assertEqual(mapping['F002']['number'], 1)
            project.revise(root, 'F004', {'height_mm': 90}, 'R1: 增加组图底部留白')
            p = project.build_project(root, only=['F004'])
            self.assertEqual(next(f for f in p['figures'] if f['id'] == 'F004')['status'], 'BUILT')
            self.assertGreaterEqual(len(next(f for f in p['figures'] if f['id'] == 'F004')['history']), 2)


if __name__ == '__main__':
    unittest.main()

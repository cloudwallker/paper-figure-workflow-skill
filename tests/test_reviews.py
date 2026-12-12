import importlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/paper-figure-workflow/scripts'))
from paperfigure import project
try:
    api = importlib.import_module('paperfigure.reviews')
except ImportError:
    api = None


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(api, '审稿意见绑定和处理差异尚未实现')
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        project.init_project(self.root, '合成审稿验收')
        project.add_figure(self.root, {'id': 'F001', 'type': 'diagram', 'nodes': [{'id': 'a', 'label': 'before'}]})

    def renderer(self, spec, root, out, theme):
        out.mkdir(parents=True, exist_ok=True)
        p = out / 'figure.svg'
        p.write_text('<svg>' + spec['nodes'][0]['label'] + '</svg>', encoding='utf-8')
        return {'kind': 'diagram', 'exports': {'svg': str(p)}, 'metadata': {}, 'checks': [], 'inputs': []}

    def build(self):
        with patch.object(project, '_render', side_effect=self.renderer):
            return project.build_project(self.root)

    def test_review_counts_support_legacy_groups_without_disclosing_comments(self):
        legacy = {'figures': [{'id': 'F001'}, {'id': 'F002'}],
                  'reviews': [{'items': [{'figure_ids': ['F001', 'F002'], 'comment': 'private'},
                                         {'figure_ids': ['F002'], 'status': 'resolved'}]}]}
        with patch.object(project, 'load_project', return_value=legacy):
            result = api.review_queue(self.root, counts_only=True)
            self.assertEqual(result['total'], 2)
            self.assertEqual(result['by_status']['resolved'], 1)
            self.assertEqual(result['by_status']['open'], 1)
            self.assertNotIn('private', str(result))
            self.assertEqual(api.review_queue(self.root, 'F001', 'resolved', True)['total'], 0)
            with self.assertRaises(ValueError):
                api.review_queue(self.root, 'F999', counts_only=True)

    def test_queue_combines_filters_and_leaves_project_unchanged(self):
        api.register_review(self.root, [
            {'id': 'R1', 'figure_ids': ['F001'], 'comment': '说明图例'},
            {'id': 'R2', 'figure_ids': ['F001'], 'comment': '核对数据', 'status': 'needs_author'}])
        before = (self.root / 'project.json').read_bytes()
        self.assertEqual([r['id'] for r in api.review_queue(self.root, 'F001', 'open')['items']], ['R1'])
        self.assertEqual(api.review_queue(self.root, 'F001', 'resolved')['items'], [])
        with self.assertRaises(ValueError):
            api.review_queue(self.root, 'F999')
        self.assertEqual((self.root / 'project.json').read_bytes(), before)

    def test_malformed_comment_rejects_whole_batch_without_changing_reports(self):
        valid = {'id': 'R1', 'figure_ids': ['F001'], 'comment': '说明图例'}
        api.register_review(self.root, valid)
        files = [self.root / name for name in ('project.json', 'reviews/revision-report.json',
                                               'reviews/revision-report.md')]
        before = [file.read_bytes() for file in files]
        for bad in (None, 1, dict(valid, comment=None), dict(valid, id=[]),
                    dict(valid, status=[]), dict(valid, figure_ids={'F001': 1}),
                    dict(valid, figure_ids=[{}])):
            with self.subTest(item=bad), self.assertRaises(ValueError):
                api.register_review(self.root, [dict(valid, id='R2'), bad])
            self.assertEqual([file.read_bytes() for file in files], before)

    def test_duplicate_ids_and_supplied_changes_do_not_write_partial_reports(self):
        comment = {'id': 'R1', 'figure_ids': ['F001'], 'comment': '核对图例'}
        api.register_review(self.root, comment)
        files = [self.root / name for name in ('project.json', 'reviews/revision-report.json',
                                               'reviews/revision-report.md')]
        before = [f.read_bytes() for f in files]
        for incoming in ([comment, dict(comment, comment='重复编号')],
                         [dict(comment, id='R2'), dict(comment, changes=[{}])],
                         [dict(comment, history=[])], [dict(comment, updated_at='2020')]):
            with self.subTest(incoming=incoming), self.assertRaises(ValueError):
                api.register_review(self.root, incoming)
            self.assertEqual([f.read_bytes() for f in files], before)

    def test_duplicate_figure_binding_is_counted_once(self):
        api.register_review(self.root, {'id': 'R1', 'figure_ids': ['F001', 'F001'], 'comment': '补图注'})
        self.assertEqual(api.review_queue(self.root)['items'][0]['figure_ids'], ['F001'])

    def test_unknown_binding_and_premature_resolution_rejected(self):
        with self.assertRaises(ValueError):
            api.register_review(self.root, [{'id': 'R1', 'figure_ids': ['F999'], 'comment': 'unknown'}])
        api.register_review(self.root, [{'id': 'R1', 'figure_ids': ['F001'], 'comment': '改标签'}])
        with self.assertRaises(ValueError):
            api.update_review(self.root, 'R1', 'resolved', '没有真正处理')

    def test_repeated_id_updates_one_item_and_keeps_change_history(self):
        api.register_review(self.root, [{'id': 'R1', 'figure_ids': ['F001'], 'comment': '改标签'}])
        p = api.register_review(self.root, [{'id': 'R1', 'figure_ids': ['F001'], 'comment': '改标签并补注释'}])
        self.assertEqual(len(p['reviews']), 1)
        self.assertEqual(p['reviews'][0]['history'][0]['comment'], '改标签')

    def test_addressed_links_actual_changes_and_exports_report(self):
        self.build()
        api.register_review(self.root, [{'id': 'R1', 'figure_ids': ['F001'], 'comment': '改标签'}])
        project.revise(self.root, 'F001', {'nodes': [{'id': 'a', 'label': 'after'}]}, 'R1: 修正标签')
        self.build()
        p = api.update_review(self.root, 'R1', 'addressed', '已构建改后的节点，待最终审查')
        self.assertEqual(p['reviews'][0]['status'], 'addressed')
        self.assertTrue(p['reviews'][0]['changes'][0]['revision']['changes'])
        self.assertTrue((self.root / 'reviews/revision-report.json').is_file())
        self.assertTrue((self.root / 'reviews/revision-report.md').is_file())
        self.assertEqual(p['reviews'][0]['figure_ids'], ['F001'])


if __name__ == '__main__':
    unittest.main()

import importlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/paper-figure-workflow/scripts'))
try:
    api = importlib.import_module('paperfigure.project')
except ImportError:
    api = None


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(api, '持久论文工作流尚未实现')
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / '论文 项目'
        api.init_project(self.root, '合成示例')
        (self.root / 'inputs').mkdir(exist_ok=True)
        (self.root / 'inputs/a.csv').write_text('x,y\n1,2\n', encoding='utf-8')

    def spec(self, ident='F001', **kwargs):
        return dict(id=ident, role='main', type='plot', plot_type='scatter',
                    data={'path': 'inputs/a.csv'}, mapping={'x': 'x', 'y': 'y'}, **kwargs)

    def fake(self, spec, root, out_dir, theme):
        out_dir.mkdir(parents=True, exist_ok=True)
        file = out_dir / 'figure.svg'
        file.write_text('<svg/>', encoding='utf-8')
        return {'kind': spec['type'], 'exports': {'svg': str(file)}, 'metadata': {},
                'checks': [], 'editable': {}, 'inputs': []}

    def build(self, **kwargs):
        with patch.object(api, '_render', side_effect=self.fake):
            return api.build_project(self.root, **kwargs)

    def test_ids_and_numbers_are_separate_and_duplicates_fail(self):
        api.add_figure(self.root, self.spec())
        api.add_figure(self.root, self.spec('S001', caption='补充', **{} ) | {'role': 'supplement'})
        api.add_figure(self.root, self.spec('F002'))
        api.reorder_figures(self.root, ['F002', 'F001', 'S001'])
        p = api.load_project(self.root)
        self.assertEqual([(f['id'], f['display_number']) for f in p['figures']],
                         [('F002', 'Figure 1'), ('F001', 'Figure 2'), ('S001', 'Figure S1')])
        with self.assertRaises(ValueError):
            api.add_figure(self.root, self.spec())

    def test_missing_evidence_cannot_be_confirmed_or_na(self):
        api.add_figure(self.root, self.spec())
        self.build()
        with self.assertRaises(ValueError):
            api.confirm(self.root, 'F001', 'science', '')
        with self.assertRaises(ValueError):
            api.confirm(self.root, 'F001', 'science', 'NA')
        p = api.confirm(self.root, 'F001', 'science', '作者已核对 inputs/a.csv 独立样本及单位')
        self.assertEqual(p['figures'][0]['confirmations']['science']['status'], 'PASS')
        self.assertFalse(p['completion']['submission'])

    def test_input_change_invalidates_descendants_and_document(self):
        api.add_figure(self.root, self.spec())
        api.add_figure(self.root, {'id': 'F002', 'role': 'main', 'type': 'composition',
                                 'panels': [{'id': 'a', 'figure_id': 'F001'}]})
        self.build()
        api.confirm(self.root, 'F001', 'science', '作者已核对原始数据与n')
        (self.root / 'inputs/a.csv').write_text('x,y\n1,9\n', encoding='utf-8')
        p = api.refresh(self.root)
        self.assertEqual([f['status'] for f in p['figures']], ['STALE', 'STALE'])
        self.assertEqual(p['figures'][0]['confirmations']['science']['status'], 'STALE')
        self.assertEqual(p['documents']['status'], 'STALE')
        p = self.build(only=['F002'])
        self.assertEqual([f['status'] for f in p['figures']], ['BUILT', 'BUILT'])
        self.assertEqual([len(f['history']) for f in p['figures']], [1, 1])

    def test_number_change_does_not_recalculate_figures(self):
        api.add_figure(self.root, self.spec())
        api.add_figure(self.root, self.spec('F002'))
        self.build()
        before = [f['artifact']['build_id'] for f in api.load_project(self.root)['figures']]
        api.reorder_figures(self.root, ['F002', 'F001'])
        p = self.build()
        self.assertEqual([f['artifact']['build_id'] for f in p['figures']], before[::-1])
        self.assertEqual(p['documents']['status'], 'STALE')

    def test_manual_edit_is_preserved_until_explicit_adoption(self):
        api.add_figure(self.root, self.spec())
        p = self.build()
        path = self.root / p['figures'][0]['artifact']['exports']['svg']
        path.write_text('<svg>author edit</svg>', encoding='utf-8')
        p = self.build()
        self.assertEqual(p['figures'][0]['status'], 'CONFLICT')
        self.assertIn('author edit', path.read_text())
        p = api.adopt_edit(self.root, 'F001', '作者调整字体后重新审阅')
        self.assertEqual(p['figures'][0]['status'], 'BUILT')
        self.assertEqual(p['figures'][0]['artifact']['manual_edit']['evidence'], '作者调整字体后重新审阅')

    def test_failure_is_saved_and_other_figures_continue(self):
        api.add_figure(self.root, self.spec())
        api.add_figure(self.root, self.spec('F002'))
        def renderer(spec, root, out, theme):
            if spec['id'] == 'F001':
                raise ValueError('输入需要补充')
            return self.fake(spec, root, out, theme)
        with patch.object(api, '_render', side_effect=renderer):
            p = api.build_project(self.root)
        self.assertEqual([f['status'] for f in p['figures']], ['BLOCKED', 'BUILT'])
        self.assertIn('输入需要补充', p['figures'][0]['build_error'])
        p = self.build()
        self.assertEqual([f['status'] for f in p['figures']], ['BUILT', 'BUILT'])

    def test_cycle_and_outside_input_are_rejected(self):
        with self.assertRaises(ValueError):
            api.add_figure(self.root, self.spec() | {'data': {'path': '../private.csv'}})
        api.add_figure(self.root, {'id': 'F001', 'role': 'main', 'type': 'composition',
                                 'panels': [{'id': 'a', 'figure_id': 'F002'}]})
        with self.assertRaises(ValueError):
            api.add_figure(self.root, {'id': 'F002', 'role': 'main', 'type': 'composition',
                                     'panels': [{'id': 'a', 'figure_id': 'F001'}]})

    def test_revision_and_restore_do_not_erase_previous_artifacts(self):
        api.add_figure(self.root, self.spec())
        p = self.build()
        old = p['figures'][0]['artifact']['build_id']
        api.revise(self.root, 'F001', {'labels': {'x': '新名称'}}, 'R1: 更正轴名')
        p = self.build()
        self.assertNotEqual(old, p['figures'][0]['artifact']['build_id'])
        self.assertTrue((self.root / p['figures'][0]['history'][0]['artifact']['exports']['svg']).exists())
        p = api.restore_revision(self.root, 'F001', old)
        self.assertEqual(p['figures'][0]['artifact']['build_id'], old)
        self.assertEqual(p['figures'][0]['status'], 'STALE')

    def test_source_edit_is_a_conflict_and_pending_build_can_resume(self):
        api.add_figure(self.root, self.spec())
        def with_source(spec, root, out, theme):
            result = self.fake(spec, root, out, theme)
            (out / 'source').mkdir()
            (out / 'source/script.py').write_text('print(1)', encoding='utf-8')
            return result
        with patch.object(api, '_render', side_effect=with_source):
            p = api.build_project(self.root)
        source = (self.root / p['figures'][0]['artifact']['exports']['svg']).parent / 'source/script.py'
        source.write_text('print(2)', encoding='utf-8')
        self.assertEqual(api.refresh(self.root)['figures'][0]['status'], 'CONFLICT')
        # A killed worker can leave BUILDING but no completed artifact.
        api.add_figure(self.root, self.spec('F002'))
        p = api.load_project(self.root)
        p['figures'][1]['status'] = 'BUILDING'
        api.write_json(self.root / 'project.json', p)
        self.assertEqual(self.build(only=['F002'])['figures'][1]['status'], 'BUILT')

    def test_statistical_error_spec_is_not_a_runtime_error_field(self):
        api.add_figure(self.root, self.spec(error={'type': 'sd'}))
        observed = []
        def renderer(spec, root, out, theme):
            observed.append(spec['error'])
            return self.fake(spec, root, out, theme)
        with patch.object(api, '_render', side_effect=renderer):
            p = api.build_project(self.root)
        self.assertEqual(observed, [{'type': 'sd'}])
        self.assertEqual(p['figures'][0]['error'], {'type': 'sd'})

    def test_adoption_cannot_bind_old_output_to_new_spec_and_keeps_original_bytes(self):
        api.add_figure(self.root, self.spec())
        p = self.build()
        original = self.root / p['figures'][0]['artifact']['exports']['svg']
        original_bytes = original.read_bytes()
        original_build = p['figures'][0]['artifact']['build_id']
        api.revise(self.root, 'F001', {'labels': {'x': 'new meaning'}}, 'R1新语义')
        with self.assertRaises(ValueError):
            api.adopt_edit(self.root, 'F001', '采用旧结果')
        self.build()
        p = api.load_project(self.root)
        original = self.root / p['figures'][0]['artifact']['exports']['svg']
        original_bytes = original.read_bytes()
        original_build = p['figures'][0]['artifact']['build_id']
        original.write_text('<svg>new author layout</svg>', encoding='utf-8')
        p = api.adopt_edit(self.root, 'F001', '仅布局修改，已核对同一数据和科学规格')
        self.assertNotEqual(p['figures'][0]['artifact']['build_id'], original_build)
        self.assertEqual(original.read_bytes(), original_bytes)
        self.assertIn('new author layout', (self.root / p['figures'][0]['artifact']['exports']['svg']).read_text())

    def test_discovered_linked_inputs_invalidate_figure(self):
        api.add_figure(self.root, self.spec())
        extra = self.root / 'inputs/linked.png'
        extra.write_bytes(b'first image')
        def renderer(spec, root, out, theme):
            result = self.fake(spec, root, out, theme)
            result['inputs'] = [{'path': 'inputs/linked.png', 'sha256': api.file_hash(extra)}]
            return result
        with patch.object(api, '_render', side_effect=renderer):
            p = api.build_project(self.root)
        self.assertEqual(api.refresh(self.root)['figures'][0]['status'], 'BUILT')
        extra.write_bytes(b'changed image')
        self.assertEqual(api.refresh(self.root)['figures'][0]['status'], 'STALE')

    def test_current_package_receipt_tracks_review_only_changes(self):
        from paperfigure.qa import package_fingerprint
        p = api.load_project(self.root)
        digest = package_fingerprint(self.root, p)
        p['packages'] = [{'status': 'CURRENT', 'source_fingerprint': digest}]
        api.write_json(self.root / 'project.json', p)
        self.assertEqual(api.refresh(self.root)['packages'][0]['status'], 'CURRENT')
        p = api.load_project(self.root)
        p['reviews'].append({'id': 'R1', 'comment': '核对图注单位', 'status': 'open'})
        api.write_json(self.root / 'project.json', p)
        self.assertEqual(api.refresh(self.root)['packages'][0]['status'], 'STALE')

    def test_accepted_manual_layout_requires_explicit_rebuild_decision_after_data_change(self):
        api.add_figure(self.root, self.spec())
        p = self.build()
        svg = self.root / p['figures'][0]['artifact']['exports']['svg']
        svg.write_text('<svg>accepted layout</svg>', encoding='utf-8')
        p = api.adopt_edit(self.root, 'F001', '已接受的作者布局调整')
        accepted = self.root / p['figures'][0]['artifact']['exports']['svg']
        (self.root / 'inputs/a.csv').write_text('x,y\n1,7\n', encoding='utf-8')
        self.assertEqual(self.build()['figures'][0]['status'], 'CONFLICT')
        self.assertIn('accepted layout', accepted.read_text())
        api.approve_rebuild(self.root, 'F001', '作者授权重绘新数据；旧布局留在history供移植')
        p = self.build()
        self.assertEqual(p['figures'][0]['status'], 'BUILT')
        self.assertTrue(any(h['artifact'].get('manual_edit') for h in p['figures'][0]['history']))
        self.assertIn('accepted layout', accepted.read_text())


if __name__ == '__main__':
    unittest.main()

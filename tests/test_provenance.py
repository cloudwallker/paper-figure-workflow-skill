import importlib
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/paper-figure-workflow/scripts'))


class ProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'inputs').mkdir()
        (self.root / 'inputs/data.csv').write_text('unit,value\nU1,2\nU2,4\n', encoding='utf-8')
        from paperfigure.io import file_hash
        digest = file_hash(self.root / 'inputs/data.csv')
        self.p = {'title': 'Synthetic paper', 'materials': [{'id': 'M001', 'path': 'inputs/data.csv', 'sha256': digest}],
                  'claims': [{'id': 'C001', 'text': 'Supplied claim requires author interpretation', 'material_ids': ['M001'], 'status': 'PASS'}],
                  'figures': [{'id': 'P001', 'role': 'panel', 'type': 'plot', 'data': {'path': 'inputs/data.csv'}, 'claim_ids': ['C001'],
                               'artifact': {'inputs': [{'path': 'inputs/data.csv', 'sha256': digest}], 'metadata': {'n': 2}, 'checks': []}},
                              {'id': 'F001', 'role': 'main', 'display_number': 'Figure 3', 'type': 'composition',
                               'panels': [{'id': 'a', 'label': 'A', 'figure_id': 'P001'}], 'artifact': {'inputs': [], 'metadata': {}, 'checks': []}}]}

    def api(self):
        try:
            return importlib.import_module('paperfigure.provenance')
        except ModuleNotFoundError:
            self.fail('Formal provenance workflow is missing')

    def test_claim_material_and_leaf_source_reach_parent_stable_id(self):
        result = self.api().audit_provenance(self.root, self.p)
        link = next(x for x in result['metadata']['links'] if x['figure_id'] == 'F001')
        self.assertEqual((link['claim_id'], link['material_id'], link['source_path']), ('C001', 'M001', 'inputs/data.csv'))
        self.assertEqual(link['figure_number'], 'Figure 3')
        self.assertEqual(link['panel_figure_ids'], ['P001'])
        self.assertEqual(link['source_status'], 'PASS')
        self.assertEqual(link['scientific_status'], 'UNVERIFIED')

    def test_claim_pass_text_cannot_create_scientific_confirmation(self):
        result = self.api().audit_provenance(self.root, self.p)
        self.assertTrue(all(x['scientific_status'] == 'UNVERIFIED' for x in result['metadata']['links']))
        self.assertEqual(next(c['status'] for c in result['checks'] if c['code'] == 'PROVENANCE_SCIENCE'), 'UNVERIFIED')

    def test_confirmation_without_real_artifact_binding_is_not_adopted(self):
        from paperfigure.io import object_hash
        for figure in self.p['figures']:
            figure['status'] = 'BUILT'
            figure['confirmations'] = {'science': {'status': 'PASS', 'actor': 'author', 'evidence': 'Reviewed measurements',
                                                  'at': '2026-10-04', 'fingerprint': None, 'artifact_hash': object_hash({})}}
        result = self.api().audit_provenance(self.root, self.p)
        self.assertTrue(all(row['scientific_status'] == 'UNVERIFIED' for row in result['metadata']['links']))

    def test_na_confirmation_is_not_meaningful_author_evidence(self):
        from paperfigure.io import object_hash
        for figure in self.p['figures']:
            figure.update(status='BUILT', fingerprint='current-version')
            figure['artifact']['hashes'] = {'svg': 'a' * 64}
            figure['confirmations'] = {'science': {'status': 'PASS', 'actor': 'author', 'evidence': 'NA',
                                                  'at': '2026-10-04', 'fingerprint': 'current-version',
                                                  'artifact_hash': object_hash(figure['artifact']['hashes'])}}
        result = self.api().audit_provenance(self.root, self.p)
        self.assertTrue(all(row['scientific_status'] == 'UNVERIFIED' for row in result['metadata']['links']))

    def test_unknown_claim_material_and_missing_path_fail_structure(self):
        for mutation in ('claim', 'material', 'path'):
            from copy import deepcopy
            p = deepcopy(self.p)
            if mutation == 'claim':
                p['figures'][0]['claim_ids'] = ['C999']
            elif mutation == 'material':
                p['claims'][0]['material_ids'] = ['M999']
            else:
                p['materials'][0]['path'] = 'inputs/absent.csv'
            with self.subTest(mutation=mutation):
                result = self.api().audit_provenance(self.root, p)
                self.assertEqual(next(c['status'] for c in result['checks'] if c['code'] == 'PROVENANCE_STRUCTURE'), 'FAIL')

    def test_material_and_actual_source_hash_changes_are_reported(self):
        (self.root / 'inputs/data.csv').write_text('unit,value\nU1,9\nU2,4\n', encoding='utf-8')
        result = self.api().audit_provenance(self.root, self.p)
        self.assertEqual(next(c['status'] for c in result['checks'] if c['code'] == 'PROVENANCE_SOURCES'), 'FAIL')
        self.assertTrue(all(x['source_status'] == 'FAIL' for x in result['metadata']['links']))

    def test_cycle_is_reported_without_recursion_or_fake_completion(self):
        self.p['figures'][0]['depends_on'] = ['F001']
        result = self.api().audit_provenance(self.root, self.p)
        self.assertEqual(next(c['status'] for c in result['checks'] if c['code'] == 'PROVENANCE_STRUCTURE'), 'FAIL')

    def test_export_has_portable_maps_and_does_not_mutate_project(self):
        from copy import deepcopy
        before = deepcopy(self.p)
        result = self.api().export_provenance(self.root, self.p, self.root / 'provenance')
        self.assertEqual(set(result['exports']), {'evidence_map_json', 'evidence_map_csv', 'materials_json', 'figure_plan'})
        payload = json.loads(Path(result['exports']['evidence_map_json']).read_text(encoding='utf-8'))
        self.assertTrue(payload['links'])
        with Path(result['exports']['evidence_map_csv']).open(encoding='utf-8-sig', newline='') as handle:
            rows = list(csv.DictReader(handle))
        self.assertTrue(any(x['figure_id'] == 'F001' and x['claim_id'] == 'C001' for x in rows))
        self.assertNotIn(str(self.root), Path(result['exports']['evidence_map_json']).read_text(encoding='utf-8'))
        self.assertEqual(self.p, before)


if __name__ == '__main__':
    unittest.main()

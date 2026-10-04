import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/paper-figure-workflow/scripts'))


class ConsistencyTests(unittest.TestCase):
    def check(self, project):
        from paperfigure.consistency import audit_consistency
        return {c['code']: c for c in audit_consistency(project)['checks']}

    def figure(self, ident, color, unit='mg'):
        return {'id': ident, 'type': 'plot', 'quantity_units': {'dose': unit},
                'terms': {'ROI': 'region of interest'}, 'artifact': {'metadata':
                {'render': {'font_family': 'Microsoft YaHei', 'semantic_colors': {'control': color}}}}}

    def test_reused_semantics_conflict_without_rejecting_different_quantities(self):
        p = {'theme': {'font_family': 'Microsoft YaHei', 'semantic_colors': {'control': '#112233'}},
             'figures': [self.figure('F001', '#112233'), self.figure('F002', '#aabbcc', 'g')]}
        checks = self.check(p)
        self.assertEqual(checks['CROSS_FIGURE_COLORS']['status'], 'FAIL')
        self.assertEqual(checks['CROSS_FIGURE_UNITS']['status'], 'FAIL')
        p['figures'][1]['quantity_units'] = {'voltage': 'mV'}
        self.assertEqual(self.check(p)['CROSS_FIGURE_UNITS']['status'], 'PASS')

    def test_missing_semantic_agreements_remain_unverified(self):
        checks = self.check({'theme': {}, 'figures': []})
        for name in ('CROSS_FIGURE_COLORS', 'CROSS_FIGURE_UNITS', 'CROSS_FIGURE_TERMS'):
            self.assertEqual(checks[name]['status'], 'UNVERIFIED')


if __name__ == '__main__':
    unittest.main()

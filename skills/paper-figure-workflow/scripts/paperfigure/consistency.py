"""Compare explicitly shared figure semantics without equating different quantities."""
from collections import defaultdict


def audit_consistency(project: dict) -> dict:
    theme = project.get('theme', {})
    figures = project.get('figures', [])
    checks = []
    for code, scope, field in (
        ('CROSS_FIGURE_COLORS', 'Actual plot colors for identically named group/series semantics', 'colors'),
        ('CROSS_FIGURE_UNITS', 'Units only for explicitly identical quantity IDs; no automatic conversion', 'units'),
        ('CROSS_FIGURE_TERMS', 'Definitions only for explicitly identical terms', 'terms'),
        ('CROSS_FIGURE_FONTS', 'Actual plot font against the shared theme', 'fonts'),
    ):
        records = defaultdict(list)
        for figure in figures:
            render = figure.get('artifact', {}).get('metadata', {}).get('render', {})
            values = render.get('semantic_colors', {}) if field == 'colors' else figure.get('quantity_units', {}) if field == 'units' else figure.get('terms', {}) if field == 'terms' else {'font_family': render['font_family']} if render.get('font_family') else {}
            for key, value in values.items():
                normalized = str(value).lower() if field == 'colors' else str(value)
                records[str(key)].append({'figure_id': figure['id'], 'value': normalized})
        expected = theme.get('semantic_colors', {}) if field == 'colors' else {'font_family': theme['font_family']} if field == 'fonts' and theme.get('font_family') else {}
        conflicts = []
        for key, members in records.items():
            values = {member['value'] for member in members}
            if key in expected:
                values.add(str(expected[key]).lower() if field == 'colors' else str(expected[key]))
            if len(values) > 1:
                conflicts.append({'semantic_id': key, 'observed': members, 'expected': expected.get(key)})
        checks.append({'code': code, 'status': 'FAIL' if conflicts else 'PASS' if records else 'UNVERIFIED',
                       'evidence': {'declared_scope': dict(records), 'conflicts': conflicts}, 'scope': scope})
    return {'kind': 'consistency', 'exports': {}, 'metadata': {}, 'checks': checks, 'editable': {}, 'inputs': []}

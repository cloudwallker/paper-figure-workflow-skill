"""Persistent, explicit contracts for paper-wide figure production."""
from __future__ import annotations

import re
from pathlib import Path

from .io import resolve_output

FIGURE_TYPES = {'plot', 'diagram', 'image', 'composition', 'ai', 'external'}
STATE_FIELDS = {'status', 'artifact', 'history', 'confirmations', 'build_error', 'display_number',
                'fingerprint', 'attempts', 'build_started', 'revision_log', 'discovered_inputs', 'manual_rebuild_approval'}
LAYERS = {'science', 'visual', 'technical', 'manuscript', 'venue'}


def figure_spec(figure: dict) -> dict:
    return {key: value for key, value in figure.items() if key not in STATE_FIELDS}


def input_paths(spec: dict) -> list[str]:
    paths = []
    data = spec.get('data')
    if isinstance(data, str):
        paths.append(data)
    elif isinstance(data, dict) and data.get('path'):
        paths.append(data['path'])
    if spec.get('input'):
        paths.append(spec['input'])
    if spec.get('accepted_image'):
        accepted = spec['accepted_image']
        paths.append(accepted['path'] if isinstance(accepted, dict) else accepted)
    paths.extend(panel['input'] for panel in spec.get('panels', []) if panel.get('input'))
    paths.extend(resource['path'] for resource in spec.get('resources', []) if resource.get('path'))
    return sorted(set(paths))


def dependencies(spec: dict) -> list[str]:
    return sorted(set(spec.get('depends_on', []) +
                      [p['figure_id'] for p in spec.get('panels', []) if p.get('figure_id')]))


def validate_spec(root: Path, spec: dict) -> None:
    if not isinstance(spec, dict) or not re.fullmatch(r'[A-Z][A-Z0-9_-]{1,31}', str(spec.get('id', ''))):
        raise ValueError('图件需要稳定ID，例如 F001；ID只含大写字母、数字、短横线或下划线')
    if spec.get('type') not in FIGURE_TYPES or spec.get('role', 'main') not in {'main', 'supplement', 'panel'}:
        raise ValueError('未知图件类型或角色')
    for path in input_paths(spec):
        resolve_output(root, path)


def assign_numbers(project: dict) -> None:
    counts = {'main': 0, 'supplement': 0}
    for figure in project['figures']:
        role = figure.get('role', 'main')
        if role == 'panel':
            figure['display_number'] = None
        else:
            counts[role] += 1
            figure['display_number'] = 'Figure ' + ('S' if role == 'supplement' else '') + str(counts[role])


def topological_order(figures: list[dict], selected: list[str] | None = None) -> list[str]:
    mapping = {f['id']: f for f in figures}
    seen, visiting, ordered = set(), set(), []
    def visit(ident):
        if ident in visiting:
            raise ValueError('图件依赖存在循环: ' + ident)
        if ident in seen:
            return
        if ident not in mapping:
            raise ValueError('缺少依赖图件: ' + ident)
        visiting.add(ident)
        for dep in dependencies(mapping[ident]):
            visit(dep)
        visiting.remove(ident)
        seen.add(ident)
        ordered.append(ident)
    for ident in (selected if selected is not None else mapping):
        visit(ident)
    return ordered


def validate_cycles(figures: list[dict]) -> None:
    # Forward references are permitted during planning; actual builds require all dependencies.
    ids = {f['id'] for f in figures}
    trimmed = [dict(f, depends_on=[x for x in dependencies(f) if x in ids], panels=[]) for f in figures]
    topological_order(trimmed)

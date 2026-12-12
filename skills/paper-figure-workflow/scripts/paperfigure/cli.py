"""Public CLI for an installed PaperFigure workflow Skill."""
from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import sys
from pathlib import Path

from . import project as state
from .contracts import figure_spec
from .io import file_hash, object_hash, read_json, resolve_input, write_json


def intake(root: Path, source: Path, ident: str, kind: str, shareable=False) -> dict:
    from .intake import inspect_material
    import re
    if not re.fullmatch(r'[A-Z][A-Z0-9_-]{1,31}', ident):
        raise ValueError('材料ID格式无效')
    p = state.load_project(root)
    if any(m['id'] == ident for m in p['materials']):
        raise ValueError('材料ID已存在；导入新版本时使用新ID或修改已有受控文件')
    if not source.is_file():
        raise ValueError('材料文件不存在')
    inspection = inspect_material(source)
    target = root / 'inputs' / 'materials' / ident / source.name
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    if file_hash(target) != file_hash(source):
        raise ValueError('导入过程中原始材料发生变化')
    inspection['path'] = target.relative_to(root).as_posix()
    p['materials'].append({'id': ident, 'path': target.relative_to(root).as_posix(), 'kind': kind,
        'sha256': file_hash(target), 'shareable': shareable, 'inspection': inspection})
    if kind == 'manuscript':
        p['manuscript'] = {'path': target.relative_to(root).as_posix(), 'format': target.suffix.lstrip('.')}
    state._stale_documents(p)
    return state._save(root, p)


def apply_plan(root: Path, plan: dict) -> dict:
    p = state.load_project(root)
    for key in ('claims', 'theme', 'profile', 'manuscript'):
        if key in plan:
            p[key] = plan[key]
    state._stale_documents(p)
    state._save(root, p)
    for spec in plan.get('figures', []):
        existing = next((f for f in state.load_project(root)['figures'] if f['id'] == spec['id']), None)
        if existing:
            if object_hash(figure_spec(existing)) != object_hash(dict(spec, role=spec.get('role', 'main'))):
                state.revise(root, spec['id'], {k: v for k, v in spec.items() if k != 'id'}, '更新论文图件计划')
        else:
            state.add_figure(root, spec)
    return state.refresh(root)


def document_fingerprint(root: Path, p: dict) -> str:
    manuscript = p.get('manuscript', {})
    if isinstance(manuscript, str):
        manuscript = {'path': manuscript}
    source = file_hash(resolve_input(root, manuscript['path'])) if manuscript.get('path') else None
    return object_hash({'figures': [{ 'id': f['id'], 'display': f['display_number'],
        'status': f['status'], 'caption': f.get('caption'), 'alt_text': f.get('alt_text'),
        'artifact': f.get('artifact', {}).get('hashes'), 'confirmations': f.get('confirmations')}
        for f in p['figures']], 'materials': p['materials'], 'claims': p['claims'],
        'manuscript': {'source_sha256': source, 'format': manuscript.get('format'),
                       'delivery_format': manuscript.get('delivery_format')},
        'profile': p['profile'], 'theme': p['theme']})


def manuscript(root: Path) -> dict:
    from .manuscript import build_manuscript
    p = state.refresh(root)
    if any(f['status'] != 'BUILT' for f in p['figures']):
        raise ValueError('图件尚未全部构建；先处理状态中的阻塞项')
    stamp = state.now().replace(':', '').replace('.', '')
    out = root / 'build' / 'manuscript' / stamp
    result = state._portable(root, build_manuscript(root, p, out))
    from .provenance import export_provenance
    provenance = state._portable(root, export_provenance(root, p, out / 'provenance'))
    result['exports'].update(provenance['exports'])
    result['checks'].extend(provenance['checks'])
    result.update(hashes={name: file_hash(resolve_input(root, path)) for name, path in result['exports'].items()},
                  protected_files={path.relative_to(root).as_posix(): file_hash(path) for path in out.rglob('*') if path.is_file()},
                  fingerprint=document_fingerprint(root, p), created_at=state.now())
    p['documents'] = {'status': 'BUILT_UNVERIFIED', 'artifact': result, 'history': p.get('documents', {}).get('history', [])}
    return state._save(root, p)


def doctor() -> dict:
    from .export import find_inkscape
    packages = ['matplotlib', 'numpy', 'scipy', 'openpyxl', 'PIL', 'docx', 'lxml', 'svgutils', 'pypdfium2', 'pypdf']
    available = {name: importlib.util.find_spec(name) is not None for name in packages}
    return {'python': sys.version.split()[0], 'python_supported': (3, 11) <= sys.version_info[:2] <= (3, 12),
        'dependencies': available, 'inkscape': bool(find_inkscape()),
        'native_imagegen': 'HOST_PROBE_REQUIRED', 'manuscript_render': 'HOST_RENDER_REQUIRED',
        'ready': all(available.values()) and bool(find_inkscape()) and (3, 11) <= sys.version_info[:2] <= (3, 12)}


def _parser():
    parser = argparse.ArgumentParser(description='PaperFigure 整篇论文图件工作流')
    parser.add_argument('--version', action='version', version='paper-figure-workflow 0.1.0')
    sub = parser.add_subparsers(dest='command', required=True)
    for command in ('init', 'intake', 'plan', 'add', 'build', 'list-figures', 'status', 'refresh', 'confirm',
                    'revise', 'reorder', 'adopt', 'approve-rebuild', 'restore', 'manuscript', 'qa', 'package',
                    'ai-request', 'ai-dispatch', 'ai-accept', 'ai-retry', 'ai-cancel', 'review', 'review-queue', 'update-review', 'verify-manuscript'):
        cmd = sub.add_parser(command)
        cmd.add_argument('root', type=Path)
        if command == 'init':
            cmd.add_argument('--title', required=True)
            cmd.add_argument('--profile', type=Path)
        if command == 'review-queue':
            from .reviews import STATUSES
            cmd.add_argument('--figure', help='Only include comments bound to this figure')
            cmd.add_argument('--status', choices=sorted(STATUSES))
            cmd.add_argument('--counts-only', action='store_true', help='Omit comments and count reviews by status')
        if command == 'intake':
            cmd.add_argument('source', type=Path)
            cmd.add_argument('--id', required=True)
            cmd.add_argument('--kind', choices=['manuscript', 'data', 'image', 'notes', 'review'], default='notes')
            cmd.add_argument('--shareable', action='store_true')
        if command in {'plan', 'add'}:
            cmd.add_argument('json_file', type=Path)
        if command in {'confirm', 'revise', 'adopt', 'approve-rebuild', 'restore', 'ai-request', 'ai-dispatch', 'ai-accept', 'ai-retry', 'ai-cancel'}:
            cmd.add_argument('figure_id')
        if command == 'list-figures':
            cmd.add_argument('--role', choices=['main', 'supplement', 'panel'])
        if command == 'build':
            cmd.add_argument('--only', nargs='+')
        if command == 'confirm':
            cmd.add_argument('--layer', required=True)
            cmd.add_argument('--evidence', required=True)
            cmd.add_argument('--actor', choices=['author', 'agent', 'automatic'], default='author')
        if command == 'revise':
            cmd.add_argument('patch', type=Path)
            cmd.add_argument('--reason', required=True)
        if command == 'reorder':
            cmd.add_argument('ids', nargs='+')
        if command in {'adopt', 'approve-rebuild'}:
            cmd.add_argument('--evidence', required=True)
        if command == 'restore':
            cmd.add_argument('build_id')
        if command == 'package':
            cmd.add_argument('--out', type=Path, required=True)
            cmd.add_argument('--mode', choices=['internal', 'share'], default='internal')
        if command == 'ai-request':
            cmd.add_argument('--prompt-file', type=Path, required=True)
            cmd.add_argument('--capability', action='store_true')
            cmd.add_argument('--provider', default='native')
            cmd.add_argument('--max-rounds', type=int, default=3)
        if command == 'ai-accept':
            cmd.add_argument('image', type=Path)
            cmd.add_argument('--evidence', required=True)
        if command == 'ai-retry':
            cmd.add_argument('--reason', required=True)
        if command in {'ai-dispatch', 'ai-cancel'}:
            cmd.add_argument('--evidence', required=True)
        if command == 'review':
            cmd.add_argument('review_file', type=Path)
        if command == 'update-review':
            cmd.add_argument('review_id')
            cmd.add_argument('--status', required=True, choices=['open', 'addressed', 'resolved', 'needs_author', 'wontfix'])
            cmd.add_argument('--evidence', required=True)
        if command == 'verify-manuscript':
            cmd.add_argument('--evidence-file', type=Path, required=True)
            cmd.add_argument('--note', required=True)
    sub.add_parser('doctor')
    return parser


def main(argv: list | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == 'doctor':
            result = doctor()
        else:
            root = args.root.resolve()
            if args.command == 'init':
                result = state.init_project(root, args.title, read_json(args.profile) if args.profile else None)
            elif args.command == 'intake':
                result = intake(root, args.source.resolve(), args.id, args.kind, args.shareable)
            elif args.command == 'plan':
                result = apply_plan(root, read_json(args.json_file))
            elif args.command == 'add':
                result = state.add_figure(root, read_json(args.json_file))
            elif args.command == 'list-figures':
                figures = state.load_project(root)['figures']
                result = [{'id': f['id'], 'role': f.get('role', 'main'), 'status': f.get('status'),
                           'type': f.get('type')} for f in figures if not args.role or f.get('role', 'main') == args.role]
            elif args.command == 'build':
                result = state.build_project(root, args.only)
            elif args.command in {'status', 'refresh'}:
                result = state.refresh(root)
            elif args.command == 'confirm':
                result = state.confirm(root, args.figure_id, args.layer, args.evidence, args.actor)
            elif args.command == 'revise':
                result = state.revise(root, args.figure_id, read_json(args.patch), args.reason)
            elif args.command == 'reorder':
                result = state.reorder_figures(root, args.ids)
            elif args.command == 'adopt':
                result = state.adopt_edit(root, args.figure_id, args.evidence)
            elif args.command == 'approve-rebuild':
                result = state.approve_rebuild(root, args.figure_id, args.evidence)
            elif args.command == 'restore':
                result = state.restore_revision(root, args.figure_id, args.build_id)
            elif args.command == 'manuscript':
                result = manuscript(root)
            elif args.command == 'qa':
                from .qa import audit_project
                result = audit_project(root)
            elif args.command == 'package':
                from .delivery import package_project
                result = package_project(root, args.out.resolve(), args.mode)
            elif args.command == 'ai-request':
                from .ai import prepare_request
                result = prepare_request(root, args.figure_id, args.prompt_file.read_text(encoding='utf-8-sig'),
                    args.capability, args.provider, args.max_rounds)
            elif args.command == 'ai-accept':
                from .ai import accept_result
                result = accept_result(root, args.figure_id, args.image, args.evidence)
            elif args.command == 'ai-dispatch':
                from .ai import mark_dispatched
                result = mark_dispatched(root, args.figure_id, args.evidence)
            elif args.command == 'ai-cancel':
                from .ai import cancel_request
                result = cancel_request(root, args.figure_id, args.evidence)
            elif args.command == 'ai-retry':
                from .ai import retry_request
                result = retry_request(root, args.figure_id, args.reason)
            elif args.command == 'review':
                from .reviews import register_review
                result = register_review(root, read_json(args.review_file))
            elif args.command == 'review-queue':
                from .reviews import review_queue
                result = review_queue(root, args.figure, args.status, args.counts_only)
            elif args.command == 'update-review':
                from .reviews import update_review
                result = update_review(root, args.review_id, args.status, args.evidence)
            elif args.command == 'verify-manuscript':
                from .verification import verify_manuscript
                result = verify_manuscript(root, args.evidence_file.resolve(), args.note)
            else:
                raise ValueError('未知命令')
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        if isinstance(result, dict) and any(f.get('status') in {'BLOCKED', 'CONFLICT'} for f in result.get('figures', [])):
            return 1
        return 0
    except (ValueError, OSError, ImportError) as exc:
        print(json.dumps({'status': 'BLOCKED', 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())

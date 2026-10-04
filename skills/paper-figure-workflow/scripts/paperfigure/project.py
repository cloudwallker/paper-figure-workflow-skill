"""Atomic project state, dependency freshness and recoverable figure builds."""
from __future__ import annotations

import copy
import datetime
import os
import re
import shutil
import uuid
from pathlib import Path

from .contracts import (LAYERS, assign_numbers, dependencies, figure_spec, input_paths,
                        topological_order, validate_cycles, validate_spec)
from .io import file_hash, object_hash, read_json, resolve_input, resolve_output, write_json


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def load_project(root: Path) -> dict:
    project = read_json(Path(root) / 'project.json')
    if project.get('schema_version') != 1:
        raise ValueError('不支持的项目格式')
    return project


def _save(root: Path, project: dict) -> dict:
    assign_numbers(project)
    project['updated_at'] = now()
    _completion(root, project)
    write_json(Path(root) / 'project.json', project)
    return project


def init_project(root: Path, title: str, profile: dict | None = None) -> dict:
    root = Path(root).resolve()
    if (root / 'project.json').exists():
        raise ValueError('项目已经存在，不覆盖已有状态')
    root.mkdir(parents=True, exist_ok=True)
    for name in ('inputs', 'build', 'reviews', 'delivery'):
        (root / name).mkdir(exist_ok=True)
    return _save(root, {'schema_version': 1, 'project_id': uuid.uuid4().hex, 'title': title,
        'created_at': now(), 'theme': {'font_family': 'Microsoft YaHei' if os.name == 'nt' else 'DejaVu Sans', 'font_size': 9},
        'profile': profile or {'name': 'generic', 'verified': False, 'dpi': 300},
        'materials': [], 'claims': [], 'figures': [], 'reviews': [],
        'documents': {'status': 'STALE'}, 'packages': [], 'completion': {}})


def _get(project: dict, ident: str) -> dict:
    return next((f for f in project['figures'] if f['id'] == ident), None) or _absent(ident)


def _absent(ident):
    raise ValueError('未知图件: ' + ident)


def add_figure(root: Path, spec: dict) -> dict:
    project = load_project(root)
    spec = copy.deepcopy(spec)
    spec.setdefault('role', 'main')
    validate_spec(root, spec)
    if any(f['id'] == spec['id'] for f in project['figures']):
        raise ValueError('图件ID已存在: ' + spec['id'])
    spec.update(status='PLANNED', history=[], confirmations={}, attempts=0, revision_log=[])
    candidate = project['figures'] + [spec]
    validate_cycles(candidate)
    project['figures'] = candidate
    _stale_documents(project)
    return _save(root, project)


def _stale_documents(project: dict) -> None:
    project.setdefault('documents', {})['status'] = 'STALE'
    for package in project.get('packages', []):
        package['status'] = 'STALE'


def reorder_figures(root: Path, order: list[str]) -> dict:
    project = load_project(root)
    mapping = {f['id']: f for f in project['figures']}
    if len(order) != len(mapping) or set(order) != set(mapping):
        raise ValueError('顺序必须恰好包含全部稳定图件ID')
    project['figures'] = [mapping[ident] for ident in order]
    _stale_documents(project)
    return _save(root, project)


def _fingerprint(root: Path, project: dict, figure: dict, discovered=True) -> str:
    dep_info = {}
    for ident in dependencies(figure):
        dependency = _get(project, ident)
        artifact = dependency.get('artifact', {})
        actual = {name: file_hash(resolve_input(root, path)) for name, path in artifact.get('exports', {}).items()}
        dep_info[ident] = {'status': dependency['status'], 'build_id': artifact.get('build_id'), 'hashes': actual}
    paths = set(input_paths(figure))
    if discovered:
        paths.update(figure.get('discovered_inputs', []))
    sources = {path: file_hash(resolve_input(root, path)) for path in sorted(paths)}
    runtime = {p.name: file_hash(p) for p in Path(__file__).parent.glob('*.py')}
    return object_hash({'spec': figure_spec(figure), 'theme': project['theme'], 'runtime': runtime,
                        'profile': project['profile'], 'sources': sources, 'dependencies': dep_info})


def _artifact_modified(root: Path, figure: dict) -> bool:
    artifact = figure.get('artifact', {})
    for name, path in artifact.get('exports', {}).items():
        try:
            if file_hash(resolve_input(root, path)) != artifact.get('hashes', {}).get(name):
                return True
        except ValueError:
            return True
    for path, digest in artifact.get('protected_files', {}).items():
        try:
            if file_hash(resolve_input(root, path)) != digest:
                return True
        except ValueError:
            return True
    return False


def _stale_figure(figure: dict, status='STALE') -> None:
    figure['status'] = status
    for check in figure.get('confirmations', {}).values():
        check['status'] = 'STALE'


def _refresh(root: Path, project: dict) -> dict:
    try:
        ordered = topological_order(project['figures'])
    except ValueError:
        ordered = [f['id'] for f in project['figures']]
    for ident in ordered:
        figure = _get(project, ident)
        if not figure.get('artifact'):
            continue
        if _artifact_modified(root, figure):
            _stale_figure(figure, 'CONFLICT')
            figure['build_error'] = '导出文件已修改或缺失；先恢复文件或显式采用人工编辑'
            _stale_documents(project)
            continue
        try:
            digest = _fingerprint(root, project, figure)
        except ValueError as exc:
            digest = None
            figure['build_error'] = str(exc)
        if digest != figure.get('fingerprint'):
            manual = figure.get('artifact', {}).get('manual_edit')
            approved = digest and figure.get('manual_rebuild_approval', {}).get('fingerprint') == digest
            _stale_figure(figure, 'CONFLICT' if manual and not approved else 'STALE')
            if manual and not approved:
                figure['build_error'] = '已接受人工源；新输入/规格需要移植这些修改，或明确批准保留旧版本后重绘'
            _stale_documents(project)
    if any(package.get('status') == 'CURRENT' for package in project.get('packages', [])):
        from .qa import package_fingerprint
        current = package_fingerprint(root, project)
        for package in project['packages']:
            if package.get('status') == 'CURRENT' and package.get('source_fingerprint') != current:
                package['status'] = 'STALE'
    return project


def refresh(root: Path) -> dict:
    return _save(root, _refresh(root, load_project(root)))


def _portable(root: Path, result: dict) -> dict:
    def normalize(value):
        if isinstance(value, dict):
            return {key: normalize(item) for key, item in value.items()}
        if isinstance(value, list):
            return [normalize(item) for item in value]
        if isinstance(value, str):
            candidate = Path(value)
            if candidate.is_absolute() and candidate.resolve().is_relative_to(Path(root).resolve()):
                return candidate.resolve().relative_to(Path(root).resolve()).as_posix()
        return value
    result = normalize(copy.deepcopy(result))
    # Only artifact locations are executable contracts. Metadata can retain provenance such as font names.
    for name, location in result.get('exports', {}).items():
        path = (Path(root) / location).resolve()
        if not path.is_relative_to(Path(root).resolve()) or not path.is_file():
            raise ValueError('产物必须实际存在于论文项目中: ' + name)
        result['exports'][name] = path.relative_to(Path(root).resolve()).as_posix()
    return result


def _render(spec: dict, root: Path, out: Path, theme: dict) -> dict:
    if spec['type'] == 'plot':
        from .plotting import render_plot
        return render_plot(spec, root, out, theme)
    if spec['type'] == 'diagram':
        from .graphics import render_diagram
        return render_diagram(spec, root, out, theme)
    if spec['type'] == 'image':
        from .images import standardize_image
        return standardize_image(spec, root, out, theme)
    if spec['type'] == 'composition':
        from .composition import compose_figure
        artifacts = {f['id']: f['artifact'] for f in load_project(root)['figures'] if f.get('artifact')}
        # The renderer's input contract expects actual file locations.
        for artifact in artifacts.values():
            artifact['exports'] = {name: str(resolve_input(root, path)) for name, path in artifact['exports'].items()}
        return compose_figure(spec, root, out, theme, artifacts)
    if spec['type'] == 'ai':
        from .ai import render_accepted
        return render_accepted(spec, root, out, theme)
    if spec['type'] == 'external':
        from .external import render_external
        return render_external(spec, root, out, theme)
    raise ValueError('不支持的类型')


def _freeze_original(root: Path, out: Path, artifact: dict) -> None:
    frozen = out / '._original'
    files = [path for path in out.rglob('*') if path.is_file() and frozen not in path.parents]
    for path in files:
        target = frozen / path.relative_to(out)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    artifact['original_snapshot'] = frozen.relative_to(root).as_posix()
    artifact['protected_files'] = {p.relative_to(root).as_posix(): file_hash(p) for p in out.rglob('*') if p.is_file()}


def build_project(root: Path, only: list[str] | None = None) -> dict:
    root = Path(root).resolve()
    project = _refresh(root, load_project(root))
    ordered = topological_order(project['figures'], only)
    for ident in ordered:
        figure = _get(project, ident)
        if figure['status'] in {'BUILT', 'CONFLICT'}:
            continue
        if any(_get(project, dep)['status'] != 'BUILT' for dep in dependencies(figure)):
            figure.update(status='BLOCKED', build_error='依赖图件尚未构建或待处理人工修改')
            _save(root, project)
            continue
        build_id = now().replace(':', '').replace('.', '') + '-' + uuid.uuid4().hex[:8]
        out = root / 'build' / ident / build_id
        figure.update(status='BUILDING', build_started=now(), attempts=figure.get('attempts', 0) + 1)
        _save(root, project)  # Recovery checkpoint before any expensive or external work.
        try:
            fingerprint = _fingerprint(root, project, figure, discovered=False)
            result = _portable(root, _render(figure_spec(figure), root, out, project['theme']))
            if fingerprint != _fingerprint(root, project, figure, discovered=False):
                raise ValueError('输入在构建过程中发生变化，请重试稳定快照')
            dynamic = []
            for source in result.get('inputs', []):
                path = source.get('path') if isinstance(source, dict) else source
                if not path:
                    continue
                actual = file_hash(resolve_input(root, path))
                recorded = source.get('sha256', source.get('hash')) if isinstance(source, dict) else None
                if recorded and actual != recorded:
                    raise ValueError('发现的关联输入在渲染过程中发生变化: ' + path)
                dynamic.append(path)
            figure['discovered_inputs'] = sorted(set(dynamic))
            fingerprint = _fingerprint(root, project, figure)
            result.update(build_id=build_id, created_at=now(), fingerprint=fingerprint)
            result['spec'] = figure_spec(figure)
            result['hashes'] = {name: file_hash(resolve_input(root, path)) for name, path in result['exports'].items()}
            _freeze_original(root, out, result)
            if figure.get('artifact'):
                figure['history'].append({'artifact': figure['artifact'], 'spec': figure['artifact'].get('spec', figure_spec(figure)), 'saved_at': now()})
            figure.update(artifact=result, fingerprint=fingerprint, status='BUILT', build_error=None, confirmations={})
            _stale_documents(project)
        except Exception as exc:
            figure.update(status='BLOCKED', build_error=str(exc))
        _save(root, project)
    return _save(root, project)


def confirm(root: Path, figure_id: str, layer: str, evidence: str, actor: str = 'author') -> dict:
    if layer not in LAYERS or actor not in {'author', 'agent', 'automatic'}:
        raise ValueError('确认层级或角色无效')
    if not str(evidence).strip() or re.fullmatch(r'\s*(na|n/a|none|不适用|通过|pass)\s*', str(evidence), re.I):
        raise ValueError('确认需要可追踪依据，不能用NA或空结论跳过')
    if layer == 'science' and actor != 'author':
        raise ValueError('科学合理性必须由作者或明确授权的领域专家确认')
    project = _refresh(root, load_project(root))
    figure = _get(project, figure_id)
    if figure['status'] != 'BUILT':
        raise ValueError('只能确认当前已构建且未失效的图件')
    figure['confirmations'][layer] = {'status': 'PASS', 'actor': actor, 'evidence': evidence,
        'fingerprint': figure['fingerprint'], 'artifact_hash': object_hash(figure['artifact']['hashes']), 'at': now()}
    return _save(root, project)


def revise(root: Path, figure_id: str, changes: dict, reason: str) -> dict:
    if not reason.strip() or set(changes) & {'id', 'artifact', 'history', 'status', 'fingerprint', 'confirmations', 'display_number'}:
        raise ValueError('修改需要理由，不能修改稳定ID或内部状态')
    project = load_project(root)
    figure = _get(project, figure_id)
    previous = figure_spec(figure)
    candidate = dict(figure, **copy.deepcopy(changes))
    validate_spec(root, candidate)
    candidate.setdefault('revision_log', []).append({'at': now(), 'reason': reason, 'before': previous, 'changes': changes})
    _stale_figure(candidate)
    project['figures'][project['figures'].index(figure)] = candidate
    validate_cycles(project['figures'])
    _stale_documents(project)
    return _save(root, _refresh(root, project))


def adopt_edit(root: Path, figure_id: str, evidence: str) -> dict:
    if not evidence.strip():
        raise ValueError('采用人工编辑需要说明依据')
    root = Path(root).resolve()
    project = _refresh(root, load_project(root))
    figure = _get(project, figure_id)
    if not figure.get('artifact'):
        raise ValueError('尚无产物可采用')
    if figure['status'] != 'CONFLICT' or _fingerprint(root, project, figure) != figure.get('fingerprint'):
        raise ValueError('采用只适用于同一输入与规格的人工修改；旧图不能绑定到新数据或新规格')
    old = copy.deepcopy(figure['artifact'])
    old_folder = resolve_input(root, next(iter(old['exports'].values()))).parent
    snapshot = resolve_output(root, old.get('original_snapshot', ''))
    if not snapshot.is_dir():
        raise ValueError('缺少编辑前快照；请先保留当前修改并通过受控重建创建可恢复版本')
    old_prefix = old_folder.relative_to(root).as_posix()
    new_folder = root / 'build' / figure_id / ('manual-' + uuid.uuid4().hex)
    shutil.copytree(old_folder, new_folder, ignore=shutil.ignore_patterns('._original'))
    new_prefix = new_folder.relative_to(root).as_posix()
    def relocated(value):
        if isinstance(value, dict):
            return {relocated(k): relocated(v) for k, v in value.items()}
        if isinstance(value, list):
            return [relocated(v) for v in value]
        if isinstance(value, str) and value.startswith(old_prefix + '/'):
            return new_prefix + value[len(old_prefix):]
        return value
    artifact = relocated(copy.deepcopy(old))
    # Save the edited version first, then restore the original version from its frozen snapshot.
    for path in snapshot.rglob('*'):
        if path.is_file():
            target = old_folder / path.relative_to(snapshot)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
    figure['history'].append({'artifact': old, 'spec': old.get('spec', figure_spec(figure)), 'saved_at': now()})
    # Every export must be supplied together; caller must regenerate PDF/PNG after editing SVG.
    hashes = {name: file_hash(resolve_input(root, path)) for name, path in artifact['exports'].items()}
    artifact['previous_hashes'] = artifact['hashes']
    artifact['hashes'] = hashes
    artifact.update(build_id=new_folder.name, created_at=now())
    _freeze_original(root, new_folder, artifact)
    artifact['manual_edit'] = {'at': now(), 'evidence': evidence}
    figure['artifact'] = artifact
    figure.update(status='BUILT', build_error=None, confirmations={})
    figure['fingerprint'] = _fingerprint(root, project, figure)
    artifact['fingerprint'] = figure['fingerprint']
    for check in artifact.get('checks', []):
        check['status'] = 'UNVERIFIED'
    _stale_documents(project)
    return _save(root, _refresh(root, project))


def restore_revision(root: Path, figure_id: str, build_id: str) -> dict:
    project = load_project(root)
    figure = _get(project, figure_id)
    version = next((v for v in figure['history'] if v['artifact']['build_id'] == build_id), None)
    if version is None:
        raise ValueError('找不到该历史构建')
    for path in version['artifact']['exports'].values():
        resolve_input(root, path)
    current = copy.deepcopy(figure['artifact'])
    figure['artifact'] = copy.deepcopy(version['artifact'])
    figure['fingerprint'] = figure['artifact']['fingerprint']
    figure['history'].append({'artifact': current, 'spec': figure_spec(figure), 'saved_at': now()})
    _stale_figure(figure)
    _stale_documents(project)
    return _save(root, _refresh(root, project))


def approve_rebuild(root: Path, figure_id: str, evidence: str) -> dict:
    """Explicitly retain the accepted manual version and rerender changed inputs."""
    if not evidence.strip() or re.fullmatch(r'\s*(NA|N/A|pass|通过)\s*', evidence, re.I):
        raise ValueError('批准重绘需要说明旧人工修改如何保存或移植')
    project = _refresh(root, load_project(root))
    figure = _get(project, figure_id)
    if not figure.get('artifact', {}).get('manual_edit') or figure['status'] != 'CONFLICT' or _artifact_modified(root, figure):
        raise ValueError('仅能批准输入/规格变化引起的已接受人工版本冲突；先采用未归档的文件编辑')
    figure['manual_rebuild_approval'] = {'fingerprint': _fingerprint(root, project, figure), 'evidence': evidence, 'at': now()}
    figure['revision_log'].append({'at': now(), 'reason': evidence, 'action': 'approved_rerender_preserving_manual_history'})
    return _save(root, _refresh(root, project))


def _completion(root: Path, project: dict) -> None:
    figures = project['figures']
    built = bool(figures) and all(f['status'] == 'BUILT' for f in figures)
    confirmed = built and all(all(f.get('confirmations', {}).get(layer, {}).get('status') == 'PASS'
                                 for layer in ('science', 'visual', 'technical')) for f in figures)
    project['completion'] = {'review': built, 'figures': False, 'manuscript': False, 'submission': False}
    if built and project.get('documents', {}).get('artifact'):
        from .qa import audit_project
        measured = audit_project(root, project)
        project['qa_report'] = measured
        project['completion'] = measured['completion']

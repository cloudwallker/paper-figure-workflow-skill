"""Stable reviewer comments, validated bindings and evidence-linked changes."""
from __future__ import annotations
import copy
import re
from pathlib import Path

from . import project as state
from .io import write_json

STATUSES = {'open', 'addressed', 'resolved', 'needs_author', 'wontfix'}


def _items(p):
    result = []
    for record in p.get('reviews', []):
        if 'items' in record and isinstance(record['items'], list):
            result.extend(record['items'])
        else:
            result.append(record)
    return result


def review_queue(root, figure_id=None, status=None, counts_only=False):
    project = state.load_project(root)
    if figure_id is not None and figure_id not in {f['id'] for f in project['figures']}:
        raise ValueError('未知图件')
    rows = (item for item in _items(project)
            if (status is None or item.get('status', 'open') == status)
            and (figure_id is None or figure_id in item.get('figure_ids', [])))
    if not counts_only:
        return {'items': list(rows)}
    counts = {key: 0 for key in sorted(STATUSES)}
    for item in rows:
        key = item.get('status', 'open')
        if key not in STATUSES:
            raise ValueError('未知的审稿意见状态')
        counts[key] += 1
    return {'total': sum(counts.values()), 'by_status': counts}


def _save_reports(root, p):
    write_json(Path(root) / 'reviews/revision-report.json', p['reviews'])
    lines = ['# 审稿意见与返修差异', '']
    for item in p['reviews']:
        lines += ['## ' + item['id'], '', str(item.get('comment', '')), '',
                  '图件：' + ', '.join(item['figure_ids']), '状态：' + item['status'],
                  '依据：' + str(item.get('evidence', '待处理')), '']
        for change in item.get('changes', []):
            lines += ['- ' + change['figure_id'] + '；当前构建 ' + str(change.get('build_id')) +
                      '；修改字段 ' + ', '.join(change['revision']['changes'])]
        lines += ['']
    (Path(root) / 'reviews/revision-report.md').write_text('\n'.join(lines), encoding='utf-8')


def register_review(root: Path, review) -> dict:
    p = state.load_project(root)
    known = {f['id'] for f in p['figures']}
    incoming = review.get('items', [review]) if isinstance(review, dict) else review
    if not isinstance(incoming, list) or not incoming:
        raise ValueError('review需要非空意见列表')
    existing = {item['id']: item for item in _items(p) if item.get('id')}
    batch_ids = set()
    for raw in incoming:
        if not isinstance(raw, dict):
            raise ValueError('每条审稿意见必须是对象')
        item = copy.deepcopy(raw)
        ident = item.get('id', '')
        bindings = item.get('figure_ids', [])
        comment = item.get('comment')
        if (not isinstance(ident, str) or not re.fullmatch(r'[A-Z][A-Z0-9_-]{1,31}', ident)
                or not isinstance(comment, str) or not comment.strip()):
            raise ValueError('意见需要稳定ID与原始文字')
        if not isinstance(bindings, list) or not bindings or any(
                not isinstance(binding, str) or binding not in known for binding in bindings):
            raise ValueError('审稿意见必须绑定当前已登记图件，不能引用悬空ID')
        if ident in batch_ids:
            raise ValueError('同一批次中意见 ID 重复，请合并后重新导入')
        batch_ids.add(ident)
        # Computed revision fields come only from this project's history.
        if {'changes', 'history', 'received_at', 'updated_at'} & item.keys():
            raise ValueError('请仅导入原始意见，修订记录和时间戳由项目生成')
        item['figure_ids'] = list(dict.fromkeys(bindings))
        if item.get('status', 'open') not in ('open', 'needs_author'):
            raise ValueError('导入意见不能直接宣称处理完成；用update-review附实际差异和依据')
        previous = existing.get(ident)
        history = copy.deepcopy(previous.get('history', [])) if previous else []
        if previous:
            history.append({k: v for k, v in previous.items() if k != 'history'})
        item.update(status=item.get('status', 'open'), received_at=state.now(), history=history)
        existing[ident] = item
    p['reviews'] = list(existing.values())
    _save_reports(root, p)
    return state._save(root, p)


def update_review(root: Path, review_id: str, status: str, evidence: str) -> dict:
    if status not in STATUSES or not evidence.strip():
        raise ValueError('意见处理状态无效或缺依据')
    p = state.refresh(root)
    p['reviews'] = _items(p)
    item = next((item for item in p['reviews'] if item.get('id') == review_id), None)
    if item is None:
        raise ValueError('未知审稿意见')
    changes = []
    for ident in item['figure_ids']:
        figure = state._get(p, ident)
        revisions = [entry for entry in figure.get('revision_log', []) if re.search(
            r'(?<![A-Z0-9_-])' + re.escape(review_id) + r'(?![A-Z0-9_-])', entry.get('reason', ''))]
        changes += [{'figure_id': ident, 'build_id': figure.get('artifact', {}).get('build_id'),
                     'revision': revision, 'status': figure['status']} for revision in revisions]
        if status in {'addressed', 'resolved'} and (not revisions or figure['status'] != 'BUILT'):
            raise ValueError('尚无绑定该意见的实际修订与当前构建: ' + ident)
        if status == 'resolved':
            from .qa import _confirmation
            layers = ['visual', 'technical'] + (['science'] if item.get('category') == 'science' else [])
            if not all(_confirmation(figure, layer)[0] for layer in layers):
                raise ValueError('修改已做，但实际审查或作者科学确认尚未完成: ' + ident)
    item.setdefault('history', []).append({k: copy.deepcopy(v) for k, v in item.items() if k != 'history'})
    item.update(status=status, evidence=evidence, changes=changes, updated_at=state.now())
    _save_reports(root, p)
    return state._save(root, p)

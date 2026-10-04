"""Import a real, reviewed final document render with current-source binding.

The caller supplies the renderer's provenance and visual judgments. This module
measures the supplied PDF and checks hashes/coverage; it does not render DOCX or
invent author scientific confirmation.
"""
from __future__ import annotations
import re
import shutil
from pathlib import Path

from . import project as state
from .io import file_hash, read_json, resolve_input, resolve_output, write_json


def verify_manuscript(root: Path, evidence_file: Path, note: str) -> dict:
    from .pdf_backend import open_pdf, Rect
    from .cli import document_fingerprint
    from .qa import document_freshness
    root = Path(root).resolve()
    p = state.refresh(root)
    if not note.strip():
        raise ValueError('需要具体最终检查说明')
    if document_freshness(root, p)[0] != 'PASS':
        raise ValueError('稿件副本或图件已过时，先重新生成当前版本')
    record = read_json(evidence_file)
    route = record.get('route')
    key = {'docx': 'docx', 'latex': 'latex'}.get(route)
    if not key or record.get('source_export') != key:
        raise ValueError('证据route/source_export不一致或无效')
    if record.get('reviewer') not in {'author', 'agent'} or not str(record.get('renderer', '')).strip():
        raise ValueError('需要真实渲染器和审阅角色')
    artifact = p['documents']['artifact']
    source = resolve_input(root, artifact['exports'].get(key, ''))
    if file_hash(source) != record.get('source_sha256'):
        raise ValueError('证据不属于当前稿件源')
    pdf = resolve_input(root, record.get('rendered_pdf', ''))
    if file_hash(pdf) != record.get('rendered_sha256'):
        raise ValueError('渲染PDF版本已变化')
    expected_ids = {f['id'] for f in p['figures'] if f.get('role', 'main') != 'panel'}
    captions = record.get('captions_review', {})
    if set(captions) != expected_ids or not all(str(v).strip() for v in captions.values()):
        raise ValueError('所有主图/补充图需要当前图注逐项复核记录')
    required = {'readability', 'panel_order', 'references', 'physical_size'}
    if not required <= set(record.get('checks', {})) or not all(str(record['checks'][k]).strip() for k in required):
        raise ValueError('需要实际可读性、面板顺序、引用与嵌入尺寸审查')
    images, text, placements = 0, '', []
    with open_pdf(pdf) as rendered:
        expected_pages = list(range(1, len(rendered) + 1))
        if not expected_pages or sorted(record.get('reviewed_pages', [])) != expected_pages:
            raise ValueError('必须查看渲染稿的全部页面，不是抽查')
        for page_number, page in enumerate(rendered, 1):
            text += page.get_text() + '\n'
            for image in page.get_image_info():
                images += 1
                bbox = Rect(image['bbox'])
                if not page.rect.contains(bbox) or bbox.width <= 0 or bbox.height <= 0:
                    raise ValueError('最终图片越界或嵌入几何无效')
                dpi = image['effective_dpi']
                if dpi is None:
                    raise ValueError('最终稿件图片变换的有效DPI尚不可核实')
                minimum = float(p.get('profile', {}).get('dpi', 300))
                if min(dpi) < minimum * .99:
                    raise ValueError('最终稿件中图片的有效DPI低于已声明规格')
                placements.append({'page': page_number, 'bbox_pt': list(bbox), 'dpi': dpi})
    mapping = artifact.get('metadata', {}).get('figure_map', {})
    for ident, entry in mapping.items():
        label = str(entry['label'])
        pattern = re.escape(label).replace(r'\ ', r'\s+') + r'(?!\d)'
        if not re.search(pattern, text):
            raise ValueError('渲染PDF缺少当前图件引用或caption编号: ' + ident)
    if route == 'docx' and images < len(expected_ids):
        raise ValueError('DOCX最终渲染未包含全部主图/补充图')
    saved_dir = root / 'reviews' / 'manuscript' / (state.now().replace(':', '').replace('.', ''))
    saved_dir.mkdir(parents=True, exist_ok=True)
    frozen_pdf = saved_dir / 'rendered.pdf'
    shutil.copy2(pdf, frozen_pdf)
    record.update(rendered_pdf=frozen_pdf.relative_to(root).as_posix(), rendered_sha256=file_hash(frozen_pdf),
        source_path=source.relative_to(root).as_posix(), imported_at=state.now(), note=note,
        measured={'page_count': len(expected_pages), 'image_count': images, 'placements': placements},
        source_fingerprint=artifact['fingerprint'])
    record_path = saved_dir / 'evidence.json'
    write_json(record_path, record)
    verification = {'path': record_path.relative_to(root).as_posix(), 'sha256': file_hash(record_path),
                    'route': route, 'source_sha256': file_hash(source), 'rendered_pdf': record['rendered_pdf'],
                    'rendered_sha256': record['rendered_sha256']}
    artifact.setdefault('verification_records', []).append(verification)
    codes = {'DOCX_RENDER' if route == 'docx' else 'LATEX_COMPILE', 'CAPTION_FACTS'}
    for check in artifact['checks']:
        if check['code'] in codes:
            check.update(status='PASS', evidence={'record': verification, 'reviewer': record['reviewer'],
                'scope': 'supplied actual render, measured placement, complete page/figure/caption review'})
    artifact['protected_files'].update({path.relative_to(root).as_posix(): file_hash(path)
                                       for path in saved_dir.rglob('*') if path.is_file()})
    p['documents']['status'] = 'VERIFIED'
    artifact['fingerprint'] = document_fingerprint(root, p)
    return state._save(root, p)

"""Portable file and artifact boundaries; no project state mutation."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path, PureWindowsPath


def read_json(path: Path) -> dict:
    with Path(path).open(encoding="utf-8-sig") as handle:
        return json.load(handle)


def write_json(path: Path, value: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def object_hash(value: dict) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")).hexdigest()


def _contained(root: Path, relative_path: str) -> Path:
    value = str(relative_path).replace("\\", "/")
    if not value or Path(value).is_absolute() or PureWindowsPath(value).is_absolute() or PureWindowsPath(value).drive:
        raise ValueError("路径必须是项目中的相对路径")
    target = (Path(root) / value).resolve()
    if not target.is_relative_to(Path(root).resolve()):
        raise ValueError("路径不能越过项目目录")
    return target


def resolve_input(project_dir: Path, relative_path: str) -> Path:
    target = _contained(project_dir, relative_path)
    if not target.is_file():
        raise ValueError("输入文件不存在: " + str(relative_path))
    return target


def resolve_output(out_dir: Path, relative_path: str) -> Path:
    return _contained(out_dir, relative_path)


def export_svg(svg_path: Path, out_dir: Path, width_mm: float, dpi: int = 300) -> dict:
    from .export import export_svg as implementation
    return implementation(svg_path, out_dir, width_mm, dpi)


def artifact_result(kind: str, out_dir: Path, exports: dict, metadata: dict, checks: list) -> dict:
    return {
        "kind": kind,
        "exports": {name: str(path) for name, path in exports.items()},
        "metadata": metadata,
        "checks": list(checks),
        "editable": {},
        "inputs": [],
    }


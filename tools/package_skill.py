"""Build a portable Skill ZIP from an explicit, privacy-filtered file inventory."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile
import zipfile


NAME = "paper-figure-workflow"
EXCLUDED = {".git", ".venv", "venv", ".tools", ".cache", "__pycache__", "inputs", "build", "artifacts", "projects", "private", "sessions", "logs"}
ROOT_FILES = {"SKILL.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "README.md", "requirements.txt", "requirements-lock.txt", "requirements-py311-lock.txt", "requirements-py312-lock.txt"}
EXTENSIONS = {"scripts": {".py"}, "references": {".md", ".json"}, "agents": {".yaml", ".yml"}, "assets": {".json", ".svg", ".drawio", ".png"}, "schemas": {".json"}}
SECRET_PATTERNS = [re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
                   re.compile(rb"gh[pousr]_[A-Za-z0-9]{32,}"),
                   re.compile(rb"github_pat_[A-Za-z0-9_]{40,}"),
                   re.compile(rb"AKIA[A-Z0-9]{16}"),
                   re.compile(rb"sk-(?:proj-)?[A-Za-z0-9_-]{32,}")]


def inventory(source: Path) -> dict[str, dict]:
    """Never include paper inputs, caches, environment files or linked external files."""
    source = source.resolve(strict=True)
    result = {}
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        parts = relative.parts
        if any(part.lower() in EXCLUDED or part.lower().startswith(".env") for part in parts):
            continue
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError(f"Linked files are not distributable: {relative.as_posix()}")
        if not path.is_file():
            continue
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(source):
            raise ValueError("Distribution input escaped the Skill directory")
        allowed = (len(parts) == 1 and parts[0] in ROOT_FILES) or (parts[0] in EXTENSIONS and path.suffix.lower() in EXTENSIONS[parts[0]])
        if not allowed:
            continue
        payload = path.read_bytes()
        if any(pattern.search(payload) for pattern in SECRET_PATTERNS):
            raise ValueError(f"Potential secret in distributable file: {relative.as_posix()} (value withheld)")
        result[relative.as_posix()] = {"sha256": hashlib.sha256(payload).hexdigest(), "size": len(payload)}
    for required in ("SKILL.md", "scripts/workflow.py", "scripts/paperfigure/__init__.py", "LICENSE", "THIRD_PARTY_NOTICES.md", "requirements.txt"):
        if required not in result:
            raise ValueError(f"Required Skill file is missing: {required}")
    return result


def package_skill(source: Path, archive: Path, installer: Path | None = None) -> dict:
    source = Path(source).resolve(strict=True)
    archive = Path(archive).resolve()
    installer = Path(installer) if installer else Path(__file__).resolve().parents[1] / "install.ps1"
    if archive.is_relative_to(source):
        raise ValueError("Write the release outside the Skill source directory")
    if not installer.is_file():
        raise ValueError("PowerShell installer is missing")
    files = inventory(source)
    version_match = re.search(r'__version__\s*=\s*[\'"]([^\'"]+)[\'"]', (source / "scripts/paperfigure/__init__.py").read_text(encoding="utf-8"))
    if not version_match:
        raise ValueError("Skill version metadata is missing")
    manifest = {"schema_version": 1, "name": NAME, "skill_version": version_match.group(1), "files": files,
                "includes_paper_inputs": False, "includes_python_runtime": False, "includes_inkscape": False}
    installer_bytes = installer.read_bytes()
    if any(pattern.search(installer_bytes) for pattern in SECRET_PATTERNS):
        raise ValueError("Potential secret in installer (value withheld)")
    archive.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    previous_archive = None
    try:
        with tempfile.NamedTemporaryFile(dir=archive.parent, suffix=".zip.tmp", delete=False) as handle:
            temporary = Path(handle.name)
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as release:
            def put(name: str, payload: bytes):
                entry = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                entry.compress_type = zipfile.ZIP_DEFLATED
                entry.external_attr = 0o100644 << 16
                release.writestr(entry, payload)
            put("install.ps1", installer_bytes)
            for relative, expected in files.items():
                payload = (source / relative).read_bytes()
                if hashlib.sha256(payload).hexdigest() != expected["sha256"]:
                    raise ValueError("Skill source changed while packaging; retry after edits finish")
                put(f"{NAME}/{relative}", payload)
            put(f"{NAME}/distribution-manifest.json", (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        if archive.exists():
            old_payload = archive.read_bytes()
            old_hash = hashlib.sha256(old_payload).hexdigest()
            new_hash = hashlib.sha256(temporary.read_bytes()).hexdigest()
            if old_hash != new_hash:
                history = (archive.parent / ".history" / archive.stem).resolve()
                if not history.is_relative_to(archive.parent):
                    raise ValueError("Release history escaped the selected output directory")
                history.mkdir(parents=True, exist_ok=True)
                backup = history / (old_hash + ".zip")
                if backup.exists():
                    if hashlib.sha256(backup.read_bytes()).hexdigest() != old_hash:
                        raise ValueError("Existing release history hash does not match; old release retained")
                else:
                    with backup.open("xb") as handle:
                        handle.write(old_payload)
                previous_archive = {"path": str(backup), "sha256": old_hash}
        temporary.replace(archive)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()
    return dict(manifest, archive=str(archive), sha256=hashlib.sha256(archive.read_bytes()).hexdigest(), previous_archive=previous_archive)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Package only the self-contained PaperFigure Skill")
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1] / "skills" / NAME)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = package_skill(args.source, args.out)
    except (OSError, ValueError) as exc:
        parser.exit(2, str(exc) + "\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

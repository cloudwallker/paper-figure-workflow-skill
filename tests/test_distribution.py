"""Real distribution boundary tests, including PowerShell installer execution."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1]
POWERSHELL = shutil.which("pwsh") or shutil.which("powershell") or shutil.which("powershell.exe")


class DistributionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="paperfigure-distribution-")
        self.work = Path(self.temp.name) / "中文 路径"
        self.work.mkdir()
        self.source = self.work / "源技能"
        self.source.mkdir()
        (self.source / "SKILL.md").write_text("---\nname: paper-figure-workflow\ndescription: Test complete-paper figures.\n---\n\nFixture.\n", encoding="utf-8")
        shutil.copytree(ROOT / "skills/paper-figure-workflow/scripts", self.source / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        (self.source / "references").mkdir()
        (self.source / "references/backend.md").write_text("Self-contained reference.\n", encoding="utf-8")
        (self.source / "agents").mkdir()
        (self.source / "agents/openai.yaml").write_text('interface:\n  display_name: "PaperFigure"\n', encoding="utf-8")
        for name in ("LICENSE", "THIRD_PARTY_NOTICES.md", "requirements.txt"):
            (self.source / name).write_text("Fixture metadata.\n", encoding="utf-8")
        self.destination = self.work / "用户 skills"

    def tearDown(self):
        self.temp.cleanup()

    def package_module(self):
        path = ROOT / "tools/package_skill.py"
        self.assertTrue(path.is_file(), "Missing self-contained packaging implementation")
        spec = importlib.util.spec_from_file_location("paperfigure_package", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def install(self, *options, destination=None, source=None):
        self.assertTrue((ROOT / "install.ps1").is_file(), "Missing PowerShell Skill installer")
        self.assertIsNotNone(POWERSHELL, "PowerShell is required to exercise the Windows installer")
        return subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "install.ps1"),
                               "-Source", str(source or self.source), "-Destination", str(destination or self.destination),
                               "-Python", sys.executable, *options], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120)

    def installed(self):
        return self.destination / "paper-figure-workflow"

    def test_package_contains_only_self_contained_skill_and_installer(self):
        # A recursive repository-copy regression would leak these files.
        for relative in ("inputs/patient.csv", ".env", ".venv/python.exe", ".tools/backend.exe", "artifacts/private.json", "scripts/__pycache__/module.pyc"):
            target = self.source / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("private fixture only", encoding="utf-8")
        archive = self.work / "发布 包.zip"
        result = self.package_module().package_skill(self.source, archive, ROOT / "install.ps1")
        self.assertEqual(result["name"], "paper-figure-workflow")
        with zipfile.ZipFile(archive) as handle:
            members = handle.namelist()
            self.assertIn("install.ps1", members)
            self.assertIn("paper-figure-workflow/scripts/workflow.py", members)
            self.assertIn("paper-figure-workflow/LICENSE", members)
            self.assertFalse(any(token in name for name in members for token in ("patient", ".env", ".venv", ".tools", "private", "__pycache__")))
            handle.extractall(self.work / "移到新目录")
        script = self.work / "移到新目录/paper-figure-workflow/scripts/workflow.py"
        paper = self.work / "独立 论文"
        run = subprocess.run([sys.executable, "-X", "utf8", str(script), "init", str(paper), "--title", "安装后论文"], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads((paper / "project.json").read_text(encoding="utf-8"))["title"], "安装后论文")

    def test_package_rejects_secret_in_allowed_runtime_without_echoing_it(self):
        candidate = "ghp_" + "x" * 36
        (self.source / "scripts/local.py").write_text("TOKEN = " + repr(candidate), encoding="utf-8")
        archive = self.work / "blocked.zip"
        with self.assertRaises(ValueError) as caught:
            self.package_module().package_skill(self.source, archive, ROOT / "install.ps1")
        self.assertNotIn(candidate, str(caught.exception))
        self.assertFalse(archive.exists())

    def test_evidence_schema_is_present_after_release_and_install(self):
        schema = self.source / 'schemas/manuscript-evidence.schema.json'
        schema.parent.mkdir()
        schema.write_text('{"type":"object","required":["source_sha256"]}', encoding='utf-8')
        archive = self.work / 'schema-release.zip'
        self.package_module().package_skill(self.source, archive, ROOT / 'install.ps1')
        with zipfile.ZipFile(archive) as handle:
            self.assertEqual(handle.read('paper-figure-workflow/schemas/manuscript-evidence.schema.json'), schema.read_bytes())
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.installed()/'schemas/manuscript-evidence.schema.json').read_bytes(), schema.read_bytes())

    def test_repackaging_retains_previous_archive_by_hash(self):
        # Rebuilding the same release filename must preserve the prior reviewable package.
        archive = self.work / "release.zip"
        self.package_module().package_skill(self.source, archive, ROOT / "install.ps1")
        previous = archive.read_bytes()
        previous_hash = hashlib.sha256(previous).hexdigest()
        (self.source / "references/backend.md").write_text("New build documentation.\n", encoding="utf-8")
        result = self.package_module().package_skill(self.source, archive, ROOT / "install.ps1")
        backup = result.get("previous_archive")
        self.assertIsNotNone(backup, "Repackaging discarded the earlier release artifact")
        self.assertEqual(backup["sha256"], previous_hash)
        self.assertEqual(Path(backup["path"]).read_bytes(), previous)
        self.assertNotEqual(archive.read_bytes(), previous)

    def test_release_installer_works_without_repository_using_windows_powershell(self):
        # A hidden dependency on tools/package_skill.py or repo metadata breaks release installs.
        archive = self.work / "release.zip"
        self.package_module().package_skill(self.source, archive, ROOT / "install.ps1")
        extracted = self.work / "发布 解压"
        with zipfile.ZipFile(archive) as handle:
            handle.extractall(extracted)
        legacy = shutil.which("powershell.exe") or POWERSHELL
        result = subprocess.run([legacy, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(extracted / "install.ps1"),
                                 "-Destination", str(self.destination), "-Python", sys.executable],
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.installed() / "scripts/workflow.py").is_file())

    @unittest.skipUnless(os.name == "nt", "Windows directory-junction boundary")
    def test_destination_under_junction_is_rejected_before_external_writes(self):
        # Lexical containment must not permit an unchecked junction to redirect writes.
        outside = self.work / "其他 目录"
        outside.mkdir()
        link = self.work / "junction"
        helper = self.work / "create-junction.ps1"
        helper.write_text("param([string]$LinkPath,[string]$TargetPath)\n$null = New-Item -ItemType Junction -Path $LinkPath -Target $TargetPath\n", encoding="utf-8")
        create = subprocess.run([POWERSHELL, "-NoProfile", "-File", str(helper), "-LinkPath", str(link), "-TargetPath", str(outside)],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(create.returncode, 0, create.stderr)
        rejected = self.install(destination=link / "skill root")
        self.assertNotEqual(rejected.returncode, 0)
        self.assertFalse((outside / "skill root").exists())

    def test_install_records_hashes_version_and_actual_backend_inventory(self):
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        target = self.installed()
        receipt = json.loads((target / ".install-receipt.json").read_text(encoding="utf-8-sig"))
        self.assertEqual(receipt["skill_version"], "0.1.0")
        self.assertEqual(receipt["name"], "paper-figure-workflow")
        workflow = target / "scripts/workflow.py"
        self.assertEqual(receipt["files"]["scripts/workflow.py"]["sha256"], hashlib.sha256(workflow.read_bytes()).hexdigest())
        self.assertIn("python", receipt["backends"])
        self.assertIn("inkscape", receipt["backends"])
        self.assertEqual(receipt["backends"]["python"]["version"], sys.version.split()[0])
        run = subprocess.run([sys.executable, str(workflow), "--version"], capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("paper-figure-workflow", run.stdout)

    def test_clean_update_always_backs_up_previous_install(self):
        first = self.install()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        old = (self.installed() / "references/backend.md").read_bytes()
        (self.source / "references/backend.md").write_text("Updated reference.\n", encoding="utf-8")
        second = self.install("-Update")
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual((self.installed() / "references/backend.md").read_text(encoding="utf-8"), "Updated reference.\n")
        backups = list((self.destination / ".paperfigure-backups").glob("*/references/backend.md"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), old)

    def test_update_detects_local_edit_and_retains_it_in_explicit_backup(self):
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        local = self.installed() / "references/backend.md"
        local.write_text("User local edit.\n", encoding="utf-8")
        rejected = self.install("-Update")
        self.assertNotEqual(rejected.returncode, 0)
        self.assertEqual(local.read_text(encoding="utf-8"), "User local edit.\n")
        accepted = self.install("-Update", "-AllowModified")
        self.assertEqual(accepted.returncode, 0, accepted.stdout + accepted.stderr)
        backups = list((self.destination / ".paperfigure-backups").glob("*/references/backend.md"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), "User local edit.\n")

    def test_update_detects_untracked_added_file_without_receipt_change(self):
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        local = self.installed() / "references/notes.md"
        local.write_text("User private notes.\n", encoding="utf-8")
        rejected = self.install("-Update")
        self.assertNotEqual(rejected.returncode, 0)
        self.assertTrue(local.is_file())

    def test_existing_unmanaged_install_is_not_overwritten(self):
        target = self.installed()
        target.mkdir(parents=True)
        (target / "keep.txt").write_text("Unmanaged content", encoding="utf-8")
        rejected = self.install("-Update")
        self.assertNotEqual(rejected.returncode, 0)
        self.assertEqual((target / "keep.txt").read_text(encoding="utf-8"), "Unmanaged content")

    def test_destination_inside_source_is_rejected_before_writes(self):
        nested = self.source / "bad destination"
        rejected = self.install(destination=nested)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertFalse(nested.exists())

    @unittest.skipUnless(os.name == "nt", "Windows extended path namespace boundary")
    def test_source_namespace_alias_cannot_bypass_destination_boundary(self):
        # Resolve-Path and .NET GetFullPath can spell the same Windows directory
        # differently. Both argument directions must reject before source writes.
        original = {path.relative_to(self.source): path.read_bytes()
                    for path in self.source.rglob('*') if path.is_file()}
        original_entries = {path.relative_to(self.source) for path in self.source.rglob('*')}
        for alias_source in (False, True):
            with self.subTest(alias_source=alias_source):
                nested = self.source / ('namespace source' if alias_source else 'namespace destination')
                source = '\\\\?\\' + str(self.source) if alias_source else str(self.source)
                destination = str(nested) if alias_source else '\\\\?\\' + str(nested)
                rejected = self.install(source=source, destination=destination)
                self.assertNotEqual(rejected.returncode, 0, rejected.stdout + rejected.stderr)
                self.assertIn('outside the Skill source directory', rejected.stderr)
                self.assertFalse(nested.exists())
                self.assertEqual({path.relative_to(self.source) for path in self.source.rglob('*')}, original_entries)
                self.assertEqual({path.relative_to(self.source): path.read_bytes()
                                  for path in self.source.rglob('*') if path.is_file()}, original)


if __name__ == "__main__":
    unittest.main()

# PaperFigure Workflow

### Traceable, revision-ready scientific figures for your entire paper

**Turn manuscript materials, data and images into a coordinated set of main and supplementary figures—with sources, checks, captions and manuscript references kept together. When data or reviewer requests change, rebuild the affected figures while preserving accepted illustrations, manual edits and previous versions.**

English | [中文](README_ZH.md)

[Quick Start](#quick-start) · [Usage](#usage) · [Documentation](#documentation) · [Known Limitations](#known-limitations)

![PaperFigure Workflow: from materials and evidence to figure planning, production, checks, manuscript resources, delivery and review revisions](docs/images/workflow.png)

*Workflow overview (illustrative diagram).*

## What you can do

| Your task | What the workflow keeps connected |
| --- | --- |
| Plan the entire paper | Materials, evidence locations, claims, main figures, supplementary figures and reusable panels, each with stable IDs. |
| Produce several figure types | CSV/TSV/XLSX plots; editable SVG and Draw.io diagrams; original-image preparation and calibrated annotations; mixed SVG/PDF/PNG panels. |
| Review the figures as a set | Units, independent samples, missing-data and pairing policies, error definitions, semantic colors, physical sizes and effective image resolution. Checks retain their evidence and scope. |
| Integrate figures into the manuscript | Captions, alt text, source-data and evidence indexes, stable references, LaTeX resources and DOCX copies using explicit insertion markers. |
| Deliver and revise | Sources and runtime for rebuilding, permission-aware sharing, reviewer items linked to figure IDs, targeted rebuilds and protected manual edits. |

The main entry is an agent [Skill](skills/paper-figure-workflow/SKILL.md), with a self-contained Python CLI in the same directory. Each paper has its own `project.json`, inputs, versions and review records. Missing materials appear as figure-specific blockers so work can continue on the remaining figures.

## Quick start

### Install on Windows

Use Python **3.11 or 3.12**, a current maintenance release for your chosen series, and an official **Inkscape** installation. The Skill does not bundle Python, Inkscape or fonts. Run these commands from the repository root:

```powershell
py -3.12 -m venv .venv
$pfPython = (Resolve-Path '.\.venv\Scripts\python.exe').Path
& $pfPython -m pip install -r '.\skills\paper-figure-workflow\requirements-py312-lock.txt'

$pfSkills = Join-Path $env:USERPROFILE '.codex\skills'
.\install.ps1 -Destination $pfSkills -Python $pfPython
$pfEntry = Join-Path $pfSkills 'paper-figure-workflow\scripts\workflow.py'

$env:PAPERFIGURE_INKSCAPE = 'C:\Program Files\Inkscape\bin\inkscape.com'
& $pfPython -X utf8 $pfEntry doctor
```

Adjust the Inkscape path to your installation. For Python 3.11, use `py -3.11` and `requirements-py311-lock.txt`. `doctor` reports the interpreter, dependencies and export backend; image-generation and manuscript-rendering tools are checked separately in the host.

Choose a different `-Destination` to install in another Skill root. Without that option, the installer uses `$CODEX_HOME\skills`, or the user's `.codex\skills` directory when `CODEX_HOME` is unset. Dependencies are installed separately above; `-InstallDependencies` explicitly opts into installation in the environment selected by `-Python`.

### Ask your agent

Provide the manuscript, tables, original images and any target specifications, then invoke the installed Skill:

```text
Use $paper-figure-workflow for this paper. Plan all main and supplementary
figures from the supplied materials and evidence. Build the figure sources,
inspect the results, prepare captions and manuscript references, and deliver
a rebuildable internal source package. Preserve manual edits and accepted
illustrations, and list the items that need my scientific confirmation.
```

### Run the synthetic demo

Continue in the same PowerShell session. The example generator is included in this repository; choose a new demo directory:

```powershell
$pfDemo = Join-Path $PWD 'paperfigure-demo'
& $pfPython -X utf8 '.\examples\full-paper\make_demo.py' $pfDemo
& $pfPython -X utf8 $pfEntry build $pfDemo
& $pfPython -X utf8 $pfEntry manuscript $pfDemo
& $pfPython -X utf8 $pfEntry qa $pfDemo
```

This creates six main figures, two supplementary figures and supporting panels, with a manuscript and provenance resources under the demo's `build` directory. **All example data, images and claims are synthetic.** The default conceptual-image fixture is also synthetic; it demonstrates reuse of an accepted asset. Scientific and final manuscript checks can remain `UNVERIFIED` in this demo.

## Usage

### Start a paper project

Keep paper projects separate from the Skill installation. After preparing your materials and figure plan:

```powershell
$pfProject = 'D:\My paper\.paper-figures'
& $pfPython -X utf8 $pfEntry init $pfProject --title 'My paper'
& $pfPython -X utf8 $pfEntry intake $pfProject 'D:\My paper\draft.docx' --id M_DRAFT --kind manuscript
& $pfPython -X utf8 $pfEntry plan $pfProject 'D:\My paper\figure-plan.json'
& $pfPython -X utf8 $pfEntry build $pfProject
& $pfPython -X utf8 $pfEntry status $pfProject
```

The [user guide (Chinese)](docs/user-guide.md) explains planning, input conventions, manuscript markers and delivery. Every CLI command also has `--help`.

### Update data or address a review

Save the previous input before changing it, then refresh the project and rebuild the selected figure and its required dependencies:

```powershell
& $pfPython -X utf8 $pfEntry refresh $pfProject
& $pfPython -X utf8 $pfEntry build $pfProject --only F003
& $pfPython -X utf8 $pfEntry manuscript $pfProject
& $pfPython -X utf8 $pfEntry qa $pfProject
```

`revise` records a specification patch and reason. `reorder` changes display numbering while retaining figure IDs. Reviewer requests are recorded with `review` and `update-review`. Changes to protected sources or outputs produce `CONFLICT`; `adopt` records accepted manual edits, and later rebuilding requires an explicit decision to preserve or transfer them. Accepted AI illustrations are reused during rebuilding; generation requests and acceptance are handled through the host's available tools.

### Package the sources

```powershell
& $pfPython -X utf8 $pfEntry package $pfProject --out 'D:\My paper\delivery\internal' --mode internal
```

An internal package includes permitted inputs, sources, accepted assets, current exports, history, a runtime and a `rebuild.py` entry. Run that entry in a new location to verify rebuilding. `--mode share` applies material permissions and lists excluded inputs and resulting rebuild limits. Completion levels and outstanding checks stay visible in the package.

### Update the installed Skill

```powershell
.\install.ps1 -Destination $pfSkills -Python $pfPython -Update
```

Every update retains the previous installation in `.paperfigure-backups` under the selected Skill root. Local changes stop the update; after reviewing them, `-AllowModified` preserves those files in the backup and permits replacement. An installation receipt records file hashes, the Skill version and detected backend versions. Paper project directories stay separate from installation updates.

## Documentation

- [User guide (Chinese) / 使用指南](docs/user-guide.md) — installation, project workflow, revisions and delivery.
- [Main Skill](skills/paper-figure-workflow/SKILL.md) — the agent's workflow and on-demand references.
- [Data plots](skills/paper-figure-workflow/references/data-plots.md), [editable diagrams](skills/paper-figure-workflow/references/editable-diagrams.md) and [experimental images](skills/paper-figure-workflow/references/experimental-images.md).
- [Manuscript integration](skills/paper-figure-workflow/references/captions-and-manuscript.md), [project revisions](skills/paper-figure-workflow/references/paper-project.md) and [delivery checks](skills/paper-figure-workflow/references/delivery-and-review.md).

## Known limitations

- Scientific acceptance requires author or authorized expert evidence. Visual inspection, export checks, final manuscript rendering and target-journal checks each have their own scope; successful generation alone does not complete them.
- Windows is the documented setup. Other platforms are not claimed as verified. Host image generation and Word/LibreOffice/TeX rendering are external capabilities.
- Data plots retain code for rebuilding; diagrams have editable objects; experimental images retain raster pixels with separate annotations. Editing granularity depends on the figure type.
- Automated PDF measurements cover page objects and nested Forms. Image content inside PDF patterns or annotations is outside the current inspection coverage; accessible text extraction does not establish correct glyphs or visual readability.
- On the tested local Word setup, PDF export downsampled embedded figures to about **200 DPI**, while the DOCX retained the original figure pixels. That PDF did not meet a 300-DPI requirement. Inspect the final export or use the LaTeX route with actual compilation and embedded-resolution checks.

## License

[MIT](LICENSE). See [third-party notices](THIRD_PARTY_NOTICES.md) for dependencies. Rights to user materials and accepted image assets remain with their respective owners.

## Command-line usage

Run `workflow.py list-figures PROJECT --role main` to list figure IDs, roles, types and build states in manuscript order. Omit the filter to include every figure.

Find review comments for a particular figure or decision state. Both filters are optional.

```console
python skills/paper-figure-workflow/scripts/workflow.py review-queue manuscript --figure F001 --status needs_author
```

Review imports require a nonempty text comment and a list of registered figure IDs. Duplicate bindings are consolidated in source order. A malformed entry rejects the batch before any project or revision report is written.

Use one stable comment ID per batch. A later batch may revise an existing ID and retain its history. Import only original comments and bindings. The project supplies `changes`, `history`, `received_at` and `updated_at`. Supplying these fields or repeating an ID rejects the batch before writing reports.

To share revision progress without comments or evidence, run `review-queue` with `--counts-only`. It reports counts by status after figure and status filtering. A comment linked to several figures contributes once to the overall total.

```console
python skills/paper-figure-workflow/scripts/workflow.py review-queue manuscript --counts-only
```

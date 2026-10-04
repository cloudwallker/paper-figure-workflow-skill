# PaperFigure Workflow

**Traceable, revision-ready scientific figures for your entire paper.**

A Codex Skill for planning main and supplementary figures, creating plots and editable diagrams, preparing experimental images, composing mixed panels, checking evidence and exports, updating captions and manuscript references, and delivering rebuildable sources through review revisions.

一个面向整篇论文、可追溯且可持续返修的科研图件 Skill：连接材料与证据、主图和补充图规划、数据图与可编辑示意图、实验图片、混合组图、检查、图注正文、源码交付和审稿返修。

## Start / 使用入口

Read [SKILL.md](SKILL.md) and [backend setup](references/backends.md). Use Python 3.11 or 3.12 with the latest supported patch release and install official Inkscape separately.

```powershell
& $PYTHON -m pip install -r "$SKILL\requirements-py312-lock.txt"
$env:PAPERFIGURE_INKSCAPE = 'C:\Program Files\Inkscape\bin\inkscape.com'
& $PYTHON -X utf8 "$SKILL\scripts\workflow.py" doctor
```

Use `requirements-py311-lock.txt` with Python 3.11. `$PYTHON` is your interpreter's absolute path; `$SKILL` is this Skill directory. Invoke `$paper-figure-workflow` in Codex and provide your manuscript, data and requested deliverables. Keep paper projects outside the installed Skill.

Python 3.11 请使用对应锁文件。`$PYTHON` 为解释器绝对路径，`$SKILL` 为本 Skill 目录；在 Codex 中调用 `$paper-figure-workflow` 并提供稿件、数据和交付要求。论文项目应与 Skill 安装目录分开。

## Workflow / 工作流

- Record materials and claims; plan main figures, supplements and panels with stable IDs.
- Build plots, editable SVG/Draw.io diagrams, calibrated experimental images and mixed panels.
- Track evidence, actual technical measurements, visual review and unresolved requirements separately.
- Generate captions, alt text, source indexes and DOCX/TeX manuscript resources.
- Rebuild affected outputs after changes, preserve manual edits and accepted AI assets, and track review revisions.
- Deliver complete internal source packages or permission-filtered shares with explicit rebuild limits.

Use `scripts/workflow.py --help` and the [references](SKILL.md#按需读取) for command details. Scientific acceptance, final manuscript rendering and venue requirements need actual evidence; successful image export does not automatically prove submission readiness. Host image generation and Word/LaTeX rendering are external capabilities. On the previously tested host, Word's PDF export downsampled figures to about 200 DPI, so a 300-DPI submission still requires a verified export route.

完整命令见 `scripts/workflow.py --help`。科学确认、最终稿件渲染和期刊要求需要真实依据；成功出图不能自动证明可投稿。宿主生图、Word/LaTeX 渲染属于外部能力。此前测试主机的 Word PDF 导出约为 200 DPI，需要 300 DPI 时必须验证最终导出路线。

## License / 许可证

MIT. See [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Dependencies and user materials retain their own licenses and rights.

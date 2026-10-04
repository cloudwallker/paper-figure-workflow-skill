# PaperFigure Workflow 使用指南

[English README](../README.md) | [中文 README](../README_ZH.md)

本指南介绍如何从论文材料开始，持续管理全部主图、补充图和辅助面板。主入口是 [paper-figure-workflow Skill](../skills/paper-figure-workflow/SKILL.md)；Python CLI 用于执行状态、构建、检查与交付操作。

## 1. 安装与环境检查

按 [README 的 Windows 安装步骤](../README_ZH.md#windows-安装) 创建独立的 Python 3.11 或 3.12 环境，安装对应依赖锁、官方 Inkscape 和 Skill。命令示例沿用安装时的三个变量：

- `$pfPython`：独立环境中的 Python 解释器。
- `$pfEntry`：已安装 Skill 的 `scripts/workflow.py`。
- `$pfProject`：当前论文项目根目录，例如 `D:\My paper\.paper-figures`。

```powershell
& $pfPython -X utf8 $pfEntry doctor
& $pfPython -X utf8 $pfEntry --help
& $pfPython -X utf8 $pfEntry build --help
```

`doctor` 检查 Python、依赖和 Inkscape。生图、图片查看与最终稿件渲染/编译能力需要从宿主的实际工具另行核实。Skill 不捆绑解释器、字体、Inkscape 或用户论文。更新安装使用 `-Update`，旧安装保留在 `.paperfigure-backups`；检测到本地改动时先核对，明确采用 `-AllowModified` 后才替换。

## 2. 建立或恢复论文项目

每篇论文单独建立项目，全部输入、图件源、导出、版本与审稿记录由 `project.json` 关联。已有项目先读取状态，沿用原来的材料与决定：

```powershell
$pfProject = 'D:\My paper\.paper-figures'
& $pfPython -X utf8 $pfEntry init $pfProject --title 'My paper'
```

后续会话直接使用：

```powershell
& $pfPython -X utf8 $pfEntry status $pfProject
```

`status` 会检查输入和产物新鲜度。`BUILT` 表示当前产物与版本一致；`STALE` 表示需要更新；`BLOCKED` 的具体原因保存在状态中；`CONFLICT` 表示人工修改等问题需要明确处理。

## 3. 导入材料并规划整篇图件

导入稿件、数据和原始图片。`intake` 复制材料、记录哈希和结构检查结果，计划中的路径使用项目内的相对路径：

```powershell
& $pfPython -X utf8 $pfEntry intake $pfProject 'D:\My paper\draft.docx' --id M_DRAFT --kind manuscript
& $pfPython -X utf8 $pfEntry intake $pfProject 'D:\My paper\results.xlsx' --id M_DATA --kind data
& $pfPython -X utf8 $pfEntry intake $pfProject 'D:\My paper\raw-image.tiff' --id M_IMAGE --kind image
```

材料默认未授权共享。仅在材料权利和用户授权允许时使用 `--shareable`。源包中的依赖采用项目相对路径，便于搬迁。

由 Agent 根据材料建立主张和图件计划，也可以提供自己的 JSON 计划。为所有主图、补充图和辅助面板分配稳定 ID，例如 `F001`、`S001`、`P_IMAGE`。`role=main` 派生主图编号，`role=supplement` 派生补充图编号，`role=panel` 用于组图素材。计划应同时保存材料 ID、证据位置、用途、输入与检查要求。

```powershell
& $pfPython -X utf8 $pfEntry plan $pfProject 'D:\My paper\figure-plan.json'
& $pfPython -X utf8 $pfEntry build $pfProject
```

完整计划结构见[材料与整篇规划](../skills/paper-figure-workflow/references/intake-and-planning.md)，可运行示例见[合成论文生成器](../examples/full-paper/make_demo.py)。

## 4. 根据图件类型保留准确的源

| 图件类型 | 输入和约定 | 保留的源与结果 |
| --- | --- | --- |
| 数据图 | 列映射、单位、独立样本、技术重复聚合、缺失与配对政策、误差定义 | 可重建绘图代码、数值记录、SVG/PDF/PNG；支持分组、配对、散点、线图/时间序列、热图、提供的效应与区间。 |
| 方法/机制/实验设计示意图 | 节点、关系、箭头语义、禁止关系 | 具有独立节点、文字和箭头对象的 SVG 与 Draw.io 源。 |
| 实验图片 | 原图、16-bit 显示窗口、裁剪、批次政策、有真实依据的标定 | 保留原始像素，处理结果与矢量标注分层。 |
| 多面板组图 | 面板依赖、布局、标签、物理尺寸 | 混合 SVG/PDF/PNG、面板来源和最终有效分辨率检查。 |
| 概念插画 | 目的、宿主工具能力、请求和接受依据 | provider、轮次和接受版本记录；后续重建复用已接受图片。 |

具体约定见[数据图](../skills/paper-figure-workflow/references/data-plots.md)、[示意图](../skills/paper-figure-workflow/references/editable-diagrams.md)、[实验图片](../skills/paper-figure-workflow/references/experimental-images.md)、[组图](../skills/paper-figure-workflow/references/composition-and-export.md)和[AI 图片](../skills/paper-figure-workflow/references/ai-images.md)。

## 5. 检查图件并整合稿件

查看每张当前 PNG/PDF，核对文字、关系、坐标轴、图例、面板顺序、裁剪和最终尺寸，再读取项目 QA：

```powershell
& $pfPython -X utf8 $pfEntry qa $pfProject
& $pfPython -X utf8 $pfEntry manuscript $pfProject
```

确认应绑定实际检查过的当前版本与具体依据。科学确认需要作者或已授权专家完成；Agent 的视觉审查和脚本技术检查各自保存适用范围。缺少依据的检查保留 `UNVERIFIED`。

`manuscript` 汇总全部主图和补充图，生成图注、alt text、source-data/证据索引、稳定引用、LaTeX 资源和稿件副本。

DOCX 和支持的 TeX 稿件使用明确标记关联稳定 ID：

```text
结果参见 [[REF:F001]]。
[[FIG:F001]]
```

DOCX 输出为副本，保留原稿；缺少插入标记时会提供图件册与位置清单。LaTeX 输出使用相对资源路径与稳定标签。最终整稿需要实际渲染/编译，逐页检查引用、图注、尺寸和嵌入分辨率。`verify-manuscript` 导入绑定当前源和全页审查的证据，格式见[证据 schema](../skills/paper-figure-workflow/schemas/manuscript-evidence.schema.json)。详见[稿件整合](../skills/paper-figure-workflow/references/captions-and-manuscript.md)。

## 6. 更新数据、规格和人工编辑

数据修改前保存原始输入的旧版本，或使用新的材料 ID。历史图件源和导出会保留，历史分析重建仍需要对应的旧输入。

```powershell
& $pfPython -X utf8 $pfEntry refresh $pfProject
& $pfPython -X utf8 $pfEntry build $pfProject --only F003
```

`--only` 包含所选图件需要的依赖。`refresh` 给出失效状态，依赖它的组图也需按状态重建。没有受影响的有效图件保留当前构建版本。

规格更新使用 JSON 补丁，记录修改原因：

```powershell
& $pfPython -X utf8 $pfEntry revise $pfProject F003 'D:\My paper\patch.json' --reason 'R1 要求补充配对说明'
& $pfPython -X utf8 $pfEntry build $pfProject --only F003
```

重排用 `reorder` 并列出当前全部 ID，显示编号改变而内部 ID 保留。`restore` 恢复历史构建时保留待重新核对状态；如需恢复当时分析，先恢复对应输入和规格，再检查状态。

人工编辑过的源或导出会进入 `CONFLICT`。保存差异，同步导出 SVG/PDF/PNG 并核对后，通过 `adopt` 明确接受：

```powershell
& $pfPython -X utf8 $pfEntry adopt $pfProject F001 --evidence '已保存人工布局差异，同步导出并查看当前 SVG/PDF/PNG'
```

以上依据文本应替换成真实完成的检查。已采用的人工版本遇到新输入或规格后，先决定怎样移植改动；明确保留旧版并重绘时使用 `approve-rebuild`，再构建并重新检查。详见[状态与返修](../skills/paper-figure-workflow/references/paper-project.md)。

## 7. 记录审稿意见

意见 JSON 的最小结构：

```json
[
  {
    "id": "R1",
    "figure_ids": ["F003"],
    "comment": "补充配对样本的说明",
    "category": "visual"
  }
]
```

```powershell
& $pfPython -X utf8 $pfEntry review $pfProject 'D:\My paper\review-items.json'
& $pfPython -X utf8 $pfEntry revise $pfProject F003 'D:\My paper\patch.json' --reason 'R1 补充配对样本说明'
& $pfPython -X utf8 $pfEntry build $pfProject --only F003
& $pfPython -X utf8 $pfEntry update-review $pfProject R1 --status addressed --evidence 'R1 新版图件已生成，待作者核对'
```

修改记录应引用对应意见 ID。`addressed` 要求有关修改已记录、相关图件为当前 `BUILT`；`resolved` 还要求当前视觉和技术确认，科学意见需作者科学确认。返修记录关联意见、图件 ID、修改理由和构建版本。随后更新稿件、QA 和交付包。

## 8. 交付并验证重建

```powershell
& $pfPython -X utf8 $pfEntry manuscript $pfProject
& $pfPython -X utf8 $pfEntry qa $pfProject
& $pfPython -X utf8 $pfEntry package $pfProject --out 'D:\My paper\delivery\internal' --mode internal
```

内部包保存允许复制的输入、源、当前导出与历史、接受图片、runtime、依赖锁、清单和重建入口。在准备好所需环境后，将包放到新位置并实际重建：

```powershell
& $pfPython -X utf8 'D:\My paper\delivery\internal\rebuild.py' --output 'D:\Rebuilt paper'
```

输出目录应为新目录。读取重建报告并对照数值与布局，才能确认搬迁后的重建结果。环境仍需 Inkscape、对应 Python 依赖和字体；已接受概念插画直接复用。

`--mode share` 根据材料权限排除受限输入及有关派生产物，重新生成可分享索引，并列出缺失输入和重建条件。完整输入与 runtime 在包中出现时标为可重建；实际搬迁重建完成后才有重建验证证据。

| 完成层级 | 所需依据 |
| --- | --- |
| 审阅包 | 当前产物、来源、全部计划项与待验证清单。 |
| 图件制作 | 当前源和导出、图注引用、科学/视觉/技术检查及跨图一致性。 |
| 稿件整合 | 最终整稿实际渲染/编译，以及嵌入、引用和全页检查。 |
| 投稿 | 有来源的目标规格、对应检查、全部计划主图与补充图入包。 |

交付前查看整套图件联系表，核查文件、来源、数值和编辑粒度。详见[来源追溯](../skills/paper-figure-workflow/references/provenance.md)与[交付检查](../skills/paper-figure-workflow/references/delivery-and-review.md)。

## 已知限制

Windows 为当前文档安装路线；其他平台未声明完成验证。宿主生图与稿件渲染/编译属于外部能力。数据图、示意图和实验图片的编辑粒度各有定义，栅格内容保留原有像素形式。

已测试的本机 Word PDF 导出将嵌入图降采样至约 200 DPI，DOCX 保留原始图像像素；该 PDF 未满足 300 DPI 要求。最终投稿文件需要实际测量，也可采用 LaTeX 路线并完成真实编译与嵌入分辨率检查。科学结论和目标期刊规范需要作者依据，合成示例用于演示工作流。

## 许可证

[MIT](../LICENSE)，依赖见[第三方声明](../THIRD_PARTY_NOTICES.md)。用户材料和图片资产按各自权利与授权范围使用。

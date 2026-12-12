# PaperFigure Workflow

### 面向整篇论文、可追溯且可持续返修的科研图件 Skill

**把稿件、数据和图片整理成一套相互协调的主图与补充图，让源文件、检查依据、图注和正文引用一起交付。数据更新或审稿意见到来时，定向重建受影响的图件，同时保留已接受的插画、人工编辑和历史版本。**

[English](README.md) | 中文

[快速开始](#快速开始) · [使用方式](#使用方式) · [文档](#文档) · [已知限制](#已知限制)

![PaperFigure Workflow：从材料与证据出发，连接整篇图件规划、制作、检查、稿件资源、交付与审稿返修](docs/images/workflow.png)

*工作流概览（流程说明图）。*

## 你可以完成什么

| 你的任务 | 工作流持续关联的内容 |
| --- | --- |
| 规划整篇论文 | 材料、证据位置、科学主张、主图、补充图和可复用面板，分别保留稳定 ID。 |
| 制作多类科研图件 | CSV/TSV/XLSX 数据图；可编辑 SVG、Draw.io 示意图；原始图片处理与有标定依据的标注；SVG/PDF/PNG 混合组图。 |
| 检查整套图件 | 单位、独立样本、缺失和配对政策、误差定义、语义配色、物理尺寸与有效分辨率；每项检查保留依据和适用范围。 |
| 整合图注与稿件 | 图注、alt text、source-data 与证据索引、稳定引用、LaTeX 资源，以及使用明确插入标记的 DOCX 副本。 |
| 交付和持续返修 | 用于重建的源文件与 runtime、按材料权限生成的共享包、绑定图件 ID 的审稿意见、定向重建和人工编辑保护。 |

主入口是供 Agent 使用的 [Skill](skills/paper-figure-workflow/SKILL.md)，同目录附带自包含 Python CLI。每篇论文有独立的 `project.json`、输入、版本和审稿记录。缺失材料会显示为相关图件的阻塞项，其余图件可以继续制作。

## 快速开始

### Windows 安装

需要 **Python 3.11 或 3.12**，采用所选版本系列的当前维护补丁版，并安装官方 **Inkscape**。Skill 不捆绑 Python、Inkscape 或字体。在仓库根目录运行：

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

将 Inkscape 路径改为实际安装位置。使用 Python 3.11 时，对应改用 `py -3.11` 和 `requirements-py311-lock.txt`。`doctor` 报告解释器、依赖和导出后端；宿主生图与稿件渲染工具另行核实。

可通过 `-Destination` 选择其他 Skill 根目录。省略该参数时，安装器使用 `$CODEX_HOME\skills`；未设置 `CODEX_HOME` 时使用用户的 `.codex\skills`。以上命令已单独安装依赖；只有显式传入 `-InstallDependencies`，安装器才向 `-Python` 对应的环境安装依赖。

### 在 Agent 中使用

提供稿件、数据表、原始图片及已有投稿规格，再调用安装后的 Skill：

```text
使用 $paper-figure-workflow 处理这篇论文。根据提供的材料和证据，
规划全部主图与补充图，制作图件源文件并检查结果，整理图注和正文引用，
交付可重建的内部源包。保留人工编辑与已接受的插画，并列出需要我作
科学确认的项目。
```

### 运行合成示例

继续使用同一个 PowerShell 会话。示例生成器位于本仓库中，请选择一个新的示例目录：

```powershell
$pfDemo = Join-Path $PWD 'paperfigure-demo'
& $pfPython -X utf8 '.\examples\full-paper\make_demo.py' $pfDemo
& $pfPython -X utf8 $pfEntry build $pfDemo
& $pfPython -X utf8 $pfEntry manuscript $pfDemo
& $pfPython -X utf8 $pfEntry qa $pfDemo
```

示例包含六张主图、两张补充图及辅助面板，稿件与来源资源保存在示例项目的 `build` 目录。**示例数据、图片和主张全部为合成材料。** 默认概念图素材也是合成图片，用于演示已接受资产的复用。示例中的科学确认和最终稿件检查可保持 `UNVERIFIED`。

## 使用方式

### 建立论文项目

论文项目与 Skill 安装目录分开保存。准备材料和图件计划后，可运行：

```powershell
$pfProject = 'D:\My paper\.paper-figures'
& $pfPython -X utf8 $pfEntry init $pfProject --title 'My paper'
& $pfPython -X utf8 $pfEntry intake $pfProject 'D:\My paper\draft.docx' --id M_DRAFT --kind manuscript
& $pfPython -X utf8 $pfEntry plan $pfProject 'D:\My paper\figure-plan.json'
& $pfPython -X utf8 $pfEntry build $pfProject
& $pfPython -X utf8 $pfEntry status $pfProject
```

[使用指南](docs/user-guide.md) 介绍图件规划、输入约定、稿件标记和交付。全部 CLI 命令均可通过 `--help` 查看参数。

### 更新数据或处理审稿意见

修改输入前保留旧版，随后检查失效范围，定向重建所选图件及其必要依赖：

```powershell
& $pfPython -X utf8 $pfEntry refresh $pfProject
& $pfPython -X utf8 $pfEntry build $pfProject --only F003
& $pfPython -X utf8 $pfEntry manuscript $pfProject
& $pfPython -X utf8 $pfEntry qa $pfProject
```

`revise` 保存规格补丁和修改理由；`reorder` 更新显示编号并保留稳定图件 ID；`review` 与 `update-review` 记录审稿意见及处理状态。受保护的源文件或导出发生人工修改时进入 `CONFLICT`，通过 `adopt` 记录已接受的编辑，后续重建需要明确保存或移植这些修改的决定。重建会复用已接受的 AI 插画，生成请求与接受过程由宿主实际可用工具完成。

### 打包交付源文件

```powershell
& $pfPython -X utf8 $pfEntry package $pfProject --out 'D:\My paper\delivery\internal' --mode internal
```

内部源包包含允许复制的输入、源文件、已接受资产、当前导出、历史、runtime 和 `rebuild.py` 入口。将包放到新位置并实际运行该入口，才能验证重建。`--mode share` 按材料权限生成共享包，列出被排除输入及相应重建限制。包内保留完成层级和待检查项。

### 更新已安装 Skill

```powershell
.\install.ps1 -Destination $pfSkills -Python $pfPython -Update
```

每次更新都将旧安装保留在所选 Skill 根目录下的 `.paperfigure-backups`。本地改动会使更新停止；核对后可用 `-AllowModified` 将这些文件保留到备份并允许替换。安装记录保存文件哈希、Skill 版本和检测到的后端版本。论文项目单独存放，安装更新不会移动项目目录。

## 文档

- [使用指南](docs/user-guide.md)：安装、论文工作流、返修与交付。
- [主 Skill](skills/paper-figure-workflow/SKILL.md)：Agent 的工作步骤与按需参考。
- [数据图](skills/paper-figure-workflow/references/data-plots.md)、[可编辑示意图](skills/paper-figure-workflow/references/editable-diagrams.md)与[实验图片](skills/paper-figure-workflow/references/experimental-images.md)。
- [稿件整合](skills/paper-figure-workflow/references/captions-and-manuscript.md)、[状态与返修](skills/paper-figure-workflow/references/paper-project.md)及[交付检查](skills/paper-figure-workflow/references/delivery-and-review.md)。

## 已知限制

- 科学确认需要作者或已授权专家的依据。视觉检查、导出检查、最终稿件渲染与目标期刊检查各有范围，成功生成文件本身不能完成这些检查。
- 当前文档提供 Windows 安装方式，其他平台尚未声明完成验证。宿主生图和 Word/LibreOffice/TeX 渲染属于外部能力。
- 数据图保留可重建代码，示意图保留可编辑对象，实验图片保留栅格像素与独立标注；编辑粒度取决于图件类型。
- 自动 PDF 测量覆盖页面对象与嵌套 Form；PDF pattern 或 annotation 内的图像尚未纳入当前检查范围。可访问文字提取也不能证明字形正确或视觉可读。
- 在已测试的本机 Word 环境中，PDF 导出将嵌入图降采样至约 **200 DPI**，DOCX 保留原始图像像素。该 PDF 未满足 300 DPI 要求。应检查最终导出，或采用 LaTeX 路线并实际编译、核查嵌入分辨率。

## 许可证

[MIT](LICENSE)。依赖说明见[第三方声明](THIRD_PARTY_NOTICES.md)。用户材料与已接受图片资产的权利由各自权利人保留。

## 命令行用法

运行 `workflow.py list-figures PROJECT --role main` 按论文顺序查看主图编号、类型与构建状态。省略筛选项会列出全部图件。

按图件编号或处理状态定位审稿意见，两项均可省略或组合使用。

```console
python skills/paper-figure-workflow/scripts/workflow.py review-queue manuscript --figure F001 --status needs_author
```

导入审稿意见时，正文须为非空文本，图件编号须为已登记编号的列表。重复绑定按原顺序去重，任一条格式错误时不改写项目和返修报告。

同一批意见的 ID 必须唯一。下一批可用同一 ID 更新意见并保留历史。`changes`、`history`、`received_at` 和 `updated_at` 由项目生成。导入时携带这些字段或出现重复 ID 会在写报告前拒绝整批。

给 `review-queue` 加 `--counts-only`，可在不暴露评语和证据的情况下分享返修进度。先按图号及状态筛选，再按处理状态计数。同一条意见即使绑定多幅图，在全局总数中也只算一次。

```console
python skills/paper-figure-workflow/scripts/workflow.py review-queue manuscript --counts-only
```

# 后端、环境与能力证据

使用独立 Python 3.11 或 3.12 环境；部署使用对应版本的最新维护补丁版。Skill 的 `scripts/workflow.py` 根据自身安装位置运行，每篇论文放在另一独立项目目录。

PowerShell 示例（替换明确路径）：

```powershell
py -3.12 -m venv 'D:\PaperFigure runtime'
$pfPython = 'D:\PaperFigure runtime\Scripts\python.exe'
$pfSkill = 'D:\Codex skills\paper-figure-workflow'
& $pfPython -m pip install -r "$pfSkill\requirements-py312-lock.txt"
$env:PAPERFIGURE_INKSCAPE = 'C:\Program Files\Inkscape\bin\inkscape.com'
& $pfPython -X utf8 "$pfSkill\scripts\workflow.py" doctor
```

Python 3.11 使用对应 `requirements-py311-lock.txt`。`requirements.txt` 固定直接后端并按 interpreter markers 选择 NumPy/SciPy；完整锁还固定间接依赖。不要把要求 Python 3.12 的 NumPy/SciPy 冻结装入 Python 3.11。支持范围为 >=3.11,<3.13；有版本号并不等于环境检查通过。Python 3.11.9 是本项目兼容测试 runtime，不是部署建议。

Inkscape 是外部 CPU 转换工具，导出保持矢量对象的 PDF 与 PNG，并核查实际物理尺寸。安装官方应用、把 `inkscape.com`/`inkscape` 放到 PATH，或将 `PAPERFIGURE_INKSCAPE` 设为可执行文件绝对路径。开发 `.tools` 不进入 Skill ZIP；安装后不要求原仓库缓存。转换器缺失必须明确报告，不能暗换后端。无需 Node.js 或 Draw.io 服务，runtime 自行写兼容 Draw.io 的对象 XML 与原生 SVG。

宿主须另行核实 native imagegen。`doctor` 保留 HOST_PROBE_REQUIRED；先建立有 provider/轮次上限的请求，再实际执行授权宿主工具，接受输出并保存依据。缺能力只阻塞该图，不把手工占位图冒充 AI 生图。源包重建复用已接受的图片像素。

稿件证据需使用生成资源进行真实 DOCX 渲染或 LaTeX 编译。DOCX 结构检查不证明页面排版；有实际产物和核查记录后再通过 manuscript/submission 门槛。图片测量标定与科学解释各自需要依据。

字体不随包分发。明确设置 `theme.font_family`，采用覆盖论文语言的已安装字体，查看实际导出页面并保存字体身份。Windows 验证使用 Microsoft YaHei；Linux/其他宿主需要自己的 CJK 字体，不能以不同宿主测试替代 Windows 字体证据。

安装 receipt `.install-receipt.json` 保存 Skill 版本、分发文件 SHA-256/大小、解释器版本、实际后端版本和外部 Inkscape 版本。缺失后端保持 UNAVAILABLE，receipt 不构成科学或视觉批准。更新始终把原树保存在显式 Destination 下的 `.paperfigure-backups`；检测到本地新增、删除、修改时停止，显式 `-AllowModified` 后仍完整备份。

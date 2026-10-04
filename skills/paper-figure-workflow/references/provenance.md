# 主张、材料与图件的来源链

主张来自论文材料和作者的研究解释。主张文字、`status: PASS` 或生成了文件，均不能替代科学证据。先刷新项目状态，再审计当前来源：

```python
from paperfigure.project import refresh
from paperfigure.provenance import audit_provenance, export_provenance
p = refresh(root)
report = audit_provenance(root, p)
files = export_provenance(root, p, output_directory)
```

`root` 与 `output_directory` 是 `pathlib.Path`。审计和导出本身不修改 project.json，也不生成新主张。返回统一 artifact 格式：`kind`、`exports`、`metadata`、`checks`、`editable`、`inputs`。

## 记录格式

- `materials[]` 用稳定 `id`、项目内相对 `path`、接收时的 `sha256`。缺文件、越界路径和已记录 SHA 改变为失败；缺接收时 SHA 保留未验证，不能补造旧版 SHA。
- `claims[]` 用稳定 `id`、作者材料中的 `text`、`material_ids[]`。可用 `figure_ids[]` 显式绑定图件。
- 图件用 `claim_ids[]` 绑定主张；面板与 `depends_on` 按稳定图件 ID 递归。材料名称、文件排序或显示编号不是 ID。
- 读取规格 `input_paths` 和渲染结果 `artifact.inputs`。渲染器发现的图片附件同样要核对当前 SHA。图件 `inputs[]` 可补充登记材料 ID 或项目内相对路径。
- 已有科学作者确认只有在 actor、当前图件 fingerprint、产物 hashes 与时间/依据均有效时才显示 `AUTHOR_CONFIRMED`。脚本不调用确认命令，不新增科学 `PASS`，不推断合并 n。

材料可作为显式论文证据而不是渲染器读取的文件，例如方法笔记支持一张对象示意图。映射用 `usage` 区分这两种来源；这项结构关联不能证明材料足以支持主张。

## 输出与检查范围

`exports` 的键为 `evidence_map_json`、`evidence_map_csv`、`materials_json`、`figure_plan`，分别保存 evidence-map.json、evidence-map.csv、materials.json、figure-plan.md。映射包括 claim_id、material_id、稳定图件 ID、当前主/补显示编号、递归面板图件 ID、来源路径/SHA、来源状态与现有作者确认。有效文件引用保持项目内相对路径。

`PROVENANCE_STRUCTURE` 检查显式 ID 和依赖完整性，未知材料/主张/图件、缺失或越界路径、循环为失败。尚无完整主张绑定为未验证。`PROVENANCE_SOURCES` 检查当前文件及已记录 SHA。`PROVENANCE_SCIENCE` 始终未验证：这是结构性审计，科学作者记录单独呈现，仍由作者判断研究解释。

## 跨图审查仍须有依据

共同字体或调色板不证明相同研究对象在不同图中使用相同颜色。绘图后端优先使用 `theme.semantic_colors` 中声明的组/序列名到颜色映射，并记录实际颜色；缺少映射时回退调色板顺序，调整分类顺序可能改变对象颜色。`consistency.audit_consistency` 比较实际颜色记录与已声明映射，不以相同调色板下标证明语义相同。颜色意义仍需在全篇计划中明确，并对最终图作整体审查。

单位和术语也需要研究对象身份：不同图中的 `value` 可能表示不同测量，mg 和 mV 不能仅因列角色一样被认定冲突。用 `figure.quantity_units` 明确同一测量身份的单位、`figure.terms` 明确同一术语的定义，再通过 consistency 审计声明冲突；未提供时保持待验证，并记录 Agent/作者对全篇最终图、图注和正文的审查依据。不据此自动换算单位、改科学术语或改变数据。

这个来源模块解决可追溯的结构链，不提供自动语义色彩、物理单位等价或术语同义判断。完整交付仍需跨图一致性和最终稿件审查证据。

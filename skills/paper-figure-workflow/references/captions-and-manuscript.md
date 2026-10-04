# 图注与稿件关联

先status确认当前图件有效，运行 `manuscript ROOT`。仅main/supplement进入caption/编号/图件册；辅助panel通过composition归属。读取当前metadata，保存单位、逐组n、技术重复、缺失/配对排除、误差定义与分析来源；效果区间是用户提供结果，不把图程序写成完成新推断。

产物：captions.md/json、alt-text.json、reference-map.json、source-data/evidence索引、资源副本、LaTeX figures/references片段、DOCX副本或图件册。有用户指定稿件语言时caption/alt按其语言撰写，保留事实。metadata事实与prose不一致时纠正或标待确认，不加未经验证的科学结论。

DOCX支持明确 `[[FIG:F001]]` 插入与 `[[REF:F001]]` 引用标记，包括跨run和表格。输出副本不改原稿；无插图标记或PDF-only交付图件册与位置/引用清单，不猜插入位置。Word使用完整最终PNG，display_png/overlay_svg是不同资源不能替代完整图。

LaTeX交付相对资源路径、稳定`fig:F001`label与显示编号。TeX原稿含明确FIG/REF标记时输出独立manuscript.tex副本，插入对应figure环境、实际资源路径和稳定ref；需要时补graphicx。另保留figures.tex/references.tex片段。无/部分DOCX插入标记时给按标记更新的稿件副本、完整figure-booklet.docx和placement-plan.json，未放入原稿的图件仍为unplaced。片段不是已编译整稿；实际TeX编译与引用解析需另留证据。

最终稿件检查必须实际渲染/编译，查看全部页，核对尺寸、有效分辨率、顺序、引用、caption和裁切。若环境没有Word/LibreOffice/TeX工具，保留DOCX_RENDER/LATEX_COMPILE等UNVERIFIED并交付可编辑文件，不能从OOXML结构推断最终排版成功。

`verify-manuscript ROOT --evidence-file record.json --note '具体实际检查'`只导入与当前源hash、渲染PDF及全页审查绑定的证据；其文件格式见本Skill schemas/manuscript-evidence.schema.json。不能为了通过门槛现场合成与原稿无关的PDF，不能声称Agent完成作者科学确认。

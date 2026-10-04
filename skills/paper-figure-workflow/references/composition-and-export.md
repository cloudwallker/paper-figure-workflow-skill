# 组图与导出

type=composition，声明物理画布width_mm/height_mm与panels。panel含id、label、figure_id或input、x_mm/y_mm/width_mm/height_mm。figure_id引用稳定辅助或主图的当前artifact；SVG优先以保留矢量文字和对象，图片用嵌入data URI避免路径搬迁丢图。

```json
{"id":"F004","role":"main","type":"composition","width_mm":180,"height_mm":80,"dpi":300,
 "panels":[{"id":"a","label":"a","figure_id":"P_IMAGE","x_mm":5,"y_mm":15,"width_mm":80,"height_mm":40},
           {"id":"b","label":"b","figure_id":"P_PLOT","x_mm":95,"y_mm":10,"width_mm":80,"height_mm":60}]}
```

禁止越界、重叠、歪曲图片比例、重复panelID和悬空SVG引用。保留layout/spec和独立panel源。辅助面板不进入论文编号，但其更新须使组合、caption、文稿和包失效。

最终Inkscape CLI导出PDF/PNG，写实际页面毫米与PNG像素审计；spec.tiff=true可按相应模块支持导出TIFF。更大DPI导出不会增加原始栅格证据细节。QA对SVG/PDF嵌入图片的像素与最终放置尺寸测有效DPI；不支持的旋转/skew或复杂geometry保持UNVERIFIED。

制作后逐图查看最终PNG/PDF，再做联系表。核对轴与单位、色条范围、语义颜色、字号、图例、标注与图片尺度，不能仅看SVG对象数就视觉PASS。目标期刊格式/尺寸/字体有已核实来源才用于投稿门槛。

`theme.semantic_colors={"control":"#0072B2","treated":"#D55E00"}`按组/series名称分配实际绘图颜色，重排顺序不改变语义。QA对实际render.semantic_colors与同名语义及主题比较。figure.quantity_units可声明共享量ID及单位（如`{"signal":"mV"}`），terms可声明同名术语解释；跨图自动检查只比较明确共享ID，不强迫不同物理量使用同一单位。未声明的单位/术语共识保持UNVERIFIED，不能通过猜测补充。

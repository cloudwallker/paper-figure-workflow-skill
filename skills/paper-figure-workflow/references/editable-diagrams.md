# 可编辑示意图

type=diagram；声明width_mm/height_mm。每个node有稳定id、label、x/y/width/height（毫米）。edge有id/source/target/relation/label，可选forbidden_edges。箭头表示因果、激活、抑制或处理顺序时明确关系，不在美化中自增科学连线。

```json
{"id":"F001","role":"main","type":"diagram","width_mm":120,"height_mm":55,
 "nodes":[{"id":"a","label":"输入","x":10,"y":20,"width":35,"height":15},{"id":"b","label":"输出","x":75,"y":20,"width":35,"height":15}],
 "edges":[{"id":"step","source":"a","target":"b","relation":"process"}],
 "forbidden_edges":[{"source":"b","target":"a"}],"science_evidence":"方法第二段，作者待确认"}
```

输出SVG与Draw.io XML的节点、文字和边独立可编辑；同时保存关系spec。悬空节点、重复/保留ID、越界几何与禁止关系拒绝构建。结构保真PASS只证明与spec一致，不证明spec科学正确。

预览核对所有字、箭头端点、方向、抑制T端、标签位置与可读性；需要科学解释时把实际关系清单交作者确认。接受人工修改后不让自动重画覆盖；按项目CONFLICT/adopt流程处理。

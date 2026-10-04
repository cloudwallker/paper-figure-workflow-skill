# QA与交付

运行 `qa ROOT` 阅读实际checks和completion。每项保存code/status/evidence/scope；NA需适用性理由，但科学必需项缺依据不允许绕过。脚本尺寸通过、结构与spec一致、作者科学确认、Agent视觉审查各有独立范围。

confirm示例只用于真正已完成的操作：

```powershell
& $PYTHON $RUNNER confirm $ROOT F001 --layer visual --actor agent --evidence '已查看当前PNG，三节点文字完整，连线与节点spec逐项一致'
```

science只接受实际作者或已授权专家的明确依据，Agent不能默认冒充。确认绑定当前input/spec/export hash，变更后失效。

| 完成层级 | 必需证据 |
| --- | --- |
| 审阅包 | 所有计划项有当前产物、来源与待验证清单 |
| 图件制作 | 当前最终源/导出、caption/引用、有效science/visual/technical检查，跨图一致 |
| 稿件整合 | 进一步具备实际最终文稿渲染/编译、嵌入与引用复核 |
| 投稿 | 已核实有来源的目标规格与对应检查、全部计划主图/补充图入包 |

内部完整包带允许复制的输入、源、当前产物/历史、接受图片、runtime、固定依赖、重建入口与清单。实际在新位置重建才记录verified_rebuild，不因复制完成就宣称验证。需环境字体与Inkscape等工具，依赖要求随包说明；没有这些能力明确阻塞导出，而非悄悄转格式。

share包按材料权限删除受限输入及衍生图、旧稿件/源码快照，重新生成允许的索引。列缺项与需要的获取条件；缺必需输入不得rebuildable=true。不要将.env、密钥、用户私有路径/账户配置与缓存装入包。

首次和返修交付均看整套联系表，逐图文件/来源/数值/编辑粒度核对。返修报告以意见ID、稳定图ID、变化字段、版本、状态和残留问题组织；只有实际完成对应修改与审查才resolved。

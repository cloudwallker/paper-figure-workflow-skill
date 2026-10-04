# 项目状态与返修

`ROOT/project.json` 是权威状态；build、inputs、reviews、requests和delivery都在论文项目中，与Skill安装目录独立。建议ROOT为论文目录下的`.paper-figures`。安装更新不会移动此目录。

图件ID使用大写字母、数字、短横线/下划线，例如F001、S001、P_IMAGE。`role=main|supplement|panel` 决定派生编号；main为Figure 1，supplement为Figure S1，panel无论文编号。composition.panels[].figure_id或depends_on建立依赖，禁止循环。

```powershell
& $PYTHON $RUNNER build $ROOT --only F004
& $PYTHON $RUNNER refresh $ROOT
& $PYTHON $RUNNER reorder $ROOT F002 F001 P_IMAGE F003 S001
& $PYTHON $RUNNER revise $ROOT F004 'patch.json' --reason 'R1 要求补充面板说明'
```

reorder列表必须恰好包含当前所有ID；内部身份稳定，重排只更新文稿与包。build --only自动包含必需的依赖，已有效的无关图不重画。

状态：PLANNED、BUILDING、BUILT、STALE、BLOCKED、CONFLICT。BUILT只表示当前产物存在且版本一致。实际错误保存在build_error；plot.error仍是统计误差定义，不可覆盖。崩溃后status核对已存在产物，再重试需要的图，不重复全部外部调用。

构建生成独立版本目录；旧产物保留history。`restore ROOT ID BUILD_ID`恢复历史产物但保留待重新核对状态，不能把旧图当新数据结果。数据修改前复制原始输入到版本目录；若需要连数据与spec一起回退，先恢复那版输入和saved spec，运行refresh再构建。

人工编辑：先保存diff和旧源。受保护输出/源发生变化时自动CONFLICT，不覆盖；检查修改后的源、PDF和PNG一致后 `adopt ROOT ID --evidence '具体修改与重新导出依据'`，重新完成visual/technical审查。采用不会替科学确认。

审稿材料由review命令归档。建立review items：id、原意见、figure_ids、要求、处理状态、修改理由、输入/版本与diff。意见涉及科学解释时保留作者待审；不要因已保存意见就自动标resolved。实施变更后把对应revision_log链接到该意见，更新文稿/包并核查无关构建ID保留。

```powershell
& $PYTHON $RUNNER review $ROOT 'review-items.json'
& $PYTHON $RUNNER revise $ROOT F004 'patch.json' --reason 'R1 增加面板说明'
& $PYTHON $RUNNER build $ROOT --only F004
& $PYTHON $RUNNER update-review $ROOT R1 --status addressed --evidence 'R1 的新版图件已生成，等待作者核对'
```

意见文件可为items数组：`[{"id":"R1","figure_ids":["F004"],"comment":"增加面板说明","category":"visual"}]`。未知图件ID被拒绝；同名意见更新保留history。addressed要求revision_log明确引用R1且图为当前BUILT；resolved还需当前visual/technical确认，science类还需真实作者science确认。`reviews/revision-report.json/md`记录新旧状态和构建版本。

已采用的人工布局在输入或规格变化时保留为CONFLICT，不被默认重画覆盖。先决定将改动移植到新源，或取得明确重绘决定后调用 `approve-rebuild ROOT ID --evidence '具体保存/移植旧人工版本及重绘理由'`，再build；旧人工版本始终留在history。未采用的文件修改先完成adopt，不能用批准重绘跳过归档。

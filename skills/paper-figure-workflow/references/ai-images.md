# 宿主概念生图

AI服务是宿主能力，Python adapter不调用模型。允许概念插图、图形摘要、背景或明确示意，不生成/篡改实测数据或实验证据。先核实实际native imagegen工具，再选择用户已授权provider和最多轮次，保存prompt及参考角色。

```powershell
& $PYTHON $RUNNER ai-request $ROOT F006 --prompt-file 'prompt.txt' --capability --provider native --max-rounds 2
```

读返回值：status=PENDING且should_dispatch=true才可准备一次调用；同pending请求恢复时false，先查已派发记录与工具结果，不自动重发。工具调用前 `ai-dispatch ROOT F006 --evidence '本轮提供商、授权与调用范围'` 保存检查点，再通过宿主工具生成。不支持工具时capability不写true，明确BLOCKED；不伪装成依赖缺失的本地Python库。

工具结果先实际查看，核对用户规格、关系、文字和不得改变的内容；再 `ai-accept ROOT F006 IMAGE --evidence '具体审查依据及局限'`。accept复制到论文项目，保存SHA256/requestID/provider/round，原宿主图片保留。width/height遵循原像素比例；栅格最终有效DPI以真实像素为准。

失败需保存依据，`ai-retry --reason '真实失败与本轮范围'`才有限加轮次；预算耗尽BLOCKED。不暗切provider。`ai-cancel --evidence '用户取消/明确弃用依据'`停止待调用任务。accepted后的重建始终复用图片，不重新生成像素；新prompt开启新版本，旧request与accepted图片保留。需要编辑本地图时先查看，再用宿主imagegen的已见目标语义，保存不变量与新版本。

无工具时告知受影响图件并保留未完成状态，其他有输入的图继续。用户授权后可选原生SVG示意路线；不能擅自把明确要求AI的任务替换后宣称已完成。

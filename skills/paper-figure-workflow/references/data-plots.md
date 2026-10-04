# 数据绘图约定

支持CSV/TSV和命名或索引XLSX工作表；含空格/中文的相对路径保持原样。先profile_table查看列、缺失、工作表和未计算公式。XLSX无缓存公式拒绝当成普通缺失值；缓存公式仍待作者验证。

| plot_type | mapping 必需字段 | 额外约定 |
| --- | --- | --- |
| group | group,value,unit | aggregation；error；同单位技术重复需unit_aggregation |
| paired | group,value,unit | order；pair_policy；aggregation；error |
| scatter | x,y | 可选unit/series；不自动加回归或相关性结论 |
| line | x,y | sort_x必须明确；保留原始连接顺序或排序依据 |
| timecourse | x,value,unit | sort_x；series可选；aggregation/error；重复时间不视为独立样本 |
| heatmap | row,column,value | 顺序、缺格策略、色条单位与共同vmin/vmax |
| effects | label,estimate,lower,upper | interval.type/source，CI需要level；用户已验证分析结果 |

统计示例：`aggregation="mean"`，`error={"type":"sd"}`。支持sd/sem/ci/none；CI记录method=t或bootstrap、level、seed和n_resamples。n是声明的独立单位数，不能用行数或技术重复冒充。

missing_policy默认error；显式drop会保存被排除的行与理由。paired缺失需明确pair_policy=complete_cases，保存excluded_units；不补值。不同实验组有同一unit时普通独立分组图会拒绝，应明确配对设计。SD/SEM不能在n=1时伪计算。

弱效应、负值、区间过零、无显著性均正常绘图。不改变轴范围来隐去不利数据。复杂嵌套模型、纵向推断与变换先接入有来源的验证分析表；第一版不静默执行transforms或替作者选择模型。

产物含SVG/PDF/PNG、metadata、未过滤CSV查看快照、original_data、spec、theme和portable plot.py/plot_runtime.py。源码复制到新目录后可独立运行；使用同一原始XLSX与sheet保留单元格类型。SVG文字保留live text。caption从metadata读取n、汇总、单位与误差，不能从图上目测抄数。

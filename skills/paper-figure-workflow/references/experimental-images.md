# 实验图片

type=image，input为项目原始PNG/JPEG/TIFF。原图永不覆盖；width_mm是排版宽度，不是物理标定。保留像素长宽比，不把拉伸当调整尺寸。

crop=[left,top,right,bottom]为原图像素坐标。16位TIFF必须明确window=[low,high]后生成8位显示副本；原数据不变。同一比较批次声明batch_id与batch_policy（crop/window），全批实际政策必须一致；不能逐图调亮以制造差异。

比例尺需要calibration={units_per_pixel,unit,source}以及scale_bar={length,unit}。来源须为真实仪器标定、用户文件或明确合成fixture定义；不能从PNG DPI、画布尺寸或常见仪器经验猜标定。未标定图片可显示，但不能添加物理比例尺，适用科学审查仍未完成。

annotations=[{id,text,x_mm,y_mm}]单独进入vector overlay。输出原图hash、显示PNG、包含图片与live标签的SVG、独立overlay SVG、processing记录和最终PDF/PNG。图片内容仍是栅格。不得用生成式模型修复、补全或更换实测证据；raw专业格式及非方形像素进入专家分支。

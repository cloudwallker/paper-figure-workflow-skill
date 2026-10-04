# Third-party notices / 第三方依赖说明

Copyright (c) 2026 cloudwallker.

PaperFigure Workflow source code and documentation are licensed under the MIT License. See `LICENSE`. Dependency copyrights and licenses remain separate; this repository does not relicense third-party software or user materials.

PaperFigure Workflow 的代码与文档采用 MIT 许可证，见 `LICENSE`。第三方依赖保留各自的版权与许可证；本项目许可证不替用户授予论文、实验数据、参考图或生成服务素材的传播权。

Python, Inkscape, fonts, dependency binaries and user papers are not bundled in the Skill. Dependencies are installed into a separate Python environment. Use the Python-version-specific lock file; installation receipts record the actual backend versions.

Skill 不捆绑 Python、Inkscape、字体、依赖二进制或用户论文。依赖安装在独立 Python 环境中；请使用对应版本的锁文件，安装记录会保存实际后端版本。

| Dependency | Role | License | Primary source |
| --- | --- | --- | --- |
| NumPy | Arrays, image windows, bootstrap | BSD-3-Clause; bundled components retain their notices | https://github.com/numpy/numpy |
| SciPy | Intervals and statistical helpers | BSD-3-Clause; bundled components retain their notices | https://github.com/scipy/scipy |
| Matplotlib | Scientific plots and SVG text | Matplotlib license (PSF-derived) | https://github.com/matplotlib/matplotlib |
| pandas | Tabular interoperability | BSD-3-Clause | https://github.com/pandas-dev/pandas |
| openpyxl | XLSX sheets | MIT | https://foss.heptapod.net/openpyxl/openpyxl |
| Pillow | Raster reading and TIFF export | MIT-CMU / HPND variants | https://github.com/python-pillow/Pillow |
| lxml | SVG/XML objects | BSD-3-Clause; libxml2/libxslt retain their notices | https://github.com/lxml/lxml |
| svgutils | SVG interoperability | MIT | https://github.com/btel/svg_utils |
| python-docx | DOCX resources and figure book | MIT | https://github.com/python-openxml/python-docx |
| pypdfium2 / PDFium | PDF text, page objects and rendering | Apache-2.0 OR BSD-3-Clause for bindings; BSD-style PDFium and bundled dependency notices | https://pypi.org/project/pypdfium2/ |
| pypdf | PDF dictionaries and geometry | BSD-3-Clause | https://github.com/py-pdf/pypdf |
| jsonschema | Schema interoperability | MIT | https://github.com/python-jsonschema/jsonschema |
| PyYAML | Skill metadata verification | MIT | https://github.com/yaml/pyyaml |
| ReportLab | Synthetic PDF test fixtures and verification utilities | BSD | https://hg.reportlab.com/hg-public/reportlab |
| svglib (development lock only) | SVG interoperability utility | LGPL-3.0-or-later | https://github.com/deeplook/svglib |
| Inkscape (external application) | SVG export to physical-size PDF/PNG | GPL-3.0-or-later | https://inkscape.org/ |

The default PDF backend uses pypdfium2 and pypdf. PyMuPDF is not required. Installed wheels include their own notices and license files, including PDFium's third-party components. External Inkscape remains a separately installed application under its own license.

默认 PDF 后端使用 pypdfium2 和 pypdf，不依赖 PyMuPDF。安装的 wheel 自带许可证与声明，包括 PDFium 的第三方组件；外部 Inkscape 作为独立应用保留其许可证。

Host image-generation services are external tool interfaces. Generated assets remain subject to the applicable service terms and the rights of their source materials.

宿主生图服务是外部工具接口；生成素材仍遵循服务条款及原始材料权利。

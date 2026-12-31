# paper-layout-zh · 论文原版式中译

A Codex skill for translating English research papers into Simplified Chinese directly on the original PDF pages. It preserves the page layout, keeps figures and equations in place, and provides tools for visual review.

把英文论文的文字换成中文，沿用原论文的版面。双栏论文仍然是双栏，两栏都排中文。适用于不同学科的整篇论文或指定页。

## 安装

将仓库直接克隆到个人技能目录。下面的命令使用默认位置，如果你设置过 `CODEX_HOME`，请使用该目录下的 `skills`。已有同名技能时先检查本地版本，避免覆盖个人修改。

**Windows PowerShell**

```powershell
git clone https://github.com/Shyizi3694/paper-layout-zh.git "$HOME\.codex\skills\paper-layout-zh"
```

**macOS / Linux**

```bash
git clone https://github.com/Shyizi3694/paper-layout-zh.git "$HOME/.codex/skills/paper-layout-zh"
```

在 Codex 中打开存放论文的项目，启动新会话并输入以下提示。

> $paper-layout-zh 请将 paper.pdf 翻译成简体中文 PDF，保留原排版，翻译图中标签和表头，逐页检查。保留英文原件。

也可以限定范围。

> $paper-layout-zh 只翻译这篇论文的前 6 页，保留其他原页，公式、实验数据和参考文献条目保持原样。

## 工作方式

1. **识别版面**　读取原页的尺寸、文本块和位置，通过清晰预览及可选网格定位段落、表格和图中标签。
2. **翻译与排版**　由智能体结合论文语境翻译、选择区域和调整断行。排版引擎将可选择的中文写入 PDF 副本，尽可能保留原图、矢量线条、公式和编号。
3. **验收**　比较页数、裁剪框、图片、数字引文和小数。对指定公式等保护区逐像素比对，再渲染页面检查遮挡和漏译。

三个 Python 工具负责定位、排版和校验。它们不包含翻译模型，单独安装依赖不会自动翻译。也可以手工编写译文和区域映射，参见[原位排版示例](references/typesetting.md)。

## 环境

已在 Windows 和 Python 3.11 上测试。使用 [PyMuPDF 和 ReportLab](scripts/requirements.txt)。在仓库根目录可用独立环境安装依赖并试运行检查器。

```powershell
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r scripts\requirements.txt
& .\.venv\Scripts\python.exe scripts\inspect_pages.py --help
```

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r scripts/requirements.txt
.venv/bin/python scripts/inspect_pages.py --help
```

字体需要单独提供。默认使用 Windows 字体目录。其他平台或缺少默认字体时，将 `PAPER_ZH_FONT_MAP` 指向本地 UTF-8 JSON 文件，填写可嵌入的 TrueType 字体路径及从 0 开始的字体序号。示例中的路径需要替换为实际文件。

```json
{
  "zh": ["/path/to/Chinese-Regular.ttf", 0],
  "zhb": ["/path/to/Chinese-Bold.ttf", 0],
  "latin": ["/path/to/Latin-Regular.ttf", 0]
}
```

## 使用边界

- 中文字宽和英文不同，段落在原栏内可能重新断行。扫描件、复杂行内公式、图片中的文字和链接热区需要特别复核。
- 点阵图片的内容摘要相同，也可能有标签被遮住。自动检查不能替代视觉检查或翻译校对。
- 建议在仓库外处理论文。预览、区域映射和检查报告可能包含原文、译文及本地路径。使用智能体处理未公开论文前，请了解所用模型服务的数据处理方式。

## 许可

本仓库的原创代码和说明采用 [MIT License](LICENSE)。第三方依赖、字体和论文各自适用其授权条款。PyMuPDF 提供 [AGPL 与商业许可](https://pymupdf.readthedocs.io/en/latest/about.html)。仓库不分发论文、字体、模型或依赖二进制文件。

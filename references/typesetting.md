# 原位排版与检查

## 环境与定位

以下 PowerShell 命令从工作目录执行。`$sk` 取实际技能目录。优先复用已有环境，依赖缺失时用 Python 3.11 创建独立虚拟环境并安装 `scripts/requirements.txt`。无需把论文发给外部翻译服务。

```powershell
$base = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$sk = Join-Path $base 'skills\paper-layout-zh'
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$py = Join-Path $base 'venvs\paper-layout-zh\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $py)) {
    python -m venv (Join-Path $base 'venvs\paper-layout-zh')
}
& $py -c 'import pymupdf, reportlab'
if ($LASTEXITCODE -ne 0) { & $py -m pip install -r "$sk\scripts\requirements.txt" }
$env:PYTHONPATH = "$sk\scripts"
& $py "$sk\scripts\inspect_pages.py" original.pdf --pages 1 --render source --grid 25 --json page1.json
```

将示例文件名换成实际路径。`--pages 1,3-5` 指 PDF 文件中的页序，从 1 起。省略则处理全部页。`--render source` 生成 `page-001.png`，另加 `--grid 25` 输出带 25 pt 坐标网格的 `page-001.grid.png`。`--json` 记录完整文本块、行、字体和坐标。查看完整页面确认阅读顺序，密集区域可用 `--dpi 220`。所有选区均为未旋转的可见页，原点在左上，x 向右、y 向下，单位 pt，像素换算为 `pt = px × 72 / dpi`。输出恢复各页原有旋转。

## 映射

在工作目录写 `layout.py`。下面的坐标仅演示调用方式，按实际 PDF 重新测量。初次使用新输出名。只对自己的临时试排文件设 `overwrite=True`。

```python
from paper_layout import Paper

d = Paper("original.pdf", "candidate.pdf", title="自适应视频采样", stats="regions.json")
p = d[1]
p.head(50, 58, 546, 91, "自适应视频采样", 16, align="center")
p.head(50, 137, 286, 155, "摘要", 12, align="center")
p.box(50, 158, 286, 191, "我们研究视频流中的**自适应采样**。", 10.3, indent=1)
# 中间的公式及编号用原 PDF 的对象，跳过相应区域。
p.box(50, 228, 286, 248, "式（1）给出了采样概率 [1]。", 10)
p.label(352, 175, 407, 191, "采样器", 8, fill=None)
p.cap(311, 245, 546, 263, "图 1　采样流程。", 9)
d.save()
d.close()
```

- `d[n].src` 是原始 PyMuPDF 页。`box(x0, y0, x1, y1, text, size=10, ...)` 默认清除框内可选择文字，加白色底并写中文。`head` 默认为 11 pt 黑体，`cap` 为 9 pt 题注，`label` 为 8 pt 居中标签。`**文字**` 加粗。`\n` 分段，`indent=1` 使各段首行缩进一字，`indent=-1` 跳过第一段缩进。`align` 可为 `justify/left/center/right`，`valign` 可为 `fit/top/center/bottom`，`lead` 为行距倍数，`pad` 为框内边距。`color` 和 `fill` 接受 `#RRGGBB`。
- `fill=None` 清除文字而不铺底，适用于彩色矢量图、表格和公式旁小框。无法清除照片或转曲路径中的字。均匀底色上的栅格文字可只遮住字形，局部铺相同颜色。`erase=False` 仅追加文字。`p.blank(x0,y0,x1,y1,fill=...)` 和 `p.line(x0,y0,x1,y1,width=0.5,color=...)` 可用于精确修补。擦除区与绘制区不同时先 `blank`，再用 `erase=False` 写字。留意跨出框的字形和小数点。避免一块底色覆盖整表或整图。
- 括号中的引文如 `[12, 15]`、拉丁单词和简短变量下标如 `x_t` 可在正文排版。引擎不会解析 LaTeX。逐一检查变量、希腊字符和上下标。原书签默认沿用，调用 `p.mark("方法")` 则改用自建的整套一级书签。脚本会尝试把具有明确目标和对应数字的 TeX 内部引文链接移到新位置。无法确定的图表跳转、脚注或网址热区可能丢失，检查 lost links 提示，必要时按新坐标重建，避免把链接留在不相干的文字上。
- 对长文可建 UTF-8 `draft.txt`，每页用独占一行的 `## 1`、`## 2` 分隔，之后每个非空行一个文本单元。用 `Paper(..., draft="draft.txt")` 和检查器的 `--draft draft.txt` 读同一份稿件。`p.t[1]` 是当页第一行，行首 `### ` 和 `> ` 会去掉。`text` 可传行号或混合列表，如 `[2, 3, "补足同一段的后半句"]`。纯数字文本应传字符串。临时稿只提供文字，版面完全由映射决定。
- 默认读取 Windows 字体目录的宋体、黑体、微软雅黑和 Times New Roman 等 TrueType 字体。可将 `PAPER_ZH_FONTS` 设为字体目录，或用 `PAPER_ZH_FONT_MAP` 指向 UTF-8 JSON，如 `{"zh":["D:/Fonts/Chinese.ttf",0],"zhb":["D:/Fonts/Bold.ttf",0]}`。键可用 `zh, zhb, latin, latinb, sans, sansb, cal, math, sym`，第二项是从 0 起的 TTC 字体序号。使用允许嵌入的字体。缺字时补充相应字库或保留原公式，不能用方框替代。

## 生成与验收

```powershell
& $py .\layout.py
& $py "$sk\scripts\verify_layout.py" original.pdf candidate.pdf --protect protect.json --json audit.json
& $py "$sk\scripts\inspect_pages.py" candidate.pdf --render result --dpi 150 --quiet
```

`protect.json` 从原页量取不应改变的区域，按下例记录。没有保护区时省略 `--protect protect.json`。

```json
[{"page":1,"rect":[51,194,285,225],"name":"式（1）"}]
```

检查器逐页对比尺寸、旋转、嵌入图片和指定区域的 144 dpi 像素，提示小数、数字引文、长英文和未翻译页。退出码 1 表示结构或保护区有差异，2 表示参数或输入异常。退出码 0 仍可能有警告。参考文献、专名或特意保留的页可能触发提示。`regions.json` 保存各框内容、实际字号、行数和留白。核对原文与区域映射，尤其检查被删漏的段落、整数、公式编号和图内栅格文字。若页面几何、遮罩或字体有疑点，另用 `pdftoppm -png -r 150 candidate.pdf check` 验证。

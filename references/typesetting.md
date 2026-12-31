# 原位排版与检查

## 环境与定位

以下命令从论文的独立工作目录执行。将启动器路径指向本次加载的技能目录。首次运行优先使用已安装的 Python 3.10+（推荐 3.11/3.12），包括 Codex 提供的兼容 Python。`doctor` 只需在新环境或变更配置后执行一次。先完成初始化，再并行处理多篇论文。

**Windows PowerShell**

```powershell
$base = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$run = Join-Path $base 'skills/paper-layout-zh/scripts/run.py'
python "$run" doctor
python "$run" inspect original.pdf --pages 1 --render source --grid 25 --json page1.json
```

**macOS / Linux**

```bash
run="${CODEX_HOME:-$HOME/.codex}/skills/paper-layout-zh/scripts/run.py"
python3 "$run" doctor
python3 "$run" inspect original.pdf --pages 1 --render source --grid 25 --json page1.json
```

`run.py` 在 `$CODEX_HOME/venvs/paper-layout-zh`（缺省 `~/.codex/venvs/paper-layout-zh`）创建独立环境，按 `scripts/requirements.txt` 安装依赖。首次安装需要包源或事先准备的离线 wheel，依赖版本匹配后不会重复联网安装。不必手动激活环境或设置 `PYTHONPATH`。使用 `PAPER_ZH_VENV` 可换成另一个可写目录。如果默认环境已有其他工具且依赖冲突，指定新的独立目录，保留用户环境。缺少 `ensurepip` 时启动器会尝试已有的 `uv` 或兼容的宿主 pip，必要时换用带完整 venv 组件的解释器。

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

## 字体

`doctor` 列出各角色实际使用的字体。`auto` 模式在系统及用户目录检测常用字体，按简体字形、字重等挑选 TTC 中的具体字面。自动候选不合适时，使用依赖自带的 Droid Sans Fallback、Bitstream Vera 和技能目录的 `assets/DejaVuSans.ttf` 补字。没有独立中文粗体时对常规字形轻微描边。辅助字符缺失时会报出字符及 Unicode 码位，先保留原公式或明确指定具有该字形的可嵌入静态 TrueType 字体。

- 强制统一字体时，PowerShell 使用 `$env:PAPER_ZH_FONT_MODE='bundled'`，macOS / Linux 使用 `export PAPER_ZH_FONT_MODE=bundled`。此模式跳过系统目录和自定义映射。恢复 `auto` 后重启命令即可。
- `PAPER_ZH_FONTS` 指定替代搜索目录。任意文件名可用 `PAPER_ZH_FONT_MAP` 指向 UTF-8 JSON。相对路径可以相对映射文件解析。键支持 `zh, zhb, latin, latinb, sans, sansb, cal, math, sym`，第二项为从 0 开始的 TTC 索引。显式指定的字体不兼容时会指出原因。不要使用 CFF 轮廓、未实例化的可变字体或禁止嵌入的字面。

```json
{"zh":["Chinese-Regular.ttf",0],"zhb":["Chinese-Bold.ttf",0]}
```

## 生成与验收

只执行自己创建或已经核对过的映射脚本。使用上文设置的启动器路径，命令中的相对路径按当前工作目录解析。

**Windows PowerShell**

```powershell
python "$run" render layout.py
python "$run" verify original.pdf candidate.pdf --protect protect.json --json audit.json
python "$run" inspect candidate.pdf --render result --dpi 150 --quiet
```

**macOS / Linux**

```bash
python3 "$run" render layout.py
python3 "$run" verify original.pdf candidate.pdf --protect protect.json --json audit.json
python3 "$run" inspect candidate.pdf --render result --dpi 150 --quiet
```

`protect.json` 从原页量取不应改变的区域，按下例记录。没有保护区时省略 `--protect protect.json`。

```json
[{"page":1,"rect":[51,194,285,225],"name":"式（1）"}]
```

检查器逐页对比尺寸、旋转、嵌入图片和指定区域的 144 dpi 像素，提示小数、数字引文、长英文和未翻译页。退出码 1 表示结构或保护区有差异，2 表示参数或输入异常。退出码 0 仍可能有警告。参考文献、专名或特意保留的页可能触发提示。`regions.json` 保存各框内容、实际字号、行数和留白。核对原文与区域映射，尤其检查被删漏的段落、整数、公式编号和图内栅格文字。若页面几何、遮罩或字体有疑点，另用 `pdftoppm -png -r 150 candidate.pdf check` 验证。

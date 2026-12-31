# paper-layout-zh · 论文原版式中译

[![Cross-platform PDF tests](https://github.com/Shyizi3694/paper-layout-zh/actions/workflows/platforms.yml/badge.svg?branch=main)](https://github.com/Shyizi3694/paper-layout-zh/actions/workflows/platforms.yml)

A Codex skill for translating academic PDFs from English to Simplified Chinese on Windows, macOS and Linux. It keeps the original pages, columns, diagrams and equations, with automatic font selection and an offline font fallback.

把论文的英文替换成中文，在原来的区域内排版。原文是双栏，译文仍是双栏。适用于不同学科的整篇论文或指定页。Codex 负责翻译和选区，Python 工具负责定位、排版与校验。

## 安装和使用

准备 Git 和 **Python 3.10 或更高版本**，推荐 Python 3.11 或 3.12。首次使用需要能从 PyPI 或配置的镜像安装依赖。中文字体、虚拟环境、命令搜索路径均由工具处理。

**Windows PowerShell**

```powershell
$base = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$skill = Join-Path $base 'skills/paper-layout-zh'
git clone https://github.com/Shyizi3694/paper-layout-zh.git "$skill"
python "$skill/scripts/run.py" doctor
```

**macOS / Linux**

```bash
skill="${CODEX_HOME:-$HOME/.codex}/skills/paper-layout-zh"
git clone https://github.com/Shyizi3694/paper-layout-zh.git "$skill"
python3 "$skill/scripts/run.py" doctor
```

已通过 Git 安装的用户可以用 `git -C "$skill" pull --ff-only` 更新，保留本地修改前先检查工作区。也可以[下载 ZIP](https://github.com/Shyizi3694/paper-layout-zh/archive/refs/heads/main.zip)，将解压后的完整目录命名为 `paper-layout-zh` 并放入个人技能目录。`SKILL.md`、`scripts/` 和 `assets/` 应位于同一层。

最后一条 `doctor` 命令是可选自检。看到 `Font check passed` 即表示依赖与样例字形可用。之后在论文项目里新建 Codex 会话，直接输入下面的请求。

> $paper-layout-zh 把 paper.pdf 译成中文，保留原论文排版、公式和图表位置，逐页检查译本，保留英文原件。

> $paper-layout-zh 只翻译第 1–6 页，其余页原样保留。

## 跨平台运行

- **环境**　统一入口 [scripts/run.py](scripts/run.py) 自动创建或复用 `$CODEX_HOME/venvs/paper-layout-zh`，未设置时使用 `~/.codex/venvs/paper-layout-zh`。依赖版本匹配时跳过安装，无需手工激活环境。可用 `PAPER_ZH_VENV` 指定独立目录。
- **字体**　默认查找系统和用户字体目录中的常用中英文字体。Windows 会尝试宋体、黑体、微软雅黑，macOS 会尝试 Songti、PingFang、STHeiti，Linux 会尝试 Noto、文泉驿、DejaVu 等。逐一检测 TrueType 轮廓、TTC 子字体、嵌入限制和字形覆盖，跳过不适用的自动候选。
- **无系统中文字体**　自动使用 PyMuPDF 自带的 Droid Sans Fallback、ReportLab 自带的 Vera 和仓库中的 DejaVu Sans，补足中文、拉丁字母、数学符号及上下标。字体按需嵌入 PDF，无需另外下载或向操作系统安装。依赖就绪后，定位、排版、校验可在离线环境执行。翻译是否需要联网取决于所用智能体。
- **自定义**　将 `PAPER_ZH_FONT_MODE` 设为 `bundled` 可忽略本机字体和自定义配置，使不同电脑使用同一套字体。默认值为 `auto`，支持 `PAPER_ZH_FONTS` 和 `PAPER_ZH_FONT_MAP`。详见[实操与字体配置](references/typesetting.md)。

## 命令行与测试

在仓库根目录运行以下命令，macOS / Linux 下可将 `python` 换成 `python3`。

```text
python scripts/run.py doctor
python scripts/run.py inspect original.pdf --pages 1,3-5 --render source --grid 25 --json blocks.json
python scripts/run.py render layout.py
python scripts/run.py verify original.pdf candidate.pdf --protect protect.json --json audit.json
```

`layout.py` 是针对当前论文编写的区域映射脚本，会执行 Python 代码。只运行可信脚本。`protect.json` 是可选的保护区列表。请参考[排版示例](references/typesetting.md)。仅运行安装命令不会翻译论文。

[GitHub Actions](https://github.com/Shyizi3694/paper-layout-zh/actions/workflows/platforms.yml) 在 Windows、macOS（Apple Silicon 和 Intel）和 Ubuntu 上执行测试。每个任务从空环境开始，分别在自动选字和强制备用字体模式下生成并核对合成论文。测试涵盖中文路径、数学符号、字体嵌入、跨行引文、图表和公式保护、旋转裁剪页与原件保护。仓库不包含用户论文。

## 常见问题

- **系统 Python 太旧或缺少 venv**　改用带有 `venv` 和 `ensurepip` 的 Python 3.11/3.12。Windows 也可用 `py -3.11`。部分 Linux 发行版需安装对应版本的 `python3-venv`。启动器也可借助已有的 `uv` 安装依赖。
- **找不到自定义字体**　先移除已失效的映射，或使用 `bundled` 模式验证默认字体。特殊字符仍缺字时，请指定包含该字形的可嵌入 TrueType 字体，或划出选区保留原公式。
- **精度与隐私**　中英文字宽不同，段落会在原区域内重新断行。自动检查无法判断语义，扫描页、图内文字、复杂行内公式和链接热区需要视觉复核。请在仓库外处理论文，避免误提交含正文及本地路径的预览、译稿或检查报告。

## 许可

原创代码及说明使用 [MIT License](LICENSE)。[DejaVuSans.ttf](assets/DejaVuSans.ttf) 来自 [Matplotlib v3.10.8 的字体目录](https://github.com/matplotlib/matplotlib/tree/v3.10.8/lib/matplotlib/mpl-data/fonts/ttf)，原字体未经改动，保留[独立字体许可](assets/LICENSE_DEJAVU)。PyMuPDF 提供 [AGPL 和商业许可](https://pymupdf.readthedocs.io/en/latest/about.html)。依赖、系统字体和论文各自适用其授权条款。

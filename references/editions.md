# 版式选择与交付

下面的 `python scripts/run.py` 以仓库根目录为例。在论文目录操作时将脚本换成实际绝对路径，Windows 可用 `py -3.11`，macOS 和 Linux 通常用 `python3`。参数中有空格时加引号。

## 读取或修改偏好

`prefs` 只使用 Python 标准库。自然语言由 Codex 理解，脚本接收确定的动作和模式。可用 `original parallel sentence paragraph`、`1 2 3 4`、`① ② ③ ④` 或对应中文名称。数字按四项固定编号，不随筛选重新编号。可用空格或逗号分隔。

| 意图 | 交给启动器的参数 | 是否更改默认值 |
| --- | --- | --- |
| 帮我翻译 | `prefs resolve` | 否 |
| 只要双语 | `prefs resolve --bilingual` | 否 |
| 只要逐段 | `prefs resolve --modes paragraph` | 否 |
| 这次再加左右 | `prefs resolve --add parallel` | 否 |
| 当前默认是什么 | `prefs show` | 否 |
| 以后默认左右和逐句 | `prefs set parallel sentence` | 是 |
| 以后也保留纯中文 | `prefs add original` | 是 |
| 取消默认逐句 | `prefs remove sentence` | 是 |
| 忘记偏好 | `prefs reset` | 是 |

当 `reason` 为 `ask`，只展示 `choices` 内的选项。示例提示为“你习惯哪种版式？可多选，我会记住你的选择。① 中文原版式　② 左右对照　③ 逐句对照　④ 逐段对照。”首次无偏好且只要求双语时仅提供 ②、③、④。若已有中文原版式偏好，就明确说明只询问这次要哪种双语版。客户端不支持复选框时接受一条消息回复多项。

偏好位于 `$CODEX_HOME/paper-layout-zh/preferences.json`，未设置时使用 `~/.codex/paper-layout-zh/preferences.json`。只保存格式版本和模式列表，作用于本机当前用户。删除最后一个选项等效于重置。配置异常时不自动覆盖，告知用户并用明确的 `--modes` 继续。用户要求恢复初始设置时才执行重置。

## 从已核对的材料生成多版

`editions` 接收英文 PDF，以及所选版式需要的翻译成果。按需准备，不需要将原文发送到外部服务。

| 选项 | 用途 |
| --- | --- |
| `--layout layout.pdf` | 中文原版式及左右版使用的同页原位译本。若同时需要两版，只准备一次。 |
| `--protect zones.json` | 可选。复核原位译本的关键区域，与 `verify` 的参数一致。 |
| `--layout-audit pair.json` | 可选。复用原位译本时，传入此前 `verify --json` 生成的原件及译本指纹报告。 |
| `--content content.json` | 逐句及逐段的[已核对双语记录](reflow.md)。使用本次 `inspect --json` 的 `source_sha256`。 |
| `--paper double` | [左右对照](parallel.md)默认双倍宽。还可用 `a4`、`letter`、`source` 指定横向打印纸张。 |
| `--excerpt` | 用户只要节选时使用。允许纵向内容省略未选页面，文件名加 `-excerpt`。不会自动裁减成对的整页 PDF。 |
| `--name paper` | 可选。使用不含路径的文件名主体。建议给选页、不同版本和补充材料各自命名。 |
| `--output-dir Chinese` | 设置输出目录。若目标已存在，会另取带序号的名称。 |
| `--audit-dir work/checks` | 保存各版检查报告。默认在成品目录的 `.checks`，含本地来源信息，留在本机。 |

例如，先用 `inspect` 获取页面坐标和文件指纹，再由 Codex 按[原位排版](typesetting.md)编写当前论文的 `layout.py`，将译本输出为 `work/layout.pdf`，并按纵排说明准备 `work/content.json`。以下示例展示生成全部四版所用的命令，单独使用纵向模式时可以跳过原位稿及其校验。

```text
python scripts/run.py inspect source.pdf --json work/blocks.json --render work/pages
python scripts/run.py render work/layout.py
python scripts/run.py verify source.pdf work/layout.pdf --json work/pair.json
python scripts/run.py editions source.pdf --layout work/layout.pdf --layout-audit work/pair.json --content work/content.json --modes original parallel sentence paragraph --output-dir Chinese
```

若已保存默认模式，可省略 `--modes`。也可用 `--bilingual` 筛选，或用 `--add` 临时追加。已经在对话中确认了本次组合时直接传 `--modes`。只生成其中一版时，例如：

```text
python scripts/run.py editions source.pdf --layout work/layout.pdf --modes parallel --paper a4
python scripts/run.py editions source.pdf --content work/content.json --modes sentence
```

原版式会复制已核验的中文 PDF。左右版把同一页两侧拼入新画布。只要求左右时，中间的原位 PDF 放在工作目录。新版原位工具会在译本中记录原件的文件指纹。旧稿或第三方 PDF 若无来源标记，先核对标题、版本、选页、图表位置和内容，再运行 `verify`，不可单凭文件名或页数认定匹配。

只译部分页而保留全篇时，用完整原件。原位稿未译页面保持不变，左右版两侧对应显示原页。纵向记录中以 `original` 块保留每个未译页。若只要指定页的整页对照，先在工作目录按相同页序抽取成对副本，用副本的文件指纹与坐标，避免误用整本报告。连续选页可用 `page_offset` 恢复来源页码。

## 校验与排错

每一版的结果含 `path`、`audit` 和 `status`。退出码 0 表示未发现硬错误，仍需查看 `review` 的警告。1 表示有版本失败，其他合格成品仍可使用。2 表示参数或输入异常，或没有可用选择，此时检查 `reason`。报告中的 `verification` 包含具体问题，纵向报告的 `placements` 可反查源内容和实际排版位置。

用原先的来源文件、内容、字体环境和检查报告复验。指定过 `--audit-dir` 时沿用该参数。无需重新指定版式。

```text
python scripts/run.py editions source.pdf --layout work/layout.pdf --check Chinese/source-zh-parallel.pdf
python scripts/run.py editions source.pdf --content work/content.json --check Chinese/source-zh-sentence.pdf
python scripts/run.py inspect Chinese/source-zh-sentence.pdf --render work/preview --dpi 150 --quiet
```

纵向复验会重放分页。更换字体或修改内容后应重新排版。检查原文到译稿、译稿到成品两个环节，尤其核对跨栏跨页的首尾、算法分支、图内标签、引用和数字。报告只能验证已提供的内容，无法证明没有漏抄或错译。看到链接或注释迁移提示时，在实际 PDF 查看对应位置并告知影响。

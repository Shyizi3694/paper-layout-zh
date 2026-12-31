# 逐句和逐段对照

两版共用一份校对过的双语稿。由 Codex 查原文、划分句段、翻译和复核。读者只需说明阅读需求。把稿件、原页预览和验收记录保存在项目的独立工作目录。

## 准备原文

从[环境与定位](typesetting.md)取得启动器路径 `$run`。以下命令在 Windows PowerShell 使用 `python`，在 macOS 和 Linux 可换成 `python3`。

```sh
python "$run" inspect original.pdf --json source.json --render previews --grid 25 --quiet
```

看整页和分栏，核对标题、作者、正文、跨栏续文、图题和页底脚注。合并跨栏、跨页的同一句和同一自然段。处理连字符时区分排版断词与原词自带的连字符。结合上下文判断 `et al.`、`Fig. 2`、小数、公式和引文附近的句界。扫描件、转曲图和提取顺序异常的页面逐处对照原图。无法确定的内容列为待核实。

## 编排双语稿

把下例保存为工作目录内的 UTF-8 `units.json`，用 `source.json` 的 `source_sha256` 替换示意文字。坐标、内容和页号都要按实际论文修改。建议在工作记录中另记来源版本、范围、术语、校对进度和未决事项。

```json
{
  "version": 1,
  "source_sha256": "复制 source.json 中的完整指纹",
  "page_offset": 0,
  "blocks": [
    {"id":"sec1","type":"heading","level":1,"pages":[1],"en":"1. Results","zh":"1. 结果"},
    {"id":"p1","type":"paragraph","pages":[1,2],"sentences":[
      {"id":"s1","pages":[1],"en":"We report precision.","zh":"我们报告精确率。"},
      {"id":"s2","pages":[1,2],
       "regions":[{"page":1,"rect":[320,695,542,716]},{"page":2,"rect":[53,185,289,204]}],
       "en":"Smith et al. report 92.7% in Fig. 2 [2].",
       "zh":"Smith 等人报告的精确率为 92.7%。结果见图 2 [2]。"}
    ]},
    {"id":"note1","type":"footnote","pages":[1],"en":"1. Test set only.","zh":"1. 仅统计测试集。"},
    {"id":"fig2","type":"figure","pages":[2],"rect":[50,32,546,135],
     "en":"Fig. 2. Precision.","zh":"图 2. 精确率。","notes":"左侧为训练集，右侧为测试集。纵轴为精确率（%）。"},
    {"id":"eq3","type":"formula","pages":[2],"rect":[62,280,543,315],"required_text":["(3)"]},
    {"id":"bib2","type":"reference","pages":[2],"en":"[2] Smith et al. Example study."},
    {"id":"appendix","type":"original","pages":[3]}
  ]
}
```

按最终阅读顺序填写 `blocks`。每个块有唯一的 `id`、`type` 和递增的来源页数组 `pages`。页号从当前输入 PDF 的第 1 页起算。跨页单元列出所涉每页。若先抽取原论文第 4–6 页作为输入，填 `page_offset: 3`，这样输入第 1 页在重排页脚显示为原文第 4 页。默认偏移为 0，仅适用于连续选页。非连续摘录宜保留整篇作为输入，填写实际页号，并加 `--excerpt`。

| 类型 | 内容与核对要点 |
| --- | --- |
| `title`、`heading`、`footnote` | 填 `en` 和 `zh`。论文题名用 `title`。章节用 `heading`，`level` 从 1 起，最多 6 级，逐级深入。分页后生成中文书签。脚注单列，保留标号，与正文中的标记核对。 |
| `byline`、`affiliation` | 作者姓名、邮箱等只需原样保留一次的内容放入 `byline` 的 `en`。机构另用 `affiliation` 提供 `en` 和 `zh`，保留与作者对应的标记。 |
| `paragraph` | 只做逐段时，可直接提供整段 `en` 和 `zh`。逐句时用 `sentences`，其中每项包含一个完整英文句子及全部对应中文。每句可指定 `id`、`pages` 和 `regions`。省略句子 ID 时，程序用段落 ID 加序号生成，页号默认沿用段落。 |
| `figure`、`table`、`algorithm` | 用源区域保留图、表或伪代码一份。作者有题注时，选区排除题注，另填配对的 `en` 和 `zh`。把图例、坐标、表头、表注和自然语言注释填入 `notes` 字符串，可用 `\n` 换行。程序按类型加“图内译文”“表内译文”或“算法注释”，避免重复填写。 |
| `formula` | 选区含独立公式和完整编号，前后说明单列成对。无需重打公式。若有额外解释，`notes` 会标为“公式说明”。 |
| `reference` | 只填原始 `en` 条目，文献区标题另作双语 `heading`。 |
| `original` | 每块仅保留一张未翻译的完整原页，保持它的原始尺寸、方向和页码，一页只保留一次。该页不能再参与重排。 |

同时做两种粒度时优先准备 `sentences`。逐段版按语序合并英文，合并中文后仍要检查代词、指代和衔接。可在段落层再给一份经整段校对的 `zh`，供逐段版使用。若同时提供段落 `en`，它须与句子合并结果一致。保留行内公式、工具名、数值、正负号和引文。沿用原位引擎的 `**加粗**` 和 `x_t` 等简单变量下标规则，复杂数学式优先选原页区域。

## 取图与检查编号

- 与 `inspect` 一致，使用未旋转可见页左上角为原点的 pt 坐标，向右和向下为正。单页可直接填 `rect`。跨页图表用 `regions` 取代 `rect`，按阅读顺序列出多组 `{"page":2,"rect":[50,80,540,290]}`。文字块和句子也可用这些字段记录来源。文字按双语稿排，图表按区域嵌入原 PDF 对象。
- 对能可靠提取的公式编号、图例或数据，可在图表块加 `"required_text":["(3)","92.7%"]`。检查器从成品的图表区域查找这些字符串，忽略空白。转曲、扫描和特殊编码内容仍须放大核对。
- 对话图按人物、分区或步骤标明译文位置。上下两排含义不同时分别说明。复杂图可另加局部选区并明确对应关系。表格核对单位、比较方向、最高值与强调标记。避免整表重录或把说明盖在原图上。
- PDF 裁剪会保留部分不可见的源对象。摘录不能用于脱敏。重排后的链接、批注和表单可能无法迁移，按报告检查并告知读者。

## 生成与回查

```sh
python "$run" editions original.pdf --content units.json --modes sentence paragraph --output-dir Chinese
python "$run" editions original.pdf --content units.json --check Chinese/original-zh-sentence.pdf
python "$run" inspect Chinese/original-zh-paragraph.pdf --render check --dpi 150 --quiet
```

默认处理输入文件的全部页面。只翻译部分页面时，未翻译页用 `original` 保留。明确只交付摘录时加 `--excerpt`。使用命令实际返回的成品路径，重查时保留对应的 `.checks` 报告、原件、稿件及原字体配置。

长边竖放，整组放得下时中英文同页，超长段可按行续页，始终先排完英文。混合纸张按单元起始页取尺寸，切换尺寸时换页。报告 `placements.pages` 按成品页序列出各行的内容编号、原页、类型和位置。校验重新按稿件分页，核对成品的实际可选文字、书签和 144 dpi 渲染图，检查漏排、错序、遮挡和裁切。系统字体变化可能改变行数和页数，跨设备复查应使用同一组字体。

检查通过仍须逐页对照稿件与原文。重点复核跨页续句、段落边界、否定和限定语、图内译文指向、公式上下标、表格数值、引用与字形。程序无法从一份本身配错或未录全的双语稿还原正确语义。

# 从证据到跨文献判断

先按研究问题选取最可比的材料。较早论文界定测量对象，中间研究引入新对照或改进测量，最近研究检验原先不能区分的解释。记录每次变化的收益与新限制。单纯按年份堆叠摘要很难说明方法在何处取得了进展。

## 可选的本地对读记录

没有结构化记录时仍可搜索原文，阅读 Markdown 证据卡并直接讨论。要按年份、版本和样品关系重复核对，在项目 `知识库/evidence/` 下按完整文献 ID 为文件命名，如 `LIT-0123456789abcdef.json`。通过 `review` 返回的 `note_file` 确认具体路径。初次创建时可建立 evidence 目录。

下例是虚构的格式演示，编号、年份、单位及文字均不可作为论文结果使用。把 ID 替换成自己本地的活动记录，并在核实材料后再填写事实。缺失字段可以省略，未核实年份使用 null。

```json
{
  "title": "教学示例 A",
  "year": 2020,
  "version": "期刊正文",
  "study": "示例调查甲",
  "sample_set": "示例样品组一",
  "level": "relevant_pages_checked",
  "analyte": "目标物 X",
  "matrix": "河水",
  "preparation": "过滤后直接分析",
  "detector": "吸收光谱",
  "unit": "µg/L",
  "denominator": "全部样品",
  "facts": [
    {
      "unit": 2,
      "label": "表 1",
      "observation": "表中分别列出基质空白与加标结果。",
      "interpretation": "可核对加标结果是否扣除本底。"
    }
  ],
  "limits": "尚未核对独立采样批次。",
  "hypothesis": "两种前处理引起的差异可能与基质响应有关。",
  "links": [
    {
      "target": "LIT-1111111111111111",
      "type": "same_samples",
      "basis": "教学示例 A 表 1 和 B 表 2 均给出同一组样品编号。"
    }
  ]
}
```

- 顶层 `unit` 是测量单位。`facts[].unit` 是从 1 开始的 PDF 物理页或文本段号。脚本会按来源类型返回具体页码或行号。图号、印刷页、SI 编号记录在 label。
- `level` 取 indexed、abstract_screened、relevant_pages_checked 或 full_text_checked。后两者至少需要一条有定位的原文观察。脚本只核对编号和页段是否有效，无法判定论断真实性或是否读完全文。
- `links[].type` 取 version、cites、same_samples、complement、conflict、method，依次指版本对应、直接引用、共用样品、互补、冲突、方法沿用。basis 应指明两端依据。定位不充分时将关系留作假设。
- DOI、study 或 sample_set 相同会提示潜在重复。跨文献比较先核对同名样品、组织部位、批次和统计分母。生物学样本、平行制备和仪器重复分别计数。

## 检索与比较

```console
python -X utf8 scripts/mentor.py review DOC_ID
python -X utf8 scripts/mentor.py links DOC_ID
python -X utf8 scripts/mentor.py timeline
python -X utf8 scripts/mentor.py timeline 河水
python -X utf8 scripts/mentor.py compare FIRST_ID SECOND_ID
```

compare 接受 2–12 个不同编号。same_label 只表明字段文字相同。different 提示需要先核查定义、换算和可比条件。unknown 表明资料不足。只按填入的年份排序，缺年份的条目放到最后。原件修改后先重新索引，原编号下的判断需逐条核对再迁移。

## 跨文献科学问题

形成一条结构清晰的论证。写出两项有位置的观察，指出共同解释仍遗漏的部分，列出一个替代解释，设计最小区分实验，预先写明哪些结果相互支持、哪些结果会迫使修改假设。记录器材、耗时和信息价值，优先选择能排除一类解释的低成本对照。

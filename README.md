# 环境现场分析科研导师 · env-field-mentor

一个面向环境化学与分析仪器研究者的中文 [Codex Skill](SKILL.md)。把论文中的关键观察定位到原页，比较不同研究的样品与方法，再设计能够区分几种解释的实验。

适用于新污染物分析、样品前处理、便携传感、微流控与 3D 打印装置，也可以用于证据核查、研究选题和论文写作。

**试着提问**

> 使用 $env-field-mentor 对读这两篇水样检测论文。把采样、富集、测量对象和读出方式列在一起，回到原文找出最可能影响两篇检出限可比性的条件。

> 信号增强了，但我还没做质量平衡。请列出目前数据能支持的结论、一个替代解释和最有信息量的对照。

## 先试一遍

在仓库目录使用 Python 3.10 或更高版本运行。演示只在临时目录创建虚构文本，无需联网和第三方依赖。

```console
python -X utf8 scripts/mentor.py demo
```

将看到两份同内容文件对应一份记录，中文关键词命中英文的 portable 与 microfluidic，证据定位到第 3–4 行。输出的阅读层级为 indexed。提取文字后仍需研究者或导师核对原文。

## 安装到 Codex

将仓库直接克隆到个人 skills 目录。已经有同名技能时先保留原目录，检查本机专用配置。不要覆盖同名目录。若自定义过 CODEX_HOME，请使用对应的 skills 目录。

**Windows PowerShell**

```powershell
git clone https://github.com/FJCUnlimited/env-field-mentor.git "$HOME/.codex/skills/env-field-mentor"
Set-Location -LiteralPath "$HOME/.codex/skills/env-field-mentor"
```

**macOS 和 Linux**

```sh
git clone https://github.com/FJCUnlimited/env-field-mentor.git "${CODEX_HOME:-$HOME/.codex}/skills/env-field-mentor"
cd "${CODEX_HOME:-$HOME/.codex}/skills/env-field-mentor"
```

重新启动 Codex 并在新会话中使用 `$env-field-mentor`。仅讨论研究设计或阅读用户提供的文件时，无需建立个人索引。命令行工具提供文献索引和核对信息，科研解释与写作由使用该技能的助手完成。

## 建立自己的资料库

PDF 提取可选装 pypdf。纯文本和 Markdown 的索引与查询只依赖 Python 标准库。已有 PyMuPDF 环境也可以使用。

```console
python -m pip install pypdf
python -X utf8 scripts/mentor.py init
python -X utf8 scripts/mentor.py doctor
```

默认项目在主目录的 `.env-field-mentor` 下。将文献放入项目里的 `参考文献` 文件夹。主文、补充材料和修订版可以分目录存放。

```console
python -X utf8 scripts/mentor.py status
python -X utf8 scripts/mentor.py sync
python -X utf8 scripts/mentor.py search "现场 微流控" --all
python -X utf8 scripts/mentor.py catalog
```

使用 `--home` 管理多个项目。例如 `python -X utf8 scripts/mentor.py --home "../water-project" init`。后续操作沿用同一参数，或设置 `ENV_FIELD_MENTOR_HOME`。已配置的工作区可以通过 `--config` 读取。

### 从一次命中到研究判断

| 任务 | 使用方式 |
|---|---|
| 核验原文 | 用 `page --doc DOC_ID --page 3` 读取 PDF 第三物理页，文本使用 `--segment 2`。详见[文献与证据定位](references/local-library.md)。 |
| 对读与时间线 | `review`、`compare`、`timeline` 和 `links` 读取自己的结构化记录。详见[核查状态与记录格式](references/cross-reading.md)。 |
| 优化实验 | [方法与装置核查](references/field-design.md)涵盖物质路径、回收、空白、制造差异与现场验证。 |
| 解释结果 | [六个研究判断练习](references/comparisons.md)讨论均值、未检出值、混合物、误判与重复证据。 |
| 组织论文 | [写作与课题记录](references/manuscript.md)说明如何把论点对应到图表和限制条件。 |
| 查近期论文 | `watch` 预览公开查询计划。加 `--fetch` 后才向 Europe PMC 和 Crossref 提交检索式。[查看覆盖范围](references/screening.md)。 |

## 资料边界

仓库提供技能指令、通用研究方法、命令行工具和离线测试。请使用自己有权处理的文献。论文全文、付费附件、私人笔记、已有研究档案、机构认证和检索数据库均不随仓库分发。

本地脚本的 `sync` 只更新指定目录中的文献索引。它不会执行 Git 推送。外部文献检索仅发送查询参数。交由在线助手读取时应按所用产品的数据条款和所在机构的保密要求处理材料。

## 更新与验证

在通过 Git 克隆的技能目录中先检查当前分支和本地更改。工作区干净且当前分支是 main 时可按以下方式更新，分支出现分歧时 Git 会停下。

```console
git status --short --branch
git pull --ff-only origin main
python -X utf8 -m unittest discover -s scripts -p "test_*.py"
```

测试在临时目录中运行，不需要真实论文或网络。缺少 pypdf 时会跳过相应的 PDF 集成测试。带有自定义更改的副本建议保存在自己的分支或 Fork，更新时自行检查合并差异。

## 许可与协作

采用 [MIT 许可证](LICENSE)。欢迎在自己的副本上改进，也可以通过 [Issues](https://github.com/FJCUnlimited/env-field-mentor/issues) 反馈问题，或从 Fork 提交 Pull Request。原仓库的修改由维护者决定是否合并。反馈时请使用合成样例，不要附上受限原文、访问凭据或未公开实验数据。

# 文献与证据定位

## 可用路径

单篇问题可以直接阅读用户提供的文件。需要本地检索时，在技能目录运行下列命令。Python 3.10 或更高版本即可处理 UTF-8 的 Markdown 和 TXT，也支持带字节顺序标记的 UTF-16 文本。PDF 可使用 pypdf 或 PyMuPDF。图像、扫描件和图表仍需核对原始版面。

```console
python -X utf8 scripts/mentor.py demo
python -X utf8 scripts/mentor.py init
python -X utf8 scripts/mentor.py doctor
```

新建资料目录默认为用户主目录下的 `.env-field-mentor`。也可以在每条命令中指定同一个 `--home`，或设置环境变量 `ENV_FIELD_MENTOR_HOME`。目录下的 `env-field-mentor.json` 仅配置本机路径。已有项目可直接用 `--config` 指向原配置，其 workspace 相对配置文件解析。已有项目不必重新初始化。

将需要导入的资料放在项目中的 `参考文献`，可按需建立子文件夹区分主文、SI 与修订版本。

```console
python -X utf8 scripts/mentor.py status
python -X utf8 scripts/mentor.py sync
python -X utf8 scripts/mentor.py catalog
python -X utf8 scripts/mentor.py search "微流控 便携" --all
python -X utf8 scripts/mentor.py search "PFAS" --limit 6
```

`sync` 在项目的 `知识库` 内创建索引和可编辑的 `cards`。相同字节的文件共用一个文献 ID，检索结果同时保留来源路径。改名不丢失笔记。内容替换后会产生新的 ID。旧证据卡保留，失效的原文不再出现在活动检索里。

## 阅读与勘误

将下列 DOC_ID 替换为检索返回的完整 LIT 编号。PDF 使用 page，文本使用 segment。

```console
python -X utf8 scripts/mentor.py page --doc DOC_ID --page 3
python -X utf8 scripts/mentor.py page --doc DOC_ID --segment 2
```

- 先看标题、作者、卷期、版本与勘误，再看结果和方法中的证据。支持材料独立标注页码和图号。
- 用缩写、同义词和中英文分批查找。`--all` 要求查询概念在同一页或同一段出现。默认允许匹配部分词，`--no-expand` 可关闭别名扩展。
- `fresh` 只表示文件清单与索引一致。即使结果为真，也要检查 `indexed_extraction_counts`。遇到 error 或 partial_error 先检查原文件和依赖，再运行 sync。修复工具后可用 `sync --force` 重新提取。扫描件无法通过重复提取获得可靠文字。
- `needs_visual_or_ocr` 提示回看页面。优先核验上下标、单位、轴刻度、表格列和图注。没有找到关键词时保留未覆盖的可能。
- 证据卡记录读过的位置、原文观察、分析条件、作者解释、可迁移部分、反例与待核信息。重复同步保留手写内容。结构化对读另见[记录格式](cross-reading.md)。

脚本不上传文献。若交由在线模型分析，传递资料的范围还取决于使用该模型的产品与设置。按科研项目的保密要求选择可以提供的材料。

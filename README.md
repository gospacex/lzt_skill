# rag-cli

命令行封装（CLI wrapper）——用一个 `rag` 命令驱动
[RAG-Anything](https://github.com/HKUDS/RAG-Anything)：解析文档、构建多模态知识图谱、
查询知识图谱。

本仓库只做**薄封装**：所有后端调用都委托给 `raganything`，不修改、不复制其源码。

## 安装

需要 Python ≥ 3.10。

```bash
# 最小安装：只装 CLI 本体（不含后端，`rag info` / `rag parsers list` 等仍可用）
pip install -e .

# 完整安装：CLI + raganything 后端
pip install -e '.[rag]'

# 开发安装：CLI + 后端 + 测试依赖（pytest、pytest-asyncio）
pip install -e '.[dev]'
```

`raganything` 通过可选依赖 `[rag]` 引入（`raganything>=1.4.5,<2`）。未安装后端时，
CLI 会优雅降级：显示类命令（`rag info`、`rag parsers list`、`rag index extensions`、
`rag index status`）照常工作；需要后端的命令会给出清晰的安装提示，而不是抛原始
traceback。

### 可选自动安装（默认关闭，opt-in）

需要后端的命令（`parse` / `index` / `build` / `query`，以及 `index delete`）都支持
`--auto-install` 旗标；`doctor` 支持 `--fix`。**默认关闭**：不加旗标时行为与上述
完全一致——只提醒、不安装，不会触发任何 pip 调用。

仅当显式传入旗标**且** `try_import_raganything()` 判定后端缺失时，才会通过
`subprocess` 执行 `pip install -e ".[rag]"`（继承 stdio 实时回显，超时 300 秒）：

- **安装成功**：重新导入 raganything，继续执行原命令。
- **安装失败**（非零退出码 / 超时 / 找不到 pip）：回退到原有“提醒 + 安装提示”
  行为，以非零码退出，不抛原始 traceback。
- **安全**：仅在显式旗标下执行 pip，绝不隐式安装；pip 目标为本项目自身的 `[rag]`
  extra，可信。`anysearch`（联网搜索技能）不是 pip 包，不在此自动安装范围内。

```bash
rag parse ./report.pdf --auto-install        # 后端缺失时自动安装后继续解析
rag build ./docs --batch --auto-install     # 同上，用于 build
rag query "问题" --auto-install             # 同上，用于 query
rag index delete doc-123 --auto-install    # 同上，用于 index delete
rag doctor --fix                            # 后端缺失时自动安装并重新检查
```

安装提示统一来自 `_deps.INSTALL_HINT`，已包含 `--auto-install` / `doctor --fix`
两种一键修复路径，所有需要后端的命令保持一致。

## 配置

配置优先从环境变量读取，其次从当前目录向上查找 `.env` 文件（无需 python-dotenv，
内置轻量解析）。密钥只通过环境变量 / `.env` 提供，绝不硬编码。

```bash
rag init        # 生成 .env.example 模板与工作目录
cp .env.example .env   # 填入 API key 等
rag config --show      # 查看解析后的配置
rag config --check     # 校验配置，有问题时以非零码退出
```

主要配置项（完整清单见 `.env.example`）：

| 变量 | 说明 | 默认 |
|---|---|---|
| `OPENAI_API_KEY` | OpenAI 兼容 API 密钥 | 必填（调用 LLM 时） |
| `OPENAI_BASE_URL` | API 地址（兼容网关） | 官方端点 |
| `LLM_MODEL` / `EMBEDDING_MODEL` | 模型名 | 见模板 |
| `PARSER` | `mineru` / `docling` / `paddleocr` | `mineru` |
| `PARSE_METHOD` | `auto` / `ocr` / `txt` | `auto` |
| `OUTPUT_DIR` | 解析产物目录 | `./output` |
| `WORKING_DIR` | LightRAG 知识图谱存储目录 | `./rag_storage` |
| `ENABLE_IMAGE_PROCESSING` / `ENABLE_TABLE_PROCESSING` / `ENABLE_EQUATION_PROCESSING` | 多模态处理开关 | `true` |
| `LIGHTRAG_KV_STORAGE` / `LIGHTRAG_VECTOR_STORAGE` / `LIGHTRAG_GRAPH_STORAGE` | LightRAG 后端存储 | 默认 |

### Python 版本与解析器兼容

- **MinerU 3.x**（默认解析器）仅支持 **Python 3.10–3.13**。
- **Python 3.14** 必须改用 **Docling** 解析器：`PARSER=docling` 并 `pip install docling`。
- `rag doctor` 会自动检查这一条，给出 `[WARN]` 与切换建议。

## 命令一览

```
rag parse      <path>                      解析文档为结构化内容块
rag parsers    list | check                查看/检查解析器
rag index      <path>                      解析并入库到知识图谱
rag index      extensions | status | delete 索引动作
rag build      <path>                      解析 + 构建图谱一条龙（分阶段进度）
rag query      <query>                     查询知识图谱（文本/多模态）
rag websearch  search | batch-search | extract | list-domains  联网搜索
rag init | config | info | doctor          初始化/配置/信息/诊断
```

### 1. 解析 `rag parse`

```bash
rag parse ./report.pdf
rag parse ./notes.docx --convert office-pdf        # Office 先转 PDF
rag parse ./notes.md --convert text-pdf             # 文本先转 PDF
rag parse ./scan.pdf --method ocr --lang zh        # OCR 方式、指定语言
rag parse ./doc.pdf --parser docling               # 指定解析器
```

选项：`--method {auto,ocr,txt}`、`--parser {mineru,docling,paddleocr}`、
`--convert {none,office-pdf,text-pdf}`、`--output-dir`、`--lang`、`--auto-install`。

`rag parsers list` 列出三种解析器的能力与注意事项；
`rag parsers check` 检查当前选定解析器是否已安装，未安装时给出安装指引。

### 2. 索引 `rag index`

```bash
rag index ./docs --batch --max-workers 4           # 目录批量入库
rag index ./docs --recursive --incremental         # 递归、增量（跳过未变更文件）
rag index ./report.pdf                             # 单文件入库
rag index --content-list --input-file content_list.json   # 直接插入预解析内容
```

- `--content-list` 的 JSON 必须是**对象列表**，且每个对象含 `type` 字段；
  校验失败会给出定位到具体条目的清晰错误。
- 目录默认走批量处理（`process_documents_batch`），打印汇总；
  单文件走 `process_document_complete`。
- `--working-dir` / `--lightrag-dir` 可指定知识图谱存储目录或直接加载已有的
  LightRAG 实例（对应官方 "加载已有 LightRAG" 用法）。
- `--auto-install`：后端缺失时自动安装（见上文「可选自动安装」），默认关闭。

索引动作：

```bash
rag index extensions              # 支持的文件扩展名列表
rag index status                  # 索引配置与后端状态
rag index delete doc-12345        # 按文档 ID 级联删除
rag index delete ./report.pdf --purge            # 按文件路径删除并清理解析产物
rag index delete doc-12345 --clear-llm-cache     # 同时清理 LLM 缓存
```

删除对应后端 `adelete_by_doc_id` 的级联删除：先删核心图谱/向量/状态，成功后再清理
多模态缓存与（可选的）磁盘解析产物。`doc-` 前缀的 ID 直接使用；文件路径会先解析
再派生文档 ID。

### 3. 构建 `rag build`

`rag build` 把 `rag parse` 与 `rag index` 串成一条流水线：先解析文档为内容块，
再插入知识图谱，分阶段打印进度，适合一次性完成“文档 → 图谱”的构建。

```bash
rag build ./docs --batch --max-workers 4       # 目录批量：解析 + 入库
rag build ./report.pdf                         # 单文件：解析 + 入库
rag build ./docs --recursive --incremental     # 递归、增量
rag build ./report.pdf --dry-run               # 只预览解析结果，不入库
rag build --content-list --input-file content_list.json   # 直接用预解析内容构建
rag build ./docs --keep-parsed                 # 保留解析产物到输出目录
```

- 输出按阶段打印：`[1/2] Parse stage`（文件数、内容块数、各模态统计：
  text/image/table/equation）→ `[2/2] Graph build stage`（插入条目数、doc_id）
  → 总耗时。
- `--dry-run` 只执行解析阶段并打印汇总，**不创建 RAGAnything 实例、不入库**，
  因此无需 API key，可用于构建前预检。
- 默认解析产物写入输出目录下的一次性子目录（`.build-tmp-*`），构建成功后自动
  清理；`--keep-parsed` 或显式 `--output-dir` 时产物保留在指定目录，不删除。
- `--content-list` 复用 `rag index` 的 JSON 校验规则（对象列表、每项含 `type`
  字段），校验失败给出定位到具体条目的错误；配合 `--dry-run` 可只预览不入库。
- 其余选项（`--method`、`--parser`、`--batch`、`--incremental`、`--max-workers`、
  `--recursive`、`--lightrag-dir`、`--show-progress`/`--no-show-progress`、
  `--auto-install`）语义与 `rag parse` / `rag index` 一致。
- 与 `rag parse`、`rag index` 的区别：`parse` 只解析不入库；`index` 以入库为主、
  也支持预解析输入；`build` 是两者的端到端串联，带分阶段进度与 dry-run 预检。

### 4. 查询 `rag query`

```bash
rag query "这份文档讲了什么？"                      # 默认 mix 模式
rag query "对比这些图表" --mode hybrid
rag query "问题" --context                          # 附带多模态引用（multimodal context）
rag query "问题" --stream                          # 流式输出（aquery）
rag query "问题" --multimodal --input-file mm.json # 多模态查询（图片等）
rag query --citations "前文见图 1"                 # 从文本中提取多模态引用
```

查询模式：`local`（本地图谱）、`global`（全局）、`hybrid`（混合）、`naive`（朴素）、
`mix`（默认，综合）、`bypass`（直通 LLM，不检索）。

多模态查询的 `--input-file` JSON 同样是含 `type` 字段的对象列表。`--auto-install`
与其它命令一致：后端缺失时自动安装后继续查询，默认关闭。

### 5. 联网搜索 `rag websearch`

`rag websearch` 通过 [AnySearch](https://github.com/anysearch-ai/anysearch-skill)
技能的 CLI 提供实时联网搜索，本身不含搜索客户端，直接委派给 AnySearch 的
JSON-RPC CLI（复用其 `.env` 加载、API key 管理与错误处理）。不依赖
`raganything` 后端，无需额外安装。

```bash
rag websearch search "最新 AI 新闻" --max-results 5
rag websearch search "AAPL" --domain finance --zone intl   # 垂直域搜索
rag websearch search "量子计算" --freshness week --content-types web,news
rag websearch list-domains --domain finance                  # 查看可用子域
rag websearch extract "https://example.com/page"             # 抓取整页正文
rag websearch batch-search --query AAPL --query GOOG         # 并行批量（2-5 条）
rag websearch batch-search --queries '[{"query":"AAPL"}]'    # 或传 JSON 数组
```

- **命令定位**：按顺序查找 AnySearch CLI——`ANYSEARCH_CLI` 环境变量 →
  `<skill_dir>/runtime.conf` 的 `Command` 行 → `<skill_dir>/scripts/anysearch_cli.py`
  （用当前解释器运行，依赖 `requests`）。找不到时给出清晰的安装/配置提示。
- **技能目录**：默认 `~/.claude/skills/anysearch`，可用 `ANYSEARCH_SKILL_DIR`
  环境变量覆盖。
- **API key**：可选。无 key 时以匿名访问（限速更低）；建议在 `.env` 或环境变量中
  配置 `ANYSEARCH_API_KEY`，或在命令后加 `--api-key <key>`。
- **注意**：查询词、抓取的 URL 与 API key 会发送到 `https://api.anysearch.com`，
  不要用于含敏感信息（密码、个人数据、商业机密）的查询。

### 6. 系统命令

```bash
rag init                     # 生成 .env.example 模板与工作目录（--force 覆盖）
rag config --show            # 显示解析后的配置
rag config --check           # 校验配置，问题输出到 stderr 并以非零码退出
rag info                     # rag-cli / raganything 版本、解析器状态、配置摘要
rag doctor                   # 环境诊断：Python/解析器兼容、后端安装、API key、工作目录
rag doctor --fix             # 后端缺失时自动安装并重新检查（默认关闭，见上文「可选自动安装」）
```

`rag doctor` 检查项：Python 版本与所选解析器的兼容性（MinerU 3.x 仅 3.10–3.13，
Python 3.14 需切换 Docling）、raganything 是否安装及版本、解析器安装状态、
API key 是否设置、工作目录可写性。存在 `[FAIL]` 时以非零码退出。加 `--fix`
时，若 raganything 缺失会先自动安装再重新检查版本。

## 开发

```bash
pip install -e '.[dev]'
pytest
```

测试通过 mock `raganything` 验证命令逻辑（参数传递、校验、错误路径、降级），
不需要真实 API key。

## 设计要点

- 仅使用标准库 `argparse`（无 click/typer），Python ≥ 3.10。
- `client.py` 中 `RAGAnything` 为**懒加载单例**（线程锁保护），按环境构建一次复用。
- 后端未安装时通过 `_deps.require_raganything()` 优雅降级，安装提示清晰。
- 所有错误以人类可读消息输出到 stderr 并以非零码退出，不抛原始 traceback。
- 后端日志（raganything/lightrag 的 INFO）被抑制，CLI 输出干净。

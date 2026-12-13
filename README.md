# 律智通 · 案件知识库 Skill

> **律智通**是一个用于**构建案件知识库**的 Skill。它把多模态案件材料（判决书、
> 卷宗、扫描件、表格、图证等）解析为结构化内容块，构建可检索、可问答的多模态
> 知识图谱，并提供联网搜索补充实时信息。
>
> 底层封装 [RAG-Anything](https://github.com/HKUDS/RAG-Anything)：本 Skill 只做**薄封装**，
> 所有后端调用都委托给 `raganything`，不修改、不复制其源码。命令行本体**零硬运行时
> 依赖**，未安装后端时优雅降级，安装提示清晰、绝不抛裸 traceback。

---

## 目录

- [它解决什么问题](#它解决什么问题)
- [核心特性](#核心特性)
- [架构](#架构)
- [安装](#安装)
- [快速开始（构建一个案件知识库）](#快速开始构建一个案件知识库)
- [配置](#配置)
- [优雅降级与可选自动安装](#优雅降级与可选自动安装)
- [命令参考](#命令参考)
  - [系统命令 `init` / `config` / `info` / `doctor`](#系统命令-init--config--info--doctor)
  - [文档解析 `parse` / `parsers`](#文档解析-parse--parsers)
  - [索引入库 `index`](#索引入库-index)
  - [端到端构建 `build`](#端到端构建-build)
  - [知识图谱查询 `query`](#知识图谱查询-query)
  - [联网搜索 `websearch`](#联网搜索-websearch)
- [支持的案件材料类型](#支持的案件材料类型)
- [解析器对比](#解析器对比)
- [查询模式](#查询模式)
- [错误处理与退出码](#错误处理与退出码)
- [安全须知](#安全须知)
- [开发与测试](#开发与测试)
- [设计要点](#设计要点)

---

## 它解决什么问题

法律案件的知识管理面临三个难题：材料**杂**（判决书、扫描卷宗、表格、图证混在一起）、
信息**散**（关键事实、法条、证据散落在多份文档里）、检索**难**（传统关键词检索抓不到
语义关系与图表/公式内容）。

律智通 Skill 用一个统一的 `rag` 命令把「解析 → 建图 → 问答」串成流水线：

1. **解析**：把多模态案件材料解析为 text / image / table / equation 等内容块。
2. **建图**：把内容块插入多模态知识图谱，保留实体与语义关系。
3. **问答**：用 `local` / `global` / `hybrid` / `mix` 等模式检索图谱作答，支持多模态引用。
4. **补充**：通过 AnySearch 实时联网搜索，补充法规、判例等时效信息。

## 核心特性

- **零硬依赖**：命令行本体不依赖 `raganything`，仅用 Python 标准库 `argparse`。
- **优雅降级**：未安装后端时，显示类命令照常工作；需要后端的命令给出统一、清晰的安装提示。
- **可选自动安装（opt-in，默认关闭）**：显式加 `--auto-install` 或 `rag doctor --fix` 时，
  后端缺失才通过 `pip install -e ".[rag]"` 自动安装，绝不隐式安装。
- **多模态解析**：支持 PDF、图片、Office、文本、音视频等；文本 / 图片 / 表格 / 公式四类
  内容块统计。
- **端到端流水线**：`rag build` 把解析与入库串成一条流水线，带分阶段进度与 `--dry-run` 预检。
- **灵活索引**：单文件 / 目录批量、递归、增量跳过未变更文件、并发 workers、按 doc ID
  级联删除。
- **多模式查询**：`local` / `global` / `hybrid` / `naive` / `mix` / `bypass`，支持流式输出、
  多模态查询、多模态引用提取。
- **联网搜索集成**：通过 AnySearch 技能 CLI 提供实时搜索、批量搜索、整页抓取、垂直域列举，
  不依赖后端、无需额外安装搜索客户端。
- **配置即环境变量**：优先读环境变量，其次向上查找 `.env`，内置轻量解析器，无需
  `python-dotenv`。
- **企业级错误处理**：所有错误以人类可读消息输出到 stderr，非零退出，绝不抛原始 traceback；
  后端日志（raganything / lightrag 的 INFO）被抑制，输出干净。

## 架构

```
┌──────────────────────────────────────────────────────────────┐
│                        rag  (CLI)                             │
│   rag_cli/cli.py  ── argparse 子命令路由（标准库，无 click）    │
└───────────────┬──────────────────────────────────────────────┘
                │
   ┌────────────┼────────────────────────────────────────────┐
   ▼            ▼                              ▼              ▼
 commands/  _install.py                  _deps.py          websearch.py
  系统/解析  opt-in 自动安装              优雅降级层       AnySearch 委派
  索引/构建  (subprocess pip)    (try_import/require)   (subprocess CLI)
   /查询                                              │
   │         client.py ── 懒加载 RAGAnything 单例      │
   │         (线程锁保护，按环境构建一次复用)           │
   └──────────────────────────────────────────────────┘
                │ 委托
                ▼
        raganything (可选后端, [rag] extra)
```

- **`rag_cli/_deps.py`**：优雅降级层。`try_import_raganything()` 在导入失败时返回
  `None`；`require_raganything()` 在缺失时抛出 `RagUnavailable`，携带统一的
  `INSTALL_HINT`（含 `--auto-install` / `doctor --fix` 一键修复路径）。
- **`rag_cli/_install.py`**：可选自动安装。仅在显式旗标下调用
  `pip install -e ".[rag]"`，继承 stdio 实时回显，超时 300 秒，失败时回退到提醒。
- **`rag_cli/client.py`**：`RAGAnything` 懒加载单例工厂、文档解析器工厂、已有 LightRAG
  实例加载，并抑制后端 INFO 日志。
- **`rag_cli/config.py`**：配置加载、`.env` 轻量解析、`RAGAnythingConfig` 构建、配置校验。
- **`rag_cli/commands/*.py`**：每个子命令一组，只做参数解析、校验、编排与人类可读输出。

## 安装

需要 **Python ≥ 3.10**。

```bash
# 最小安装：只装命令行本体（不含后端，`rag info` / `rag parsers list` 等仍可用）
pip install -e .

# 完整安装：命令行 + raganything 后端
pip install -e '.[rag]'

# 开发安装：命令行 + 后端 + 测试依赖（pytest、pytest-asyncio）
pip install -e '.[dev]'
```

`raganything` 通过可选依赖 `[rag]` 引入（`raganything>=1.4.5,<2`）。未安装后端时，
命令行会优雅降级：显示类命令（`rag info`、`rag parsers list`、`rag index extensions`、
`rag index status`）照常工作；需要后端的命令会给出清晰的安装提示，而不是抛原始
traceback。

> 也可不安装本包、直接在源码目录用 `python -m rag_cli.cli` 运行，便于开发调试。

## 快速开始（构建一个案件知识库）

```bash
# 1. 安装（最小或完整）
pip install -e '.[rag]'

# 2. 初始化：生成 .env.example 模板与工作目录
rag init
cp .env.example .env        # 填入 OPENAI_API_KEY 等

# 3. 诊断环境（Python / 解析器 / 后端 / API key / 工作目录）
rag doctor

# 4. 解析并构建案件知识图谱（端到端，一条命令）
rag build ./案件材料 --batch --max-workers 4

# 5. 在知识图谱上做案件问答
rag query "这批材料主要涉及哪些争议焦点？"
rag query "对比证据清单与图表" --mode hybrid --context

# 6. 联网搜索（独立于后端，无需 raganything）
rag websearch search "最新相关司法解释" --max-results 5
```

## 配置

配置优先从环境变量读取，其次从当前目录向上查找 `.env` 文件（内置轻量解析，无需
`python-dotenv`）。**密钥只通过环境变量 / `.env` 提供，绝不硬编码。**

```bash
rag init                     # 生成 .env.example 模板与工作目录
cp .env.example .env         # 填入 API key 等
rag config --show            # 查看解析后的配置
rag config --check           # 校验配置，有问题时以非零码退出
```

主要配置项（完整清单见 `.env.example`）：

| 变量 | 说明 | 默认 |
|---|---|---|
| `OPENAI_API_KEY` | OpenAI 兼容 API 密钥（调用 LLM / embedding 时必填） | 必填 |
| `OPENAI_BASE_URL` | API 地址（兼容网关） | 官方端点 |
| `LLM_MODEL` | 大语言模型名 | `gpt-4o-mini` |
| `EMBEDDING_MODEL` | 向量模型名 | `text-embedding-3-large` |
| `PARSER` | 文档解析器 `mineru` / `docling` / `paddleocr` | `mineru` |
| `PARSE_METHOD` | 解析方式 `auto` / `ocr` / `txt` | `auto` |
| `OUTPUT_DIR` | 解析产物目录 | `./output` |
| `WORKING_DIR` | LightRAG 知识图谱存储目录 | `./rag_storage` |
| `ENABLE_IMAGE_PROCESSING` | 图片多模态处理开关 | `true` |
| `ENABLE_TABLE_PROCESSING` | 表格多模态处理开关 | `true` |
| `ENABLE_EQUATION_PROCESSING` | 公式多模态处理开关 | `true` |
| `RECURSIVE_FOLDER_PROCESSING` | 目录递归处理开关 | `false` |
| `MAX_CONCURRENT_FILES` | 并发处理文件数 | `1` |
| `LIGHTRAG_KV_STORAGE` / `LIGHTRAG_VECTOR_STORAGE` / `LIGHTRAG_GRAPH_STORAGE` | LightRAG 后端存储（可选） | 默认 |

### Python 版本与解析器兼容

- **MinerU 3.x**（默认解析器）仅支持 **Python 3.10–3.13**。
- **Python 3.14** 必须改用 **Docling** 解析器：`PARSER=docling` 并 `pip install docling`。
- `rag doctor` 会自动检查这一条，给出 `[WARN]` 与切换建议。

## 优雅降级与可选自动安装

### 基线：提醒，不安装

未安装 `raganything` 时，需要后端的命令会捕获 `RagUnavailable`，打印统一的
`INSTALL_HINT`（`pip install -e ".[rag]"` 等指引）并以非零码退出，**不抛原始
traceback**。不加任何旗标时，行为始终如此——只提醒、不安装。

### opt-in 自动安装（默认关闭）

需要后端的命令（`parse` / `index` / `build` / `query`，以及 `index delete`）都支持
`--auto-install` 旗标；`doctor` 支持 `--fix`。**默认关闭**：不加旗标时绝不触发任何
pip 调用。

仅当**显式传入旗标**且 `try_import_raganything()` 判定后端缺失时，才会通过
`subprocess` 执行 `pip install -e ".[rag]"`（继承 stdio 实时回显，超时 300 秒）：

- **安装成功**：重新导入 raganything，继续执行原命令。
- **安装失败**（非零退出码 / 超时 / 找不到 pip）：回退到原有“提醒 + 安装提示”
  行为，以非零码退出，不抛原始 traceback。
- **安全**：仅在显式旗标下执行 pip，绝不隐式安装；pip 目标为**本项目自身的 `[rag]`
  extra**，可信。`anysearch`（联网搜索技能）不是 pip 包，不在此自动安装范围内。

```bash
rag parse ./判决书.pdf --auto-install        # 后端缺失时自动安装后继续解析
rag build ./案件材料 --batch --auto-install  # 同上，用于 build
rag query "争议焦点" --auto-install          # 同上，用于 query
rag index delete doc-123 --auto-install     # 同上，用于 index delete
rag doctor --fix                             # 后端缺失时自动安装并重新检查
```

安装提示统一来自 `_deps.INSTALL_HINT`，已包含 `--auto-install` / `doctor --fix`
两种一键修复路径，所有需要后端的命令保持一致。

## 命令参考

```
rag parse      <path>                      解析案件材料为结构化内容块
rag parsers    list | check                查看/检查解析器
rag index      <path>                      解析并入库到知识图谱
rag index      extensions | status | delete 索引动作
rag build      <path>                      解析 + 构建图谱一条龙（分阶段进度）
rag query      <query>                     在知识图谱上问答（文本/多模态）
rag websearch  search | batch-search | extract | list-domains  联网搜索
rag init | config | info | doctor          初始化/配置/信息/诊断
```

---

### 系统命令 `init` / `config` / `info` / `doctor`

环境初始化、配置管理与诊断，均**不依赖后端**，可随时运行。

#### `rag init`

生成 `.env.example` 配置模板，并创建默认工作目录（`WORKING_DIR`，默认 `./rag_storage`）。

```bash
rag init           # 生成 .env.example 与工作目录（已存在则保留）
rag init --force   # 覆盖已存在的 .env.example
```

| 选项 | 说明 |
|---|---|
| `--force` | 覆盖已存在的 `.env.example`（默认保留） |

#### `rag config`

显示解析后的配置或校验配置。

```bash
rag config            # 等价于 --check：校验配置
rag config --show     # 显示解析后的配置
rag config --check    # 校验配置，问题输出到 stderr 并以非零码退出
```

| 选项 | 说明 |
|---|---|
| `--show` | 显示解析后的完整配置 |
| `--check` | 校验配置（`PARSER` / `PARSE_METHOD` 取值、`OPENAI_API_KEY` / `LLM_MODEL` / `EMBEDDING_MODEL` 是否设置），有问题时非零退出 |

#### `rag info`

显示命令行版本、raganything 版本（未安装则标记 `NOT installed`）、各解析器安装
状态与配置摘要。不依赖后端即可运行。

```bash
rag info
```

#### `rag doctor`

运行环境诊断，逐项检查并以 `[OK]` / `[WARN]` / `[FAIL]` 标注：

1. **Python 版本与解析器兼容性**：MinerU 3.x 仅支持 3.10–3.13；Python 3.14 给出切换
   Docling 的建议。
2. **raganything 是否安装**及版本。
3. **解析器是否安装**（`check_parser_installation()`），未安装时给出原因与安装指引。
4. **API key 是否设置**（`OPENAI_API_KEY` / `LIGHTRAG_API_KEY` / `EMBEDDING_BINDING_API_KEY`）。
5. **工作目录是否可写**。

存在 `[FAIL]` 时以非零码退出；`[WARN]` 不阻断。

```bash
rag doctor          # 仅诊断
rag doctor --fix    # 后端缺失时先自动安装，再重新检查版本（默认关闭，见上文「可选自动安装」）
```

| 选项 | 说明 |
|---|---|
| `--fix` | 若 raganything 缺失，通过 `pip install -e ".[rag]"` 自动安装后重新检查（opt-in） |

---

### 文档解析 `parse` / `parsers`

#### `rag parse <path>`

将单个案件材料解析为结构化内容块（text / image / table / equation 等），**只解析、
不入库**。适合在入库前预检解析效果。

```bash
rag parse ./判决书.pdf
rag parse ./笔录.docx --convert office-pdf        # Office 文档先转 PDF
rag parse ./说明.md --convert text-pdf              # 纯文本先转 PDF
rag parse ./扫描卷宗.pdf --method ocr --lang zh    # OCR 方式、指定语言
rag parse ./证据.pdf --parser docling               # 指定解析器
rag parse ./判决书.pdf --output-dir ./parsed       # 指定解析产物目录
```

| 选项 | 说明 |
|---|---|
| `path` | 待解析文档文件路径（必填） |
| `--method {auto,ocr,txt}` | 解析方式，默认 `auto` |
| `--parser {mineru,docling,paddleocr}` | 解析器，默认取配置 `PARSER`（通常 mineru） |
| `--convert {none,office-pdf,text-pdf}` | 解析前先转换：`office-pdf` 仅对 Office 文档（`.doc/.docx/.ppt/.pptx/.xls/.xlsx`）；`text-pdf` 仅对纯文本（`.txt/.md`）；默认 `none` |
| `--output-dir` | 解析产物目录，默认 `OUTPUT_DIR` 或 `./output` |
| `--lang` | OCR 文档语言提示（如 `zh`、`en`） |
| `--auto-install` | 后端缺失时自动安装后继续（默认关闭） |

输出会打印解析出的内容块总数与各类型计数，以及产物目录（`--method txt` 或纯文本
`auto` 时只返回内容、不写产物）。

#### `rag parsers <list|check>`

查看或检查可用解析器，不依赖后端即可运行 `list`。

```bash
rag parsers list     # 三种解析器的能力与注意事项
rag parsers check    # 检查当前选定解析器是否已安装
```

| 动作 | 说明 |
|---|---|
| `list` | 列出 `mineru` / `docling` / `paddleocr` 的类名、支持格式与注意事项 |
| `check` | 检查当前 `PARSER` 是否已安装；未安装时给出原因与安装指引，非零退出 |

---

### 索引入库 `index`

#### `rag index <path>`

解析案件材料并**插入知识图谱**。支持单文件与目录批量、递归、增量、并发、预解析内容直接
插入，以及加载已有 LightRAG 实例。

```bash
rag index ./案件材料 --batch --max-workers 4           # 目录批量入库
rag index ./案件材料 --recursive --incremental         # 递归、增量（跳过未变更文件）
rag index ./判决书.pdf                                 # 单文件入库
rag index --content-list --input-file content_list.json   # 直接插入预解析内容
rag index ./案件材料 --working-dir ./my_storage        # 指定知识图谱存储目录
rag index ./判决书.pdf --lightrag-dir ./existing       # 加载已有 LightRAG 实例
```

| 选项 | 说明 |
|---|---|
| `path` | 文件或目录（省略时使用下方索引动作） |
| `--batch` | 作为单批次处理所有支持文件（目录的默认行为） |
| `--content-list` | 直接插入预解析内容列表，而非现场解析（需配 `--input-file`） |
| `--input-file` | JSON 文件：`--content-list` 的内容列表，或多模态内容 |
| `--incremental` | 跳过自上次成功批次以来未变更的文件 |
| `--max-workers` | 批量处理的并发 worker 数 |
| `--recursive` | 索引目录时递归进入子文件夹 |
| `--method {auto,ocr,txt}` | 解析方式覆盖，默认取配置 |
| `--parser {mineru,docling,paddleocr}` | 解析器覆盖，默认取配置 |
| `--output-dir` | 解析产物目录 |
| `--working-dir` | 知识图谱存储目录 |
| `--lightrag-dir` | 加载已有 LightRAG 存储目录，而非新建（对应官方“加载已有 LightRAG”用法） |
| `--no-progress` | 隐藏批量进度条 |
| `--auto-install` | 后端缺失时自动安装后继续（默认关闭） |

**行为说明：**

- 目录默认走批量处理（`process_documents_batch`），打印汇总；单文件走
  `process_document_complete`。批量存在失败文件时以非零码退出。
- `--content-list` 的 JSON 必须是**对象列表**，且每个对象含 `type` 字段；校验失败
  会给出定位到具体条目的清晰错误。
- 未指定 `--recursive` 时，目录仅处理顶层文件。

#### 索引动作 `rag index extensions | status | delete`

```bash
rag index extensions              # 支持的文件扩展名列表
rag index status                  # 索引配置与后端状态
rag index delete doc-12345        # 按文档 ID 级联删除
rag index delete ./判决书.pdf --purge            # 按文件路径删除并清理解析产物
rag index delete doc-12345 --clear-llm-cache     # 同时清理 LLM 缓存
rag index delete ./判决书.pdf --parser docling --output-dir ./parsed   # 指定解析器与产物目录以派生 doc ID
```

| 动作 | 说明 |
|---|---|
| `extensions` | 列出支持索引的文件扩展名（后端可用时取其清单，否则回退到内置静态列表；不依赖后端） |
| `status` | 打印索引配置与后端安装状态、存储目录是否存在（不依赖后端） |
| `delete <target>` | 从知识图谱中删除文档 |

`delete` 的 `<target>` 可以是：

- **`doc-` 前缀的文档 ID**：直接使用，无需解析。
- **文件路径**：先按所选解析器解析，再派生文档 ID（需后端与 `--parser` / `--output-dir`）。

`delete` 对应后端 `adelete_by_doc_id` 的级联删除：先删核心图谱 / 向量 / 状态，成功
后再清理多模态缓存与（可选的）磁盘解析产物。

| `delete` 选项 | 说明 |
|---|---|
| `target` | 文档 ID（`doc-...`）或源文件路径 |
| `--purge` | 同时删除磁盘上的解析产物 / 媒体文件 |
| `--clear-llm-cache` | 同时清理缓存的 LLM 响应 |
| `--parser {mineru,docling,paddleocr}` | 解析文件路径以派生 doc ID 时使用的解析器 |
| `--output-dir` | 解析产物目录（派生 doc ID 时使用） |
| `--auto-install` | 后端缺失时自动安装后继续（默认关闭） |

> 若安装的 raganything 后端不提供 `adelete_by_doc_id`，`delete` 会给出升级
> raganything 的明确指引。

---

### 端到端构建 `build`

`rag build <path>` 把 `rag parse` 与 `rag index` 串成**一条流水线**：先解析案件材料为
内容块，再插入知识图谱，分阶段打印进度，适合一次性完成“材料 → 图谱”的构建。

```bash
rag build ./案件材料 --batch --max-workers 4       # 目录批量：解析 + 入库
rag build ./判决书.pdf                             # 单文件：解析 + 入库
rag build ./案件材料 --recursive --incremental     # 递归、增量
rag build ./判决书.pdf --dry-run                   # 只预览解析结果，不入库
rag build --content-list --input-file content_list.json   # 直接用预解析内容构建
rag build ./案件材料 --keep-parsed                 # 保留解析产物到输出目录
rag build ./判决书.pdf --parser docling            # 指定解析器
```

| 选项 | 说明 |
|---|---|
| `path` | 文件或目录（必填） |
| `--method {auto,ocr,txt}` | 解析方式，默认 `auto` 或配置 `PARSE_METHOD` |
| `--parser {mineru,docling,paddleocr}` | 解析器，默认配置 `PARSER` |
| `--output-dir` | 解析产物目录，默认 `OUTPUT_DIR` 或 `./output` |
| `--batch` | 目录作为单批次处理（解析 + 入库逐文件） |
| `--incremental` | 跳过自上次成功批次以来未变更的文件 |
| `--max-workers` | 批量处理的并发 worker 数 |
| `--recursive` | 从目录构建时递归进入子文件夹 |
| `--content-list` | 从预解析内容列表构建，而非现场解析 |
| `--input-file` | `--content-list` 对应的 JSON 文件 |
| `--dry-run` | 只解析并打印预览汇总，**不创建 RAGAnything 实例、不入库**，无需 API key |
| `--keep-parsed` | 保留解析产物到磁盘（默认写入一次性子目录，构建成功后清理） |
| `--lightrag-dir` | 加载已有 LightRAG 存储目录，而非新建 |
| `--show-progress` / `--no-show-progress` | 显示 / 隐藏批量进度条（默认显示） |
| `--auto-install` | 后端缺失时自动安装后继续（默认关闭） |

**输出分阶段：**

1. `[1/2] Parse stage`：文件数、内容块总数、各模态统计（text / image / table /
   equation，其余类型按字母序追加）、产物目录。
2. `[2/2] Graph build stage`：插入条目数、`doc_id`、总耗时。

**解析产物管理：** 未指定 `--keep-parsed` 且未显式指定 `--output-dir` 时，产物写入
输出目录下的一次性子目录（`.build-tmp-*`），构建成功后自动清理；显式指定时产物
保留在指定目录，不删除。

**与 `parse` / `index` 的区别：** `parse` 只解析不入库；`index` 以入库为主、也支持
预解析输入；`build` 是两者的端到端串联，带分阶段进度与 `--dry-run` 预检。

---

### 知识图谱查询 `query`

在案件知识图谱上检索并问答，支持文本与多模态查询。

```bash
rag query "这份材料讲了什么？"                      # 默认 mix 模式
rag query "对比这些证据图表" --mode hybrid
rag query "争议焦点" --context                      # 附带多模态引用（multimodal context）
rag query "问题" --stream                          # 流式输出（aquery）
rag query "问题" --multimodal --input-file mm.json # 多模态查询（图证等）
rag query --citations "前文见图 1"                 # 从文本中提取多模态引用
```

| 选项 | 说明 |
|---|---|
| `query` | 查询文本（用 `--citations` 时可省略） |
| `--mode {local,global,hybrid,naive,mix,bypass}` | 查询模式，默认 `mix` |
| `--context` | 同时返回多模态上下文（引用、视觉输入），打印答案后列出引用 |
| `--stream` | 流式输出答案（使用异步查询 API）；后端不支持时回退到普通查询 |
| `--multimodal` | 多模态查询：从 `--input-file` JSON 加载 `multimodal_content` |
| `--input-file` | 多模态查询的 JSON 文件（含 `type` 字段的对象列表） |
| `--citations TEXT` | 从给定答案文本中提取多模态引用（不执行查询） |
| `--lightrag-dir` | 为查询加载已有 LightRAG 存储目录 |
| `--auto-install` | 后端缺失时自动安装后继续（默认关闭） |

**后端能力降级：** 若安装的 raganything 后端不提供 `extract_multimodal_citations`
或 `query(return_multimodal_context=True)`，对应的 `--citations` / `--context` 会给出
升级 raganything（≥ 1.4.5）的明确指引，而非抛 traceback。

---

### 联网搜索 `websearch`

`rag websearch` 通过 [AnySearch](https://github.com/anysearch-ai/anysearch-skill)
技能的 CLI 提供实时联网搜索，本身不含搜索客户端，直接委派给 AnySearch 的 JSON-RPC
CLI（复用其 `.env` 加载、API key 管理与错误处理）。**不依赖 `raganything` 后端，
无需额外安装。**

```bash
rag websearch search "最新 AI 新闻" --max-results 5
rag websearch search "AAPL" --domain finance --zone intl   # 垂直域搜索
rag websearch search "量子计算" --freshness week --content-types web,news
rag websearch list-domains --domain finance                  # 查看可用子域
rag websearch extract "https://example.com/page"             # 抓取整页正文
rag websearch batch-search --query AAPL --query GOOG         # 并行批量（2-5 条）
rag websearch batch-search --queries '[{"query":"AAPL"}]'    # 或传 JSON 数组
```

**命令定位顺序**（找不到时给出清晰的安装 / 配置提示）：

1. `ANYSEARCH_CLI` 环境变量（完整命令，按 shell 规则拆分）。
2. `<skill_dir>/runtime.conf` 的 `Command:` 行（技能自身的平台检测结果）。
3. `<skill_dir>/scripts/anysearch_cli.py`（用当前解释器运行，依赖 `requests`）。

**技能目录**：默认 `~/.claude/skills/anysearch`，可用 `ANYSEARCH_SKILL_DIR`
环境变量覆盖。

**API key**：可选。无 key 时以匿名访问（限速更低）；建议在 `.env` 或环境变量中
配置 `ANYSEARCH_API_KEY`，或在命令后加 `--api-key <key>`。优先级：
`--api-key` CLI 旗标 > `.env` 的 `ANYSEARCH_API_KEY` > 系统环境变量 > 匿名访问。

#### `rag websearch search <query>`

通用或垂直域搜索。

| 选项 | 说明 |
|---|---|
| `query` | 搜索查询串（必填） |
| `--max-results` | 最大结果数（默认 10，上限 100） |
| `--freshness {day,week,month,year}` | 时间过滤 |
| `--content-types` | 内容类型过滤，逗号分隔（`web`、`news`、`code`、`doc` 等） |
| `--domain` | 垂直域（如 `finance`、`academic`） |
| `--sub-domain` | 子域路由键（如 `finance.us_stock`；见 `list-domains`） |
| `--zone {cn,intl}` | 区域：`cn` 或 `intl` |
| `--api-key` | AnySearch API key，覆盖 `.env` 与环境变量 |

#### `rag websearch batch-search`

并行执行 2–5 条搜索查询。

```bash
rag websearch batch-search --query AAPL --query GOOG
rag websearch batch-search '[{"query":"AAPL"},{"query":"GOOG"}]'
rag websearch batch-search --queries '[{"query":"AAPL"}]'
```

| 选项 | 说明 |
|---|---|
| `queries` | 位置参数：查询对象 JSON 数组（如 `'[{"query":"AAPL"}]'`） |
| `--queries` | 查询对象 JSON 数组（位置参数的替代写法） |
| `--query` | 简短写法：可重复的单条查询字符串（最多 5 条） |
| `--api-key` | AnySearch API key |

#### `rag websearch extract <url>`

抓取指定 URL 的整页正文。

```bash
rag websearch extract "https://example.com/page"
rag websearch extract --url "https://example.com/page"
```

| 选项 | 说明 |
|---|---|
| `url` | 目标 URL（位置参数，`http(s)://`） |
| `--url` | 目标 URL（位置参数的替代写法） |
| `--api-key` | AnySearch API key |

#### `rag websearch list-domains`

列举垂直搜索的可用子域。

```bash
rag websearch list-domains --domain finance
rag websearch list-domains --domains finance,academic   # 批量查询最多 5 个域
```

| 选项 | 说明 |
|---|---|
| `--domain` | 查询单个域 |
| `--domains` | 批量查询最多 5 个域，逗号分隔或 JSON 数组 |
| `--api-key` | AnySearch API key |

---

## 支持的案件材料类型

索引与构建支持以下扩展名（`rag index extensions` 可查看实时清单）：

| 类别 | 扩展名 |
|---|---|
| 文档 | `.pdf` `.doc` `.docx` `.ppt` `.pptx` `.xls` `.xlsx` |
| 图片 | `.jpg` `.jpeg` `.png` `.bmp` `.tiff` `.tif` `.gif` `.webp` |
| 文本 | `.txt` `.md` |
| 音频 | `.mp3` `.wav` `.flac` `.m4a` `.ogg` `.wma` `.aac` `.opus` |
| 视频 | `.mp4` `.mov` `.webm` `.avi` `.mkv` `.flv` `.wmv` `.m4v` |

## 解析器对比

| 解析器 | 类 | 支持格式 | 说明 |
|---|---|---|---|
| `mineru` | `MineruParser` | PDF、图片、Office（经 PDF 转换） | 默认解析器。MinerU 3.x **仅支持 Python 3.10–3.13** |
| `docling` | `DoclingParser` | PDF、Office、HTML、图片 | **唯一支持 HTML 的解析器**。Python 3.14 应使用此解析器 |
| `paddleocr` | `PaddleOCRParser` | 图片、扫描版 PDF（OCR） | 最适合扫描件 / OCR 类材料（如扫描卷宗） |

## 查询模式

| 模式 | 说明 |
|---|---|
| `local` | 本地图谱检索 |
| `global` | 全局检索 |
| `hybrid` | 混合检索 |
| `naive` | 朴素检索 |
| `mix` | 综合（默认） |
| `bypass` | 直通 LLM，不检索知识图谱 |

## 错误处理与退出码

- **所有错误以人类可读消息输出到 stderr，并以非零码退出**，绝不向用户抛原始
  traceback。
- 后端未安装时，需要后端的命令打印统一 `INSTALL_HINT` 并退出码 `1`。
- `--auto-install` / `--fix` 安装失败时回退到提醒路径，非零退出。
- `rag config --check`、`rag doctor` 在发现问题时以非零码退出。
- `rag index delete` 在后端不支持删除或删除失败时以非零码退出。
- 命令成功执行返回 `0`。

## 安全须知

- **密钥只通过环境变量 / `.env` 提供，绝不硬编码**于源码。
- 所有用户输入在系统边界校验（JSON 内容列表必须是含 `type` 字段的对象列表、`--convert`
  与文件扩展名匹配等），失败快速给出清晰错误。
- **联网搜索数据外发**：`rag websearch` 的查询词、抓取的 URL 与 API key 会发送到
  `https://api.anysearch.com`。**不要用于含敏感信息（密码、个人数据、商业机密）的
  查询。** 案件材料本身不经过 websearch，仅查询词外发。
- 自动安装仅在显式旗标下触发，且 pip 目标为本项目自身的 `[rag]` extra，可信。

## 开发与测试

```bash
pip install -e '.[dev]'
pytest
```

若当前环境的 `[rag]` extra 不可满足（后端未安装），可用隔离环境跑测试：

```bash
uv run --no-project --with pytest --with pytest-asyncio pytest tests/ -q
```

测试通过 mock `raganything` 验证命令逻辑（参数传递、校验、错误路径、降级、
opt-in 自动安装），**不需要真实 API key**。覆盖：

- 默认关闭保持现状（不加旗标不触发 pip）；
- `--auto-install` 触发 pip 子进程调用（mock）；
- 安装成功路径继续原操作；
- 安装失败路径回退提醒；
- `doctor --fix` 触发安装。

提交遵循 conventional commits，commit message 末尾加：

```
Co-Authored-By: Claude Code <n*****y@anthropic.com>
```

## 设计要点

- **仅使用标准库 `argparse`**（无 click / typer），Python ≥ 3.10。
- `client.py` 中 `RAGAnything` 为**懒加载单例**（线程锁保护），按环境构建一次复用。
- 后端未安装时通过 `_deps.require_raganything()` 优雅降级，安装提示清晰、统一。
- opt-in 自动安装在 `_install.py` 中实现，安全契约明确：仅显式旗标、仅本项目 `[rag]`
  extra、继承 stdio、超时 300s、失败回退提醒。
- 后端日志（raganything / lightrag 的 INFO）被抑制，命令行输出干净；warnings / errors
  仍可达。
- 所有错误在命令行边界被捕获，输出人类可读消息，非零退出。

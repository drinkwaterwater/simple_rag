# AGENTS.md

本项目是一个本地 RAG（检索增强生成）服务，提供**文档索引**与**语义检索**两项能力。检索链路采用父子切块、稠密 + 稀疏混合召回（RRF 融合）、cross-encoder 精排与父块回查，并调用大语言模型生成答案。两条链路均由 LangGraph 状态图编排。

## 目录结构

```
├── base/                # 基础设施：导入即完成配置、日志、Qdrant 客户端初始化
│   ├── config.py        # 读取根目录 config.yaml
│   ├── log.py           # 文件轮转日志
│   ├── database.py      # Qdrant 客户端全局单例 + Database 类（集合读写、混合检索、文档元信息）
│   └── local_model.py   # 本地模型路径解析与魔塔社区下载兜底
├── rag/                 # RAG 核心：导入即完成模型加载与链路依赖注入
│   ├── chunking/        # 文档加载与父子切块（按文件后缀选择切块器，可扩展）
│   ├── embedding.py     # 稠密（SentenceTransformer）+ 稀疏（fastembed BM25）向量
│   ├── reranker.py      # CrossEncoder 精排
│   ├── llm.py           # OpenAI SDK 直连 DashScope 兼容端点
│   ├── index_graph.py   # 索引链路
│   ├── retrieve_graph.py# 检索链路（流式 / 非流式）
│   └── trace.py         # 基于 LangGraph 回调的通用节点观测（节点耗时，写日志）
├── cli.py               # 交互式命令行入口
├── mcp_server.py        # MCP 服务入口
├── config.yaml          # 全局配置
└── docker-compose.yml   # Qdrant 容器
```

## 环境准备

- Python 3.12+，建议使用虚拟环境：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple
```

- 启动 Qdrant（需 Docker）：`docker compose up -d`，服务地址 `http://localhost:26333`
- 设置环境变量 `API_KEY`（DashScope API Key），供 LLM 生成答案使用
- 首次运行会经魔塔社区（ModelScope）下载三个模型（约 2GB）到 `data/models/`，耗时较长

## 常用命令

```powershell
python cli.py                                 # 启动交互式命令行（rag> 提示符）
#   交互命令：/index <文件路径>          索引文档
#             /ask <问题>               检索问答
#             /list                     列举知识库中的文档文件名
#             /delete <文件名>          按文件名删除文档及其全部数据
#             /help  查看帮助    /exit  退出
#   输入 / 后按 Tab 补全命令；/index 补全文件路径；/delete 补全文档名
python mcp_server.py                          # 启动 MCP 服务，端点 http://ip:port/mcp
```

MCP 提供两个工具：`index_doc`（索引）与 `retrieve`（检索并生成答案），均为非流式；两者均需传入 `collection`（集合名前缀）。

## 配置说明

配置集中在根目录 `config.yaml`，相对路径基于项目根目录解析（`base/config.py` 的 `resolve_path`）：

- `base.log`：日志级别、文件路径与轮转参数
- `base.database.qdrant.url`：Qdrant 地址
- `rag.collection_prefix`：默认集合名前缀（CLI 使用），三张集合自动派生为 `{前缀}_chunks`（子块向量）/`{前缀}_parents`（父块全文）/`{前缀}_meta`（文档元信息）；MCP 由调用方逐次传入 `collection` 前缀
- `rag.model_dir`：本地模型根目录
- `rag.embedding` / `rag.reranker`：模型 id（魔塔社区）
- `rag.llm`：问答模型名、端点、API Key 环境变量名
- `rag.chunking`：子块大小与重叠
- `rag.retrieval`：双路召回候选数、精排阈值、top_k
- `mcp`：MCP 服务监听地址与端口

配置项分两类：**必填项**（`base.database.qdrant.url`、`rag.collection_prefix`、`rag.model_dir`、各模型 id、`rag.llm` 三项）无默认值，缺失时在使用处通过 `base/config.py` 的 `require` 报错（KeyError，提示完整配置路径）；其余项（日志、切块与检索参数、MCP 监听）均有默认值，可省略。

## 架构说明

- **base 层**：导入 `base` 包即按 config → log → database 顺序完成全局单例初始化（幂等）。`base/database.py` 集中全部数据层能力：客户端全局唯一（`init_database` / `get_qdrant`），`Database` 类封装集合管理、向量读写、混合检索与文档元信息。
- **rag 层**：导入 `rag` 包即加载全部模型（各模型加载前向 stderr 打印中文进度提示，便于确认正在加载哪个模型）并向两条链路注入依赖（模块级单例 + `set_dependencies`）。对外暴露 `index_doc`、`retrieve`、`list_docs`、`delete_doc`、`list_collections`、`init_storage` 六个函数，其中 `index_doc`/`retrieve`/`list_docs`/`delete_doc` 接受可选的 `collection` 前缀（None 时回退配置默认前缀），`list_docs` 列举已索引文档文件名，`delete_doc` 按文件名删除文档在三张集合中的全部数据，`init_storage()` 供入口启动时连接 Qdrant 并确保默认集合就绪。
- **节点观测**：`rag/trace.py` 的 `NodeTraceHandler`（基于 LangGraph/LangChain 回调）统一采集两条链路各节点耗时，链路结束时由 `report()` 写入日志文件（不在终端显示）；新增观测维度只需实现 `NodeObserver` 协议。
- **索引链路**：`load → dedup → chunk → embed → index`。三张集合表名由集合名前缀派生（`{前缀}_chunks/_parents/_meta`；CLI 取 `rag.collection_prefix`，MCP 由调用方传入）：子块向量写入 chunks 集合，父块文本写入 parents 集合，文档元信息（doc_id、title、source_path、file_name、content_hash、chunk_num、created_at）写入 meta 集合（一文档一点，title 自动取文件名，查重也在该集合进行）。
- **检索链路**：`rewrite → embed → hybrid_search → rerank → backfill → generate`。`retrieve(streaming=True)` 返回事件迭代器（chunk / done / error）；非流式一次性返回结果字典（含 answer）。
- **本地模型加载**：`base/local_model.py` 的 `ensure_model_local` 检查本地目录（以 `config.json` 为存在标志，兼容旧版 `snapshots/master` 结构），缺失时经魔塔社区下载，随后离线加载。

## 代码规范

- 所有函数签名与重要变量必须有严格类型注解；每个函数必须有 docstring（一行摘要 + 必要的 Args/Returns），详见 `.qoder/rules/code-style.md`
- **非必要不注释**：不写装饰性分隔注释和复述代码行为的注释，仅保留解释复杂逻辑原因的必要注释；docstring 不写冗长的设计原理说明
- 新增依赖必须同步到 `requirements.txt`，安装一律使用阿里云镜像 `-i https://mirrors.aliyun.com/pypi/simple`
- 每次功能迭代完成后在 `CHANGELOG.md` 追加一行 `- [yyyy-MM-dd] 简述`
- 面向用户的输出（CLI 提示、错误信息等）一律使用中文

## 注意事项

- CLI 与 MCP 的检索分别为流式、非流式输出
- `import rag` 会加载全部模型，首次运行分钟级；`cli.py` 与 `mcp_server.py` 均在启动时导入 rag、加载资源后立即调用 `rag.init_storage()` 连接 Qdrant 并确保集合就绪，失败则打印中文提示并以退出码 1 退出（不抛原始异常）。MCP 客户端超时建议设置 ≥300 秒
- 查重限定在 `meta` 集合内，按内容哈希或文件名任一命中即判重；查重与写入非原子操作，并发索引同名或同内容文件可能产生重复文档
- Windows 控制台默认 GBK；`base/log.py` 的 `setup_logging` 启动即把 stdout/stderr 重配置为 UTF-8，故 CLI 与 MCP 的中文输出及日志文件均无乱码

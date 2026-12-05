# Changelog

- [2026-12-02] 首次完整提交本地 RAG 服务：项目骨架 + 全部功能与本轮迭代
  - **基础设施（base/）**：`config.yaml` 统一配置，`base/config.py` 提供 `require`/`resolve_path`（相对路径基于项目根目录解析）；`base/log.py` 文件轮转日志并在 `setup_logging` 中把 stdout/stderr 统一重配置为 UTF-8；`base/database.py` 提供 Qdrant 客户端全局单例（`init_database`/`get_qdrant`）与 `Database` 类（集合管理、向量读写、混合检索、文档元信息）；`base/local_model.py` 负责本地模型路径解析与魔塔社区（ModelScope）下载兜底。
  - **RAG 核心（rag/）**：父子切块（Markdown/PDF/Text，按后缀选择，可扩展）、稠密向量（SentenceTransformer）+ 稀疏向量（fastembed BM25）、CrossEncoder 精排、OpenAI SDK 直连 DashScope 兼容端点；索引与检索两条链路均由 LangGraph 状态图编排。
  - **索引链路** `load → dedup → chunk → embed → index`：标题自动取文件名（含扩展名）；去重按内容哈希或文件名任一命中即判重（写入 `meta` 集合并对两字段建 KEYWORD 索引）。
  - **检索链路** `rewrite → embed → hybrid_search → rerank → backfill → generate`：稠密 + 稀疏双路召回经 RRF 融合、cross-encoder 精排、父块回查，支持流式（chunk/done/error 事件）与非流式两种返回。
  - **交互式 CLI（cli.py）**：`/index`、`/ask`、`/help`、`/exit` 命令，支持命令补全与文件路径 Tab 补全（兼容 Windows 反斜杠/正斜杠、大小写不敏感、目录自动追加分隔符）。
  - **MCP 服务（mcp_server.py）**：streamable-http 传输，对外提供 `index_doc` 与 `retrieve` 两个非流式工具。
  - **启动初始化与容错**：CLI 与 MCP 均在启动时加载全部模型并调用 `rag.init_storage()` 连接 Qdrant、确保三张集合就绪；初始化失败时打印中文提示并以退出码 1 干净退出，不再抛原始异常堆栈。
  - **可观测性**：新增 `rag/trace.py` 基于 LangGraph/LangChain 回调的通用节点观测框架（`NodeTraceHandler` + 可插拔 `NodeObserver`，内置 `TimingObserver`），统一采集两条链路各节点耗时，链路结束时由 `report()` 写入日志文件（不在终端显示）；各模型加载前向 stderr 打印中文进度提示，便于确认正在加载哪个模型。
  - **依赖**：`requirements.txt` 与代码对齐（含 prompt_toolkit 命令/路径补全、fastmcp 升级至 3.x 并适配 `FastMCP()` 构造函数不再接受 host/port 的变更，改由 `run(transport="http", host, port)` 传入）。
  - **文档**：`AGENTS.md` 项目说明、`rag_test/questions.md` 测试问题清单及配套样例文档（3 篇 Markdown + 3 篇 PDF）。
- [2026-12-05] 新增文档管理功能：数据层支持列举文档名与按文件名级联删除（chunks/parents/meta 三集合），CLI 增加 `/list`、`/delete` 命令并支持文档名 Tab 补全；修复等待动画因中文字符宽度导致的行尾残影，LLM 配置切换至阿里云 Token Plan 端点。
- [2026-12-05] 文档与体验优化：新增 README（环境要求放开 Qdrant 安装方式、本地模型作用表格、父子切块机制说明），统一部署描述不与特定模型服务商绑定；MCP 启动增加资源加载中文提示。

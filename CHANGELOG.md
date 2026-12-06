# Changelog

- [2026-12-05] 本地 RAG 服务完整功能汇总（涵盖项目自首次提交以来的全部迭代）
  - **项目定位**：本地 RAG（检索增强生成）服务，提供文档索引与语义检索问答两项能力，支持 Markdown / PDF / 纯文本文档，通过交互式 CLI 与 MCP 服务两种方式使用。
  - **基础设施（base/）**：`config.yaml` 集中配置，必填项缺失时报错并提示完整配置路径，其余项均有默认值，相对路径基于项目根目录解析；文件轮转日志，启动时将 stdout/stderr 统一为 UTF-8，Windows 控制台中文输出无乱码；Qdrant 客户端全局单例与 `Database` 类（集合管理、向量读写、混合检索、文档元信息）；本地模型优先离线加载，缺失时自动经魔塔社区（ModelScope）下载。
  - **集合设计**：三张集合由前缀派生为 `{前缀}_chunks`（子块向量）、`{前缀}_parents`（父块全文）、`{前缀}_meta`（文档元信息，一文档一点）；CLI 使用配置的默认前缀，MCP 由调用方逐次传入 `collection` 前缀，支持多知识库隔离。
  - **索引链路** `load → dedup → chunk → embed → index`：按文件后缀选择切块器（可扩展），父子切块保留上下文完整性；标题自动取文件名；查重按内容哈希或文件名任一命中即判重，重复文档跳过。
  - **检索链路** `rewrite → embed → hybrid_search → rerank → backfill → generate`：稠密（SentenceTransformer）+ 稀疏（fastembed BM25）双路召回经 RRF 融合，cross-encoder 精排按阈值过滤，父块回查补全上下文，最终由大语言模型生成答案；支持流式（chunk/done/error 事件）与非流式两种返回。
  - **文档管理**：数据层支持列举已索引文档名与按文件名级联删除三张集合中的全部关联数据。
  - **交互式 CLI（cli.py）**：`/index`、`/ask`、`/list`、`/delete`、`/help`、`/exit` 六个命令；Tab 补全命令、文件路径与文档名（兼容 Windows 反斜杠/正斜杠、大小写不敏感）；长耗时操作显示等待动画，动画清除按终端显示宽度计算，修复中文残影；问答流式输出并显示引用的上下文来源。
  - **MCP 服务（mcp_server.py）**：streamable-http 传输，提供 `index_doc` 与 `retrieve` 两个非流式工具，均需传入集合名前缀。
  - **启动与容错**：两条链路均由 LangGraph 状态图编排；CLI 与 MCP 启动时加载全部模型（加载前打印中文进度提示）并调用 `init_storage()` 确保集合就绪，失败时打印中文提示并以退出码 1 干净退出；LLM 客户端兼容 API Key 未设置场景，问答模型接入阿里云 Token Plan 兼容端点。
  - **可观测性**：`rag/trace.py` 基于 LangGraph/LangChain 回调的通用节点观测框架（`NodeTraceHandler` + 可插拔 `NodeObserver`），统一采集两条链路各节点耗时并写入日志文件。
  - **文档与开源**：README 用户手册（项目介绍、部署方法、使用方式、配置说明）；AGENTS.md 架构与开发说明；MIT 开源许可证；`rag_test/` 提供 3 篇 Markdown + 3 篇 PDF 样例文档及测试问题清单。
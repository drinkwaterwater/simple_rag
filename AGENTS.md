# AGENTS.md

本项目是一个本地 RAG 服务，提供文档索引与语义检索问答两项能力。检索链路采用父子切块、稠密 + 稀疏混合召回、RRF 融合、cross-encoder 精排与父块回查，最终由大语言模型生成答案。索引与检索两条链路均由 LangGraph 状态图编排。

## 目录结构

```
├── base/                # 基础设施：导入即完成配置、日志、Qdrant 客户端初始化
│   ├── config.py        # 读取根目录 config.yaml
│   ├── log.py           # 文件轮转日志
│   ├── database.py      # Qdrant 客户端全局单例 + Database 类（集合读写、混合检索、文档元信息）
│   └── local_model.py   # 本地模型路径解析与魔塔社区下载兜底
├── rag/                 # RAG 核心：导入即完成模型加载与链路依赖注入
│   ├── chunking/        # 文档加载与父子切块，按文件后缀选择切块器，可扩展
│   ├── embedding.py     # 稠密向量 + 稀疏向量
│   ├── reranker.py      # CrossEncoder 精排
│   ├── llm.py           # OpenAI SDK 直连兼容端点
│   ├── index_graph.py   # 索引链路
│   ├── retrieve_graph.py# 检索链路，支持流式与非流式
│   └── trace.py         # 基于 LangGraph 回调的节点耗时观测，写入日志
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

- 启动 Qdrant：`docker compose up -d`，或自行部署并在 `config.yaml` 中修改地址。
- 设置 `rag.llm.api_key_env` 指定的环境变量作为大模型 API Key。
- 首次运行自动从魔塔社区下载本地模型，耗时较长。

## 常用命令

```powershell
python cli.py                                 # 交互式命令行，rag> 提示符
#   /index <文件路径>   索引文档
#   /ask <问题>         检索问答
#   /list               列举文档文件名
#   /delete <文件名>    删除文档及其全部数据
#   /help /exit         帮助 / 退出
python mcp_server.py                          # MCP 服务，端点 http://ip:port/mcp
```

MCP 提供 `index_doc` 与 `retrieve` 两个非流式工具，均需传入 `collection` 集合名前缀。

## 配置说明

配置集中在 `config.yaml`，相对路径基于项目根目录解析。必填项缺失时在使用处报错并提示完整配置路径，其余项均有默认值。

- `base.log`：日志级别、路径与轮转参数
- `base.database.qdrant.url`：Qdrant 地址
- `rag.collection_prefix`：CLI 使用的默认集合名前缀
- `rag.model_dir`：本地模型根目录
- `rag.embedding` / `rag.reranker`：模型 id
- `rag.llm`：问答模型名、端点、API Key 环境变量名
- `rag.chunking`：子块大小与重叠
- `rag.retrieval`：召回候选数、精排阈值、top_k
- `mcp`：服务监听地址与端口

## 架构说明

- **base 层**：导入即按 config、log、database 顺序完成全局单例初始化，幂等。`Database` 类集中全部数据层能力：集合管理、向量读写、混合检索、文档元信息。
- **rag 层**：导入即加载全部模型并向两条链路注入依赖。对外暴露 `index_doc`、`retrieve`、`list_docs`、`delete_doc`、`list_collections`、`init_storage` 六个函数；前四个接受可选的 `collection` 前缀，缺省回退配置默认值。
- **集合派生**：三张集合由前缀派生为 `{前缀}_chunks`、`{前缀}_parents`、`{前缀}_meta`，分别存子块向量、父块全文、文档元信息。查重依据 meta 中的内容哈希或文件名。
- **索引链路**：`load → dedup → chunk → embed → index`，标题自动取文件名，重复文档跳过。
- **检索链路**：`rewrite → embed → hybrid_search → rerank → backfill → generate`，流式返回 chunk / done / error 事件迭代器，非流式一次性返回结果字典。
- **节点观测**：`trace.py` 统一采集两条链路各节点耗时并在链路结束时写入日志，新增观测维度实现 `NodeObserver` 协议即可。
- **模型加载**：`local_model.py` 优先使用本地目录，缺失时经魔塔社区下载后离线加载。

## 代码规范

- 所有函数签名与重要变量必须有严格类型注解，每个函数必须有 docstring，详见 `.qoder/rules/code-style.md`。
- 非必要不注释，仅保留解释复杂逻辑原因的必要注释。
- 新增依赖必须同步到 `requirements.txt`，安装一律使用阿里云镜像。
- 执行 git 提交时在 `CHANGELOG.md` 追加一行 `- [yyyy-MM-dd] 简述`。
- 面向用户的输出一律使用中文。

## 开发注意

- CLI 检索为流式，MCP 为非流式。
- `import rag` 会加载全部模型，首次运行分钟级，两个入口均在启动时调用 `init_storage()` 确保集合就绪，失败则提示并以退出码 1 退出。MCP 客户端超时建议设置 300 秒以上。
- 查重与写入非原子操作，并发索引同名或同内容文件可能产生重复文档。
- 日志与终端输出已在启动时统一为 UTF-8，新增输出无需处理编码。

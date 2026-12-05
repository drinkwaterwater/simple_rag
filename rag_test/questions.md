# RAG 测试问题清单

本文件配合 `rag_test/` 下的六篇技术文档（`md_docs/` 三篇 Markdown + `pdf_docs/` 三篇 PDF），
用于验证 RAG 的索引、混合检索召回与问答生成效果。

集合名由 `config.yaml` 的 `rag.collections` 统一固定（`rag_chunks` / `rag_parents` / `rag_meta`）。

## 一、准备：索引测试文档

启动依赖就绪后，进入交互式 REPL 依次执行 `/index` 命令：

- 启动 Qdrant 容器：`docker compose up -d`（服务地址 `http://localhost:26333`）
- 设置环境变量 `API_KEY`（DashScope 兼容端点，供生成答案使用）
- 启动 REPL：`python cli.py`（启动即加载本地模型并初始化 Qdrant 集合，首次运行会下载模型，耗时较长）

```
/index rag_test/md_docs/docker_networking.md
/index rag_test/md_docs/k8s_scheduling.md
/index rag_test/md_docs/git_rebase_merge.md
/index rag_test/pdf_docs/python_gil.pdf
/index rag_test/pdf_docs/mysql_index.pdf
/index rag_test/pdf_docs/redis_persistence.pdf
```

标题自动取文件名（含扩展名）；每条 `/index` 成功时会打印 `doc_id` 与切块数，据此确认六篇均已入库。

## 二、问答测试

对以下每个问题执行 `/ask <问题>`，核对召回与答案。
每题标注预期命中文档与考察点。

### Python GIL
1. **问题**：为什么 Python 多线程跑 CPU 密集型任务提速不明显？
   - 预期命中：`python_gil.pdf`
   - 考察点：关键词精确匹配（GIL / CPU 密集型）+ 因果解释。
2. **问题**：有什么办法绕开 GIL 让 Python 用上多个核心？
   - 预期命中：`python_gil.pdf`
   - 考察点：语义近似提问（未出现“绕过”原词也能命中多进程/C 扩展方案）。

### Docker 网络
3. **问题**：docker0 默认网桥下的容器为什么不能直接用容器名互相访问？
   - 预期命中：`docker_networking.md`
   - 考察点：事实点召回（默认 bridge 不支持嵌入式 DNS 按名解析）。
4. **问题**：`-p` 端口映射是靠什么机制把宿主机端口转发到容器的？
   - 预期命中：`docker_networking.md`
   - 考察点：关键词（iptables / DNAT / docker-proxy）。

### Kubernetes 调度
5. **问题**：kube-scheduler 的预选和优选分别做什么？
   - 预期命中：`k8s_scheduling.md`
   - 考察点：两阶段流程理解。
6. **问题**：想让某些 Pod 绝不被调度到带专用标签的节点上，该用什么？
   - 预期命中：`k8s_scheduling.md`
   - 考察点：语义转换（场景描述 → Taint/Toleration/podAntiAffinity）。

### MySQL 索引
7. **问题**：什么是回表？怎么通过索引设计避免它？
   - 预期命中：`mysql_index.pdf`
   - 考察点：术语（回表 / 覆盖索引 / Using index）。
8. **问题**：联合索引 (a,b,c) 在 `WHERE b=2 AND c=3` 时能用上吗？为什么？
   - 预期命中：`mysql_index.pdf`
   - 考察点：最左前缀原则推理。

### Redis 持久化
9. **问题**：既想要快速恢复又尽量少丢数据，Redis 该怎么配置持久化？
   - 预期命中：`redis_persistence.pdf`
   - 考察点：语义近似 → 混合持久化（aof-use-rdb-preamble）。
10. **问题**：AOF 的 everysec 刷盘大概会丢多少数据？
    - 预期命中：`redis_persistence.pdf`
    - 考察点：精确事实点（约 1 秒）。

### Git
11. **问题**：已经 push 到公共分支的提交可以 rebase 吗？为什么？
    - 预期命中：`git_rebase_merge.md`
    - 考察点：黄金法则（改写哈希、影响协作者）。

### 跨文档融合
12. **问题**：Docker 和 Kubernetes 分别用什么手段把容器/Pod 放到特定节点或控制网络位置？
    - 预期命中：`docker_networking.md` + `k8s_scheduling.md`
    - 考察点：多文档上下文融合，验证 top_k 能同时召回两篇并综合。

### 负例（知识库中不存在）
13. **问题**：如何用法语做法式洋葱汤？
    - 预期命中：无
    - 考察点：验证 `score_threshold` 过滤——应召回为空或回答"无法从知识库作答"，
      检验系统不产生幻觉。

## 三、可选进阶验证
- **查重**：对同一文件重复执行 `/index`，应返回“重复文档，已存在”，且不新增切块（去重同时校验内容哈希与文件名，任一命中即判重）。
- **流式输出**：`/ask` 答案为逐段流式打印，结束后会在标准错误输出引用上下文的条数与标题。

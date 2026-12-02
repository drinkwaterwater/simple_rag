"""检索链路 — LangGraph 图：rewrite → embed → hybrid_search → rerank → backfill → generate。"""
from __future__ import annotations

import time
from typing import Any, Iterator, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import START, END, StateGraph
from langgraph.graph.state import CompiledStateGraph

from base.database import Collections, Database
from base.log import get_logger
from rag.embedding import Embedding
from rag.llm import LLM
from rag.reranker import Reranker
from rag.trace import NodeTraceHandler

logger = get_logger(__name__)


class RetrieveState(TypedDict, total=False):
    """检索链路的状态定义。"""

    query: str
    collection: Collections
    top_k: int
    streaming: bool

    dense_vector: list[float]
    sparse_vector: dict[str, list]
    candidates: list[dict[str, Any]]
    ranked_candidates: list[dict[str, Any]]

    contexts: list[dict[str, Any]]
    answer: str | None
    status: str
    err_msg: str | None


_embedding: Embedding | None = None
_database: Database | None = None
_reranker: Reranker | None = None
_llm: LLM | None = None

_retrieval_config: dict[str, Any] = {}


def set_dependencies(
    embedding: Embedding,
    database: Database,
    reranker: Reranker,
    llm: LLM,
    retrieval_config: dict[str, Any],
) -> None:
    """注入检索链路所需的模块级单例依赖。

    Args:
        embedding: Embedding 实例。
        database: Database 实例。
        reranker: Reranker 实例。
        llm: LLM 实例。
        retrieval_config: 检索配置字典。
    """
    global _embedding, _database, _reranker, _llm, _retrieval_config
    _embedding = embedding
    _database = database
    _reranker = reranker
    _llm = llm
    _retrieval_config = retrieval_config


def rewrite_node(state: RetrieveState) -> dict[str, Any]:
    """Query 改写节点（当前直接透传）。

    Args:
        state: 当前检索状态。

    Returns:
        状态更新（query 不变）。
    """
    try:
        return {"status": "ok", "err_msg": None}
    except Exception as e:
        return {"status": "error", "err_msg": f"rewrite 失败: {e}"}


def embed_node(state: RetrieveState) -> dict[str, Any]:
    """计算 query 的稠密向量和稀疏向量。

    Args:
        state: 当前检索状态。

    Returns:
        包含 dense_vector、sparse_vector 的状态更新。
    """
    try:
        dense, sparse = _embedding.embed_query(state["query"])
        return {"dense_vector": dense, "sparse_vector": sparse, "status": "ok", "err_msg": None}
    except Exception as e:
        return {"status": "error", "err_msg": f"embed 失败: {e}"}


def hybrid_search_node(state: RetrieveState) -> dict[str, Any]:
    """混合检索：dense + sparse 双路召回，RRF 融合。

    Args:
        state: 当前检索状态。

    Returns:
        包含 candidates 的状态更新。
    """
    try:
        hits: list[dict[str, Any]] = _database.hybrid_search(
            coll=state["collection"],
            dense_vector=state["dense_vector"],
            sparse_vector=state["sparse_vector"],
            dense_limit=_retrieval_config.get("dense_candidate_limit", 20),
            sparse_limit=_retrieval_config.get("sparse_candidate_limit", 20),
            result_limit=_retrieval_config.get("hybrid_candidate_limit", 20),
        )

        candidates: list[dict[str, Any]] = []
        for hit in hits:
            payload: dict[str, Any] = hit.get("payload", {})
            candidates.append({
                "id": hit["id"],
                "score": hit.get("score", 0.0),
                "text": payload.get("child_text", ""),
                "parent_id": payload.get("parent_id", ""),
                "doc_id": payload.get("doc_id", ""),
            })

        return {"candidates": candidates, "status": "ok", "err_msg": None}
    except Exception as e:
        return {"status": "error", "err_msg": f"hybrid_search 失败: {e}"}


def rerank_node(state: RetrieveState) -> dict[str, Any]:
    """cross-encoder 对候选重新打分。

    Args:
        state: 当前检索状态。

    Returns:
        包含 ranked_candidates 的状态更新。
    """
    try:
        candidates: list[dict[str, Any]] = state["candidates"]
        top_k: int = state.get("top_k", 5)

        if not candidates:
            return {"ranked_candidates": [], "status": "ok", "err_msg": None}

        ranked: list[dict[str, Any]] = _reranker.rerank(state["query"], candidates, top_k=top_k * 2)
        return {"ranked_candidates": ranked, "status": "ok", "err_msg": None}
    except Exception as e:
        return {"status": "error", "err_msg": f"rerank 失败: {e}"}


def backfill_node(state: RetrieveState) -> dict[str, Any]:
    """过滤低分与重复父块，回查父块文本和文档标题。

    Args:
        state: 当前检索状态。

    Returns:
        包含 contexts 的状态更新。
    """
    try:
        ranked: list[dict[str, Any]] = state.get("ranked_candidates", [])
        top_k: int = state.get("top_k", 5)
        score_threshold: float = _retrieval_config.get("score_threshold", 0.8)

        filtered: list[dict[str, Any]] = [
            c for c in ranked if c.get("rerank_score", 0) >= score_threshold
        ]

        seen_parents: set[str] = set()
        selected: list[dict[str, Any]] = []
        for item in filtered:
            parent_id: str = item.get("parent_id", "")
            if parent_id and parent_id in seen_parents:
                continue
            seen_parents.add(parent_id)
            selected.append(item)
            if len(selected) >= top_k:
                break

        collection: Collections = state["collection"]
        parents_map: dict[str, dict[str, Any]] = _database.get_parents(
            collection,
            [item["parent_id"] for item in selected if item.get("parent_id")],
        )
        doc_metas: dict[str, dict[str, Any]] = _database.get_doc_metas(
            collection,
            list({item["doc_id"] for item in selected if item.get("doc_id")}),
        )

        contexts: list[dict[str, Any]] = []
        for item in selected:
            parent_id: str = item.get("parent_id", "")
            doc_id: str = item.get("doc_id", "")
            parent: dict[str, Any] = parents_map.get(parent_id, {})
            contexts.append({
                "parent_id": parent_id,
                "text": parent.get("parent_text") or item.get("text", ""),    # 父块回查未命中时退化为子块文本
                "doc_id": doc_id,
                "title": doc_metas.get(doc_id, {}).get("title", ""),
                "score": item.get("rerank_score", 0.0),
                "metadata": parent.get("metadata", {}),
            })

        return {"contexts": contexts, "status": "ok", "err_msg": None}
    except Exception as e:
        return {"status": "error", "err_msg": f"backfill 失败: {e}"}


def generate_node(state: RetrieveState) -> dict[str, Any]:
    """调用 LLM 根据上下文生成答案，streaming 时逐片段推送增量文本。

    Args:
        state: 当前检索状态。

    Returns:
        包含 answer 的状态更新。
    """
    try:
        query: str = state["query"]
        context_texts: list[str] = [c["text"] for c in state.get("contexts", [])]

        if state.get("streaming"):
            writer = get_stream_writer()
            parts: list[str] = []
            for delta in _llm.generate_stream(query, context_texts):
                parts.append(delta)
                writer({"chunk": delta})
            return {"answer": "".join(parts), "status": "ok", "err_msg": None}

        answer: str = _llm.generate(query, context_texts)
        return {"answer": answer, "status": "ok", "err_msg": None}
    except Exception as e:
        return {"status": "error", "err_msg": f"generate 失败: {e}"}


def err_node(state: RetrieveState) -> dict[str, Any]:
    """错误处理节点：记录日志并标记状态为 error。

    Args:
        state: 当前检索状态。

    Returns:
        包含 status=error 的状态更新。
    """
    err_msg: str = state.get("err_msg") or "未知错误"
    logger.error("检索链路出错: %s", err_msg)
    return {"status": "error"}


def route_after_rewrite(state: RetrieveState) -> str:
    """rewrite 后的路由。"""
    return "err" if state.get("status") == "error" else "embed"


def route_after_embed(state: RetrieveState) -> str:
    """embed 后的路由。"""
    return "err" if state.get("status") == "error" else "hybrid_search"


def route_after_hybrid_search(state: RetrieveState) -> str:
    """hybrid_search 后的路由。"""
    return "err" if state.get("status") == "error" else "rerank"


def route_after_rerank(state: RetrieveState) -> str:
    """rerank 后的路由。"""
    return "err" if state.get("status") == "error" else "backfill"


def route_after_backfill(state: RetrieveState) -> str:
    """backfill 后的路由：出错走 err，否则进入生成节点。"""
    return "err" if state.get("status") == "error" else "generate"


def route_after_generate(state: RetrieveState) -> str:
    """generate 后的路由。"""
    return "err" if state.get("status") == "error" else END


def build_retrieve_graph() -> CompiledStateGraph:
    """构建检索链路的 LangGraph 状态图。

    Returns:
        编译后的可执行图。
    """
    graph: StateGraph = StateGraph(RetrieveState)

    graph.add_node("rewrite", rewrite_node)
    graph.add_node("embed", embed_node)
    graph.add_node("hybrid_search", hybrid_search_node)
    graph.add_node("rerank", rerank_node)
    graph.add_node("backfill", backfill_node)
    graph.add_node("generate", generate_node)
    graph.add_node("err", err_node)

    graph.add_edge(START, "rewrite")
    graph.add_conditional_edges("rewrite", route_after_rewrite, {"embed": "embed", "err": "err"})
    graph.add_conditional_edges("embed", route_after_embed, {"hybrid_search": "hybrid_search", "err": "err"})
    graph.add_conditional_edges("hybrid_search", route_after_hybrid_search, {"rerank": "rerank", "err": "err"})
    graph.add_conditional_edges("rerank", route_after_rerank, {"backfill": "backfill", "err": "err"})
    graph.add_conditional_edges("backfill", route_after_backfill, {"generate": "generate", "err": "err"})
    graph.add_conditional_edges("generate", route_after_generate, {END: END, "err": "err"})
    graph.add_edge("err", END)

    return graph.compile()


_compiled_graph: CompiledStateGraph | None = None


def _stream_retrieve(initial_state: RetrieveState) -> Iterator[dict[str, Any]]:
    """以流式模式执行检索链路，逐个产出事件。

    Args:
        initial_state: 已组装的初始状态。

    Yields:
        {event: 'chunk', text} 增量片段 / {event: 'done', contexts, answer} 结束 /
        {event: 'error', err_msg} 出错。
    """
    merged: dict[str, Any] = {}
    handler: NodeTraceHandler = NodeTraceHandler("retrieve")
    start: float = time.perf_counter()
    for mode, payload in _compiled_graph.stream(
        initial_state,
        stream_mode=["custom", "updates"],
        config={"callbacks": [handler]},
    ):
        if mode == "custom":
            yield {"event": "chunk", "text": payload.get("chunk", "")}
        elif isinstance(payload, dict):
            for update in payload.values():
                if isinstance(update, dict):
                    merged.update(update)

    timings: dict[str, Any] = handler.report((time.perf_counter() - start) * 1000.0)
    if merged.get("status") == "error":
        yield {"event": "error", "err_msg": merged.get("err_msg") or "未知错误", "node_timings": timings}
        return
    yield {
        "event": "done",
        "contexts": merged.get("contexts", []),
        "answer": merged.get("answer"),
        "node_timings": timings,
    }


def retrieve(
    query: str,
    collection: Collections,
    top_k: int | None = None,
    streaming: bool = False,
) -> dict[str, Any] | Iterator[dict[str, Any]]:
    """执行检索链路（对外 API）。

    Args:
        query: 查询文本。
        collection: 三张集合表的名称集合。
        top_k: 最大返回上下文数量，None 时取配置 rag.retrieval.top_k。
        streaming: 是否流式生成答案，为 True 时返回事件迭代器。

    Returns:
        streaming=False：{contexts: [...], answer: ...}，
        错误时 {status: 'error', err_msg}；streaming=True：事件迭代器。
    """
    global _compiled_graph
    if _compiled_graph is None:
        _compiled_graph = build_retrieve_graph()

    if top_k is None:
        top_k = int(_retrieval_config.get("top_k", 5))

    initial_state: RetrieveState = {
        "query": query,
        "collection": collection,
        "top_k": top_k,
        "streaming": streaming,
        "status": "",
        "err_msg": None,
        "dense_vector": [],
        "sparse_vector": {},
        "candidates": [],
        "ranked_candidates": [],
        "contexts": [],
        "answer": None,
    }

    if streaming:
        return _stream_retrieve(initial_state)

    handler: NodeTraceHandler = NodeTraceHandler("retrieve")
    start: float = time.perf_counter()
    final_state: dict[str, Any] = _compiled_graph.invoke(
        initial_state, config={"callbacks": [handler]}
    )
    timings: dict[str, Any] = handler.report((time.perf_counter() - start) * 1000.0)

    if final_state.get("status", "error") == "error":
        return {"status": "error", "err_msg": final_state.get("err_msg", "未知错误"), "node_timings": timings}

    return {
        "contexts": final_state.get("contexts", []),
        "answer": final_state.get("answer"),
        "node_timings": timings,
    }

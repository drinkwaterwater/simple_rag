"""索引链路 — LangGraph 图：load → dedup → chunk → embed → index。"""
from __future__ import annotations

import hashlib
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypedDict

from langgraph.graph import START, END, StateGraph
from langgraph.graph.state import CompiledStateGraph

from base.database import Collections, Database
from base.log import get_logger
from rag.chunking import Chunking, resolve_doc_type
from rag.embedding import Embedding
from rag.trace import NodeTraceHandler

logger = get_logger(__name__)


class IndexState(TypedDict, total=False):
    """索引链路的状态定义。"""

    collection: Collections
    source_path: str
    title: str
    file_name: str

    content: str
    doc_type: str
    doc_id: str
    content_hash: str
    is_duplicate: bool
    duplicate_of: str | None
    parents: list[dict[str, Any]]
    children: list[dict[str, Any]]
    chunk_num: int

    status: str
    err_msg: str | None


_chunking: Chunking | None = None
_embedding: Embedding | None = None
_database: Database | None = None


def set_dependencies(
    chunking: Chunking,
    embedding: Embedding,
    database: Database,
) -> None:
    """注入索引链路所需的模块级单例依赖。

    Args:
        chunking: Chunking 实例。
        embedding: Embedding 实例。
        database: Database 实例。
    """
    global _chunking, _embedding, _database
    _chunking = chunking
    _embedding = embedding
    _database = database


def load_node(state: IndexState) -> dict[str, Any]:
    """按文件后缀选择加载器读取文档，生成 doc_id，并以文件名作为标题。

    Args:
        state: 当前索引状态。

    Returns:
        包含 content、doc_type、doc_id、title、file_name 的状态更新。
    """
    try:
        path: Path = Path(state["source_path"])
        if not path.exists():
            return {"status": "error", "err_msg": f"文件不存在: {path}"}
        doc_type: str = resolve_doc_type(state["source_path"])
        content: str = _chunking.load(path)
        if not content.strip():
            return {"status": "error", "err_msg": "文件内容为空"}
        doc_id: str = f"{state['collection'].prefix[:8]}-{uuid.uuid4().hex[:8]}"
        file_name: str = path.name
        return {
            "content": content,
            "doc_type": doc_type,
            "doc_id": doc_id,
            "title": file_name,
            "file_name": file_name,
            "status": "ok",
            "err_msg": None,
        }
    except Exception as e:
        return {"status": "error", "err_msg": f"load 失败: {e}"}


def dedup_node(state: IndexState) -> dict[str, Any]:
    """计算文档内容哈希，并按内容哈希或文件名查重（任一命中即判重）。

    Args:
        state: 当前索引状态。

    Returns:
        包含 content_hash、is_duplicate、duplicate_of 的状态更新。
    """
    try:
        content_hash: str = "sha256:" + hashlib.sha256(
            state["content"].encode("utf-8")
        ).hexdigest()

        existing: str | None = _database.find_duplicate(
            state["collection"], content_hash, state["file_name"]
        )
        if existing:
            return {
                "content_hash": content_hash,
                "is_duplicate": True,
                "duplicate_of": existing,
                "status": "duplicate",
                "err_msg": None,
            }
        return {
            "content_hash": content_hash,
            "is_duplicate": False,
            "duplicate_of": None,
            "status": "ok",
            "err_msg": None,
        }
    except Exception as e:
        return {"status": "error", "err_msg": f"dedup 失败: {e}"}


def chunk_node(state: IndexState) -> dict[str, Any]:
    """对文档内容执行父子切块。

    Args:
        state: 当前索引状态。

    Returns:
        包含 parents、children、chunk_num 的状态更新。
    """
    try:
        result: dict[str, list[dict[str, Any]]] = _chunking.split(state["content"], state["doc_type"])
        parents: list[dict[str, Any]] = result["parents"]
        children: list[dict[str, Any]] = result["children"]
        if not parents or not children:
            return {"status": "error", "err_msg": "切块结果为空"}
        return {
            "parents": parents,
            "children": children,
            "chunk_num": len(children),
            "status": "ok",
            "err_msg": None,
        }
    except Exception as e:
        return {"status": "error", "err_msg": f"chunk 失败: {e}"}


def embed_node(state: IndexState) -> dict[str, Any]:
    """计算所有子块的稠密向量和稀疏向量。

    Args:
        state: 当前索引状态。

    Returns:
        children 列表追加 dense_vector、sparse_vector 字段。
    """
    try:
        children: list[dict[str, Any]] = state["children"]
        texts: list[str] = [c["child_text"] for c in children]

        dense_vectors: list[list[float]] = _embedding.embed_dense(texts)
        sparse_vectors: list[dict[str, list]] = _embedding.embed_sparse(texts)

        for i, chunk in enumerate(children):
            chunk["dense_vector"] = dense_vectors[i]
            chunk["sparse_vector"] = sparse_vectors[i]

        return {"children": children, "status": "ok", "err_msg": None}
    except Exception as e:
        return {"status": "error", "err_msg": f"embed 失败: {e}"}


def index_node(state: IndexState) -> dict[str, Any]:
    """写入子块向量、父块内容和文档元信息。

    Args:
        state: 当前索引状态。

    Returns:
        状态更新（status）。
    """
    try:
        collection: Collections = state["collection"]
        doc_id: str = state["doc_id"]
        parents: list[dict[str, Any]] = state["parents"]
        children: list[dict[str, Any]] = state["children"]

        _database.ensure_collection(collection.chunks)

        _database.upsert_parents(
            collection,
            [{**p, "doc_id": doc_id} for p in parents],
        )

        points: list[dict[str, Any]] = []
        for i, chunk in enumerate(children):
            point_id: str = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{doc_id}-{i:04d}"))
            points.append({
                "id": point_id,
                "dense_vector": chunk["dense_vector"],
                "sparse_vector": chunk["sparse_vector"],
                "payload": {
                    "doc_id": doc_id,
                    "parent_id": chunk["parent_id"],
                    "child_text": chunk["child_text"],
                    "chunk_index": i,
                },
            })
        _database.upsert(collection, points)

        _database.upsert_doc_meta(collection, {
            "doc_id": doc_id,
            "title": state["title"],
            "source_path": state["source_path"],
            "file_name": state["file_name"],
            "content_hash": state["content_hash"],
            "chunk_num": state["chunk_num"],
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })
        return {"status": "ok", "err_msg": None}
    except Exception as e:
        return {"status": "error", "err_msg": f"index 失败: {e}"}


def err_node(state: IndexState) -> dict[str, Any]:
    """错误处理节点：记录日志并标记状态为 error。

    Args:
        state: 当前索引状态。

    Returns:
        包含 status=error 的状态更新。
    """
    err_msg: str = state.get("err_msg") or "未知错误"
    logger.error("索引链路出错: %s", err_msg)
    return {"status": "error"}


def route_after_load(state: IndexState) -> str:
    """load 节点后的路由。"""
    return "err" if state.get("status") == "error" else "dedup"


def route_after_dedup(state: IndexState) -> str:
    """dedup 节点后的路由。"""
    if state.get("status") == "error":
        return "err"
    if state.get("is_duplicate"):
        return END
    return "chunk"


def route_after_chunk(state: IndexState) -> str:
    """chunk 节点后的路由。"""
    return "err" if state.get("status") == "error" else "embed"


def route_after_embed(state: IndexState) -> str:
    """embed 节点后的路由。"""
    return "err" if state.get("status") == "error" else "index"


def route_after_index(state: IndexState) -> str:
    """index 节点后的路由。"""
    return "err" if state.get("status") == "error" else END


def build_index_graph() -> CompiledStateGraph:
    """构建索引链路的 LangGraph 状态图。

    Returns:
        编译后的可执行图。
    """
    graph: StateGraph = StateGraph(IndexState)

    graph.add_node("load", load_node)
    graph.add_node("dedup", dedup_node)
    graph.add_node("chunk", chunk_node)
    graph.add_node("embed", embed_node)
    graph.add_node("index", index_node)
    graph.add_node("err", err_node)

    graph.add_edge(START, "load")
    graph.add_conditional_edges("load", route_after_load, {"dedup": "dedup", "err": "err"})
    graph.add_conditional_edges("dedup", route_after_dedup, {"chunk": "chunk", "err": "err", END: END})
    graph.add_conditional_edges("chunk", route_after_chunk, {"embed": "embed", "err": "err"})
    graph.add_conditional_edges("embed", route_after_embed, {"index": "index", "err": "err"})
    graph.add_conditional_edges("index", route_after_index, {END: END, "err": "err"})
    graph.add_edge("err", END)

    return graph.compile()


_compiled_graph: CompiledStateGraph | None = None


def index_doc(collection: Collections, source_path: str) -> dict[str, Any]:
    """索引文档到向量库（对外 API）。

    Args:
        collection: 三张集合表的名称集合。
        source_path: 待索引文件的路径。

    Returns:
        {status: 'ok', doc_id, chunk_num} / {status: 'duplicate', duplicate_of} /
        {status: 'error', err_msg}。
    """
    global _compiled_graph
    if _compiled_graph is None:
        _compiled_graph = build_index_graph()

    initial_state: IndexState = {
        "collection": collection,
        "source_path": source_path,
        "title": "",
        "file_name": "",
        "status": "",
        "err_msg": None,
        "is_duplicate": False,
        "duplicate_of": None,
        "content": "",
        "doc_type": "",
        "doc_id": "",
        "content_hash": "",
        "parents": [],
        "children": [],
        "chunk_num": 0,
    }

    handler: NodeTraceHandler = NodeTraceHandler("index")
    start: float = time.perf_counter()
    final_state: dict[str, Any] = _compiled_graph.invoke(
        initial_state, config={"callbacks": [handler]}
    )
    timings: dict[str, Any] = handler.report((time.perf_counter() - start) * 1000.0)

    status: str = final_state.get("status", "error")
    if status == "ok":
        return {"status": "ok", "doc_id": final_state["doc_id"], "chunk_num": final_state["chunk_num"], "node_timings": timings}
    if status == "duplicate":
        return {"status": "duplicate", "duplicate_of": final_state.get("duplicate_of", ""), "node_timings": timings}
    return {"status": "error", "err_msg": final_state.get("err_msg", "未知错误"), "node_timings": timings}

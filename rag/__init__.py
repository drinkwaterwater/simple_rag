"""rag — 对外 API：索引、检索。导入本包即完成模型加载与依赖注入。"""
from __future__ import annotations

from typing import Any, Iterator

from base.config import get_section, require
from base.database import Collections, Database
from base.log import get_logger

from rag import index_graph, retrieve_graph
from rag.chunking import Chunking
from rag.embedding import Embedding
from rag.llm import LLM
from rag.reranker import Reranker

logger = get_logger(__name__)

_rag_cfg: dict[str, Any] = get_section("rag")
_PREFIX: str = str(require(_rag_cfg, "collection_prefix", "rag"))
_DEFAULT_COLLECTIONS: Collections = Collections(prefix=_PREFIX)
_model_dir: str = str(require(_rag_cfg, "model_dir", "rag"))

_chunking: Chunking = Chunking(_rag_cfg.get("chunking", {}))
_embedding: Embedding = Embedding({
    **_rag_cfg.get("embedding", {}),
    "model_dir": _model_dir,
})
_database: Database = Database(dense_dim=_embedding.dense_dim)
_reranker: Reranker = Reranker({
    **_rag_cfg.get("reranker", {}),
    "model_dir": _model_dir,
})
_llm: LLM = LLM(_rag_cfg.get("llm", {}))

index_graph.set_dependencies(_chunking, _embedding, _database)
retrieve_graph.set_dependencies(
    _embedding, _database, _reranker, _llm, _rag_cfg.get("retrieval", {})
)

logger.info("RAG 模块初始化完成")


def _resolve_collections(collection: str | None) -> Collections:
    """按集合名前缀解析 Collections，None 时回退到配置的默认前缀。

    Args:
        collection: 集合名前缀，None 时使用 rag.collection_prefix。

    Returns:
        对应的 Collections 实例。
    """
    return Collections(prefix=collection) if collection else _DEFAULT_COLLECTIONS


def init_storage() -> None:
    """校验 Qdrant 连接并确保集合就绪（供入口启动时调用）。

    Raises:
        Exception: Qdrant 连接不可用或集合创建失败时抛出。
    """
    _database.ensure_collections(_DEFAULT_COLLECTIONS)
    logger.info("Qdrant 连接与默认集合初始化完成")


def index_doc(source_path: str, collection: str | None = None) -> dict[str, Any]:
    """索引文档到向量库。

    Args:
        source_path: 待索引文件路径。
        collection: 集合名前缀，None 时取配置的默认前缀 rag.collection_prefix。

    Returns:
        {status: 'ok', doc_id, chunk_num} / {status: 'duplicate', duplicate_of} /
        {status: 'error', err_msg}。
    """
    return index_graph.index_doc(_resolve_collections(collection), source_path)


def retrieve(
    query: str,
    collection: str | None = None,
    top_k: int | None = None,
    streaming: bool = False,
) -> dict[str, Any] | Iterator[dict[str, Any]]:
    """执行语义检索。

    Args:
        query: 查询文本。
        collection: 集合名前缀，None 时取配置的默认前缀 rag.collection_prefix。
        top_k: 最大返回上下文数量，None 时取配置 rag.retrieval.top_k。
        streaming: 是否流式生成答案，为 True 时返回事件迭代器。

    Returns:
        streaming=False：{contexts: [...], answer: ...}，
        错误时 {status: 'error', err_msg}；streaming=True：事件迭代器（chunk/done/error）。
    """
    return retrieve_graph.retrieve(query, _resolve_collections(collection), top_k, streaming)


def list_collections() -> list[str]:
    """列出向量库中所有集合名称。

    Returns:
        集合名称字符串列表。
    """
    return _database.list_collections()


def list_docs(collection: str | None = None) -> list[str]:
    """列出知识库中所有已索引文档的文件名。

    Args:
        collection: 集合名前缀，None 时取配置的默认前缀 rag.collection_prefix。

    Returns:
        按字典序排序的文件名列表。
    """
    return _database.list_doc_names(_resolve_collections(collection))


def delete_doc(file_name: str, collection: str | None = None) -> dict[str, Any]:
    """按文件名删除文档及其在向量库中的全部数据（子块、父块、元信息）。

    Args:
        file_name: 源文件名。
        collection: 集合名前缀，None 时取配置的默认前缀 rag.collection_prefix。

    Returns:
        {status: 'ok', doc_ids} / {status: 'not_found', err_msg} / {status: 'error', err_msg}。
    """
    coll: Collections = _resolve_collections(collection)
    try:
        doc_ids: list[str] = _database.find_doc_ids_by_name(coll, file_name)
        if not doc_ids:
            return {"status": "not_found", "err_msg": f"未找到文档: {file_name}"}
        _database.delete_docs(coll, doc_ids)
        return {"status": "ok", "doc_ids": doc_ids}
    except Exception as e:
        logger.error("删除文档失败 (%s): %s", file_name, e)
        return {"status": "error", "err_msg": str(e)}

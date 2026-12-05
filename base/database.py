"""Qdrant 数据层：客户端全局单例、集合管理、向量读写、混合检索、文档元信息。"""
from __future__ import annotations

from dataclasses import dataclass
import uuid
from typing import Any

from qdrant_client import QdrantClient, models

from base.config import get_section, require
from base.log import get_logger

logger = get_logger(__name__)

_qdrant_instance: QdrantClient | None = None


def init_database() -> None:
    """按配置初始化 Qdrant 客户端单例（幂等）。

    Raises:
        KeyError: 配置缺少 base.database.qdrant.url 时抛出。
    """
    global _qdrant_instance
    if _qdrant_instance is not None:
        return

    db_cfg: dict[str, Any] = get_section("base").get("database", {})
    qdrant_cfg: dict[str, Any] = require(db_cfg, "qdrant", "base.database")
    url: str = require(qdrant_cfg, "url", "base.database.qdrant")
    _qdrant_instance = QdrantClient(url=url, timeout=10, check_compatibility=False)
    logger.info("Qdrant 客户端已连接: %s", url)


def get_qdrant() -> QdrantClient:
    """获取全局 Qdrant 客户端单例。

    Returns:
        已初始化的 QdrantClient 实例。

    Raises:
        RuntimeError: 尚未调用 init_database 时抛出。
    """
    if _qdrant_instance is None:
        raise RuntimeError("Qdrant 客户端未初始化")
    return _qdrant_instance


DENSE_VECTOR: str = "dense"
SPARSE_VECTOR: str = "sparse"


@dataclass(frozen=True)
class Collections:
    """一次索引/检索涉及的三张集合表，由集合名前缀派生为 {prefix}_chunks/_parents/_meta。"""

    prefix: str

    @property
    def chunks(self) -> str:
        """子块向量集合名。"""
        return f"{self.prefix}_chunks"

    @property
    def parents(self) -> str:
        """父块全文集合名。"""
        return f"{self.prefix}_parents"

    @property
    def meta(self) -> str:
        """文档元信息集合名。"""
        return f"{self.prefix}_meta"


def _doc_point_id(doc_id: str) -> str:
    """将 doc_id 映射为确定性的 Qdrant 点 id。"""
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, doc_id))


class Database:
    """Qdrant 向量存储类，基于全局客户端管理 RAG 集合读写。"""

    def __init__(self, dense_dim: int) -> None:
        """初始化 Database。

        Args:
            dense_dim: 稠密向量维度，用于创建集合。
        """
        self._dense_dim: int = dense_dim

    def ensure_collection(self, name: str) -> None:
        """确保集合存在，不存在则按 dense + sparse 双向量配置创建。

        Args:
            name: 集合名称。
        """
        client: QdrantClient = get_qdrant()
        if client.collection_exists(name):
            return

        client.create_collection(
            collection_name=name,
            vectors_config={
                DENSE_VECTOR: models.VectorParams(
                    size=self._dense_dim,
                    distance=models.Distance.COSINE,
                ),
            },
            sparse_vectors_config={
                SPARSE_VECTOR: models.SparseVectorParams(
                    modifier=models.Modifier.IDF,
                ),
            },
        )
        logger.info("集合已创建: %s (dense_dim=%d)", name, self._dense_dim)

    def ensure_collections(self, coll: Collections) -> None:
        """启动时确保 chunks / parents / meta 三张集合就绪（幂等）。

        Args:
            coll: 三张集合表的名称集合。
        """
        self.ensure_collection(coll.chunks)
        self.ensure_collection(coll.parents)
        self._ensure_doc_collection(coll)

    def list_collections(self) -> list[str]:
        """列出 Qdrant 中所有集合名称。

        Returns:
            集合名称字符串列表。
        """
        return [c.name for c in get_qdrant().get_collections().collections]

    def upsert(self, coll: Collections, points: list[dict[str, Any]]) -> None:
        """批量写入子块向量点到 chunks 集合。

        Args:
            coll: 三张集合表的名称集合。
            points: 点列表，每项含 id、dense_vector、sparse_vector、payload。
        """
        qdrant_points: list[models.PointStruct] = [
            models.PointStruct(
                id=pt["id"],
                vector={
                    DENSE_VECTOR: pt["dense_vector"],
                    SPARSE_VECTOR: models.SparseVector(
                        indices=pt["sparse_vector"]["indices"],
                        values=pt["sparse_vector"]["values"],
                    ),
                },
                payload=pt.get("payload", {}),
            )
            for pt in points
        ]
        get_qdrant().upsert(collection_name=coll.chunks, points=qdrant_points)
        logger.info("写入 %d 个向量点到集合 '%s'", len(qdrant_points), coll.chunks)

    def upsert_parents(self, coll: Collections, parents: list[dict[str, Any]]) -> None:
        """批量写入父块到 parents 集合（无向量）。

        Args:
            coll: 三张集合表的名称集合。
            parents: 父块列表，每项含 parent_id、doc_id、parent_text、metadata。
        """
        parent_coll: str = coll.parents
        self.ensure_collection(parent_coll)

        qdrant_points: list[models.PointStruct] = [
            models.PointStruct(
                id=p["parent_id"],
                vector={},
                payload={
                    "parent_id": p["parent_id"],
                    "doc_id": p["doc_id"],
                    "parent_text": p["parent_text"],
                    "metadata": p.get("metadata", {}),
                },
            )
            for p in parents
        ]
        get_qdrant().upsert(collection_name=parent_coll, points=qdrant_points)
        logger.info("写入 %d 个父块到集合 '%s'", len(qdrant_points), parent_coll)

    def get_parents(self, coll: Collections, parent_ids: list[str]) -> dict[str, dict[str, Any]]:
        """按 parent_id 批量回查父块内容。

        Args:
            coll: 三张集合表的名称集合。
            parent_ids: 待查询的父块标识列表。

        Returns:
            字典 parent_id -> payload，未命中的 id 不出现在结果中。
        """
        if not parent_ids:
            return {}
        points = get_qdrant().retrieve(
            collection_name=coll.parents,
            ids=parent_ids,
            with_payload=True,
        )
        result: dict[str, dict[str, Any]] = {}
        for point in points:
            if point is None or point.payload is None:
                continue
            result[str(point.id)] = point.payload
        return result

    def hybrid_search(
        self,
        coll: Collections,
        dense_vector: list[float],
        sparse_vector: dict[str, list],
        dense_limit: int = 20,
        sparse_limit: int = 20,
        result_limit: int = 20,
    ) -> list[dict[str, Any]]:
        """混合检索：dense + sparse 双路召回，RRF 融合排序。

        Args:
            coll: 三张集合表的名称集合。
            dense_vector: 查询的稠密向量。
            sparse_vector: 查询的稀疏向量 {"indices": [...], "values": [...]}。
            dense_limit: 稠密路召回候选数。
            sparse_limit: 稀疏路召回候选数。
            result_limit: 融合后返回的结果数。

        Returns:
            检索结果列表，每项含 id、score、payload。
        """
        results = get_qdrant().query_points(
            collection_name=coll.chunks,
            prefetch=[
                models.Prefetch(
                    query=dense_vector,
                    using=DENSE_VECTOR,
                    limit=dense_limit,
                ),
                models.Prefetch(
                    query=models.SparseVector(
                        indices=sparse_vector["indices"],
                        values=sparse_vector["values"],
                    ),
                    using=SPARSE_VECTOR,
                    limit=sparse_limit,
                ),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            limit=result_limit,
            with_payload=True,
        )
        return [
            {"id": point.id, "score": point.score, "payload": point.payload or {}}
            for point in results.points
        ]

    def _ensure_doc_collection(self, coll: Collections) -> str:
        """确保元信息集合存在并建 content_hash 索引（幂等），返回集合名。"""
        name: str = coll.meta
        client: QdrantClient = get_qdrant()
        if not client.collection_exists(name):
            client.create_collection(collection_name=name, vectors_config={})
            logger.info("元信息集合已创建: %s", name)
        client.create_payload_index(
            collection_name=name,
            field_name="content_hash",
            field_schema=models.PayloadSchemaType.KEYWORD,
        )
        client.create_payload_index(
            collection_name=name,
            field_name="file_name",
            field_schema=models.PayloadSchemaType.KEYWORD,
        )
        return name

    def upsert_doc_meta(self, coll: Collections, meta: dict[str, Any]) -> None:
        """写入文档元信息。

        Args:
            coll: 三张集合表的名称集合。
            meta: 元信息字典，含 doc_id、title、source_path、content_hash、chunk_num、created_at。
        """
        name: str = self._ensure_doc_collection(coll)
        point: models.PointStruct = models.PointStruct(
            id=_doc_point_id(str(meta["doc_id"])),
            vector={},
            payload=meta,
        )
        get_qdrant().upsert(collection_name=name, points=[point])
        logger.info("文档元信息已写入: %s (doc_id=%s)", name, meta["doc_id"])

    def find_duplicate(self, coll: Collections, content_hash: str, file_name: str) -> str | None:
        """按内容哈希或文件名在元信息集合中查重，任一命中即判重。

        Args:
            coll: 三张集合表的名称集合。
            content_hash: 形如 'sha256:<hex>' 的全文哈希。
            file_name: 源文件名（含扩展名）。

        Returns:
            命中时返回已有文档的 doc_id，否则返回 None。
        """
        name: str = coll.meta
        client: QdrantClient = get_qdrant()

        if not client.collection_exists(name):
            return None
        points, _ = client.scroll(
            collection_name=name,
            scroll_filter=models.Filter(
                should=[
                    models.FieldCondition(
                        key="content_hash",
                        match=models.MatchValue(value=content_hash),
                    ),
                    models.FieldCondition(
                        key="file_name",
                        match=models.MatchValue(value=file_name),
                    ),
                ],
            ),
            limit=1,
            with_payload=["doc_id"],
            with_vectors=False,
        )
        if not points or points[0].payload is None:
            return None
        return str(points[0].payload["doc_id"])

    def get_doc_metas(self, coll: Collections, doc_ids: list[str]) -> dict[str, dict[str, Any]]:
        """按 doc_id 批量回查文档元信息。

        Args:
            coll: 三张集合表的名称集合。
            doc_ids: 文档标识列表。

        Returns:
            字典 doc_id -> 元信息 payload，未命中的 id 不出现在结果中。
        """
        if not doc_ids:
            return {}
        name: str = coll.meta
        client: QdrantClient = get_qdrant()
        if not client.collection_exists(name):
            return {}
        points = client.retrieve(
            collection_name=name,
            ids=[_doc_point_id(d) for d in doc_ids],
            with_payload=True,
        )
        result: dict[str, dict[str, Any]] = {}
        for point in points:
            if point is None or point.payload is None:
                continue
            result[str(point.payload["doc_id"])] = point.payload
        return result

    def list_doc_names(self, coll: Collections) -> list[str]:
        """列出知识库中所有已索引文档的文件名。

        Args:
            coll: 三张集合表的名称集合。

        Returns:
            按字典序排序的文件名列表，集合不存在时返回空列表。
        """
        name: str = coll.meta
        client: QdrantClient = get_qdrant()
        if not client.collection_exists(name):
            return []
        names: list[str] = []
        offset: models.PointId | None = None
        while True:
            points, offset = client.scroll(
                collection_name=name,
                limit=256,
                offset=offset,
                with_payload=["file_name"],
                with_vectors=False,
            )
            for point in points:
                if point.payload and point.payload.get("file_name"):
                    names.append(str(point.payload["file_name"]))
            if offset is None:
                break
        return sorted(names)

    def find_doc_ids_by_name(self, coll: Collections, file_name: str) -> list[str]:
        """按文件名在元信息集合中查找文档 doc_id。

        Args:
            coll: 三张集合表的名称集合。
            file_name: 源文件名。

        Returns:
            命中的 doc_id 列表，未命中返回空列表。
        """
        name: str = coll.meta
        client: QdrantClient = get_qdrant()
        if not client.collection_exists(name):
            return []
        doc_ids: list[str] = []
        offset: models.PointId | None = None
        while True:
            points, offset = client.scroll(
                collection_name=name,
                scroll_filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="file_name",
                            match=models.MatchValue(value=file_name),
                        ),
                    ],
                ),
                limit=256,
                offset=offset,
                with_payload=["doc_id"],
                with_vectors=False,
            )
            for point in points:
                if point.payload and point.payload.get("doc_id"):
                    doc_ids.append(str(point.payload["doc_id"]))
            if offset is None:
                break
        return doc_ids

    def delete_docs(self, coll: Collections, doc_ids: list[str]) -> None:
        """按 doc_id 删除文档在 chunks / parents / meta 三张集合中的全部数据。

        Args:
            coll: 三张集合表的名称集合。
            doc_ids: 待删除的文档标识列表，空列表时不做任何操作。
        """
        if not doc_ids:
            return
        client: QdrantClient = get_qdrant()
        chunk_filter: models.Filter = models.Filter(
            must=[
                models.FieldCondition(
                    key="doc_id",
                    match=models.MatchAny(any=doc_ids),
                ),
            ],
        )
        for name in (coll.chunks, coll.parents):
            if client.collection_exists(name):
                client.delete(
                    collection_name=name,
                    points_selector=models.FilterSelector(filter=chunk_filter),
                )
        if client.collection_exists(coll.meta):
            client.delete(
                collection_name=coll.meta,
                points_selector=models.PointIdsList(
                    points=[_doc_point_id(d) for d in doc_ids],
                ),
            )
        logger.info("已删除 %d 个文档的全部数据: %s", len(doc_ids), ", ".join(doc_ids))

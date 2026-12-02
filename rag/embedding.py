"""Embedding — 词嵌入：稠密向量 + 稀疏向量。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastembed import SparseTextEmbedding
from sentence_transformers import SentenceTransformer

from base.config import require, resolve_path
from base.local_model import ensure_model_local
from base.log import console, get_logger

logger = get_logger(__name__)


class Embedding:
    """词嵌入类，构造时完成 dense/sparse 模型的本地加载。"""

    def __init__(self, config: dict[str, Any]) -> None:
        """初始化 Embedding，加载 dense/sparse 模型（缺失时自动下载）。

        Args:
            config: embedding 配置字典，dense_model、sparse_model、model_dir 均必填。
        """
        self._dense_model_name: str = require(config, "dense_model", "rag.embedding")
        self._sparse_model_name: str = require(config, "sparse_model", "rag.embedding")
        model_dir: Path = resolve_path(str(require(config, "model_dir", "rag")))

        logger.info("加载 dense 模型: %s", self._dense_model_name)
        console(f"正在加载稠密向量模型：{self._dense_model_name}")
        dense_path: Path = ensure_model_local(model_dir, self._dense_model_name)
        self._dense_model: SentenceTransformer = SentenceTransformer(
            str(dense_path), local_files_only=True
        )

        logger.info("加载 sparse 模型: %s", self._sparse_model_name)
        console(f"正在加载稀疏向量模型：{self._sparse_model_name}")
        sparse_path: Path = ensure_model_local(model_dir, self._sparse_model_name)
        self._sparse_model: SparseTextEmbedding = SparseTextEmbedding(
            self._sparse_model_name, specific_model_path=str(sparse_path)
        )

        self._dense_dim: int = self._resolve_dense_dim()
        logger.info("Embedding 模型加载完成 (dense_dim=%d)", self._dense_dim)

    def _resolve_dense_dim(self) -> int:
        """从模型读取向量维度，兼容 sentence-transformers 新旧方法名。"""
        if hasattr(self._dense_model, "get_embedding_dimension"):
            return int(self._dense_model.get_embedding_dimension())
        return int(self._dense_model.get_sentence_embedding_dimension())

    @property
    def dense_dim(self) -> int:
        """稠密向量维度。"""
        return self._dense_dim

    def embed_dense(self, texts: list[str]) -> list[list[float]]:
        """计算文本列表的稠密向量。

        Args:
            texts: 待嵌入的文本列表。

        Returns:
            归一化的稠密向量列表。
        """
        embeddings = self._dense_model.encode(
            texts, normalize_embeddings=True, show_progress_bar=False
        )
        return embeddings.tolist()

    def embed_sparse(self, texts: list[str]) -> list[dict[str, list]]:
        """计算文本列表的稀疏向量。

        Args:
            texts: 待嵌入的文本列表。

        Returns:
            稀疏向量列表，每项为 {"indices": [...], "values": [...]}。
        """
        results: list[dict[str, list]] = []
        for embedding in self._sparse_model.embed(texts):
            results.append({
                "indices": embedding.indices.tolist(),
                "values": embedding.values.tolist(),
            })
        return results

    def embed_query(self, query: str) -> tuple[list[float], dict[str, list]]:
        """计算单条 query 的稠密向量和稀疏向量。

        Args:
            query: 查询文本。

        Returns:
            元组 (dense_vector, sparse_vector)。
        """
        dense: list[float] = self.embed_dense([query])[0]
        sparse: dict[str, list] = self.embed_sparse([query])[0]
        return dense, sparse

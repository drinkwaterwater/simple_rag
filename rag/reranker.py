"""Reranker — Cross-encoder 精排：对粗排候选重新打分排序。"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from sentence_transformers import CrossEncoder

from base.config import require, resolve_path
from base.local_model import ensure_model_local
from base.log import console, get_logger

logger = get_logger(__name__)


class Reranker:
    """Cross-encoder 精排类，对检索粗排结果进行语义重排序。"""

    def __init__(self, config: dict[str, Any]) -> None:
        """初始化 Reranker，加载 cross-encoder 模型（缺失时自动下载）。

        Args:
            config: reranker 配置字典，rerank_model、model_dir 均必填。
        """
        self._model_name: str = require(config, "rerank_model", "rag.reranker")
        model_dir: Path = resolve_path(str(require(config, "model_dir", "rag")))

        logger.info("加载 reranker 模型: %s", self._model_name)
        console(f"正在加载精排模型：{self._model_name}")
        local_path: Path = ensure_model_local(model_dir, self._model_name)
        self._model: CrossEncoder = CrossEncoder(str(local_path))

    def rerank(self, query: str, candidates: list[dict[str, Any]], top_k: int = 5) -> list[dict[str, Any]]:
        """对候选结果执行精排，打分经 sigmoid 归一化到 [0, 1]。

        Args:
            query: 用户查询文本。
            candidates: 粗排候选列表，每项需含 'text' 字段。
            top_k: 返回排名前 K 个结果。

        Returns:
            精排后的候选列表，每项追加 'rerank_score' 字段。
        """
        if not candidates:
            return []

        pairs: list[list[str]] = [[query, c.get("text", "")] for c in candidates]
        raw_scores: list[float] = self._model.predict(
            pairs, show_progress_bar=False
        ).tolist()

        scored: list[dict[str, Any]] = []
        for candidate, raw in zip(candidates, raw_scores):
            item: dict[str, Any] = dict(candidate)
            item["rerank_score"] = self._sigmoid(raw)
            scored.append(item)

        scored.sort(key=lambda x: x["rerank_score"], reverse=True)
        return scored[:top_k]

    @staticmethod
    def _sigmoid(x: float) -> float:
        """将原始 logit 映射到 (0, 1)，分支写法避免 exp 溢出。"""
        if x >= 0:
            return 1.0 / (1.0 + math.exp(-x))
        e: float = math.exp(x)
        return e / (1.0 + e)

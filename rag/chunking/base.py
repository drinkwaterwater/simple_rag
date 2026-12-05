"""切块器基类：共享子块切分器与父子结构组装。"""
from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from langchain_text_splitters import RecursiveCharacterTextSplitter


class BaseChunker(ABC):
    """切块器基类，子类实现各自的父块划分策略。"""

    def __init__(self, config: dict[str, Any]) -> None:
        """初始化切块器。

        Args:
            config: chunking 配置字典，含 chunk_size、chunk_overlap。
        """
        self._chunk_size: int = config.get("chunk_size", 256)
        self._chunk_overlap: int = config.get("chunk_overlap", 32)
        self._child_splitter: RecursiveCharacterTextSplitter = RecursiveCharacterTextSplitter(
            chunk_size=self._chunk_size,
            chunk_overlap=self._chunk_overlap,
            length_function=len,
            separators=["\n\n", "\n", "。", "；", " ", ""],
        )

    def load(self, path: Path) -> str:
        """读取文件文本内容，默认按 UTF-8 文本读取。

        Args:
            path: 文件路径。

        Returns:
            文档文本内容。
        """
        return path.read_text(encoding="utf-8")

    @abstractmethod
    def split(self, text: str) -> dict[str, list[dict[str, Any]]]:
        """对文档文本执行父子切块。

        Args:
            text: 文档文本内容。

        Returns:
            {parents: [{parent_id, parent_text, metadata}], children: [{parent_id, child_text}]}。
        """

    def _assemble(
        self,
        parent_parts: list[tuple[str, dict[str, Any]]],
        *,
        split_children: bool = True,
    ) -> dict[str, list[dict[str, Any]]]:
        """将父块列表组装为父子结构。

        Args:
            parent_parts: (父块文本, 元信息) 列表。
            split_children: True 时父块内递归切子块，False 时子块即父块。

        Returns:
            {parents, children} 结构。
        """
        parents: list[dict[str, Any]] = []
        children: list[dict[str, Any]] = []
        for parent_text, metadata in parent_parts:
            parent_id: str = str(uuid.uuid4())
            parents.append({
                "parent_id": parent_id,
                "parent_text": parent_text,
                "metadata": metadata,
            })
            child_texts: list[str] = (
                self._child_splitter.split_text(parent_text) if split_children else [parent_text]
            )
            for child_text in child_texts:
                children.append({
                    "parent_id": parent_id,
                    "child_text": child_text,
                })
        return {"parents": parents, "children": children}

"""纯文本切块器：按子块大小切分，子块即父块。"""
from __future__ import annotations

from typing import Any

from rag.chunking.base import BaseChunker


class TextChunker(BaseChunker):
    """纯文本切块器，切分结果同时作为父块与子块。"""

    def split(self, text: str) -> dict[str, list[dict[str, Any]]]:
        """按子块大小切分，每个子块即一个父块。

        Args:
            text: 纯文本内容。

        Returns:
            {parents, children} 结构，父块与子块文本一一对应。
        """
        parts: list[tuple[str, dict[str, Any]]] = [
            (chunk_text, {}) for chunk_text in self._child_splitter.split_text(text)
        ]
        return self._assemble(parts, split_children=False)

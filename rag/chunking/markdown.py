"""Markdown 切块器：标题拆父块，父块内递归拆子块。"""
from __future__ import annotations

from typing import Any

from langchain_text_splitters import MarkdownHeaderTextSplitter

from rag.chunking.base import BaseChunker

_HEADERS_TO_SPLIT_ON: list[tuple[str, str]] = [
    ("#", "h1"),
    ("##", "h2"),
    ("###", "h3"),
    ("####", "h4"),
]


class MarkdownChunker(BaseChunker):
    """按 Markdown 标题划分父块的切块器。"""

    def __init__(self, config: dict[str, Any]) -> None:
        """初始化 Markdown 切块器。

        Args:
            config: chunking 配置字典。
        """
        super().__init__(config)
        self._header_splitter: MarkdownHeaderTextSplitter = MarkdownHeaderTextSplitter(
            headers_to_split_on=_HEADERS_TO_SPLIT_ON,
            strip_headers=False,
        )

    def split(self, text: str) -> dict[str, list[dict[str, Any]]]:
        """按标题切父块，无标题时退化为按子块大小切分。

        Args:
            text: Markdown 文本内容。

        Returns:
            {parents, children} 结构，父块元信息含标题层级。
        """
        parent_docs = self._header_splitter.split_text(text)
        if not parent_docs:
            parent_docs = self._child_splitter.create_documents([text])
        parts: list[tuple[str, dict[str, Any]]] = [
            (d.page_content, dict(d.metadata) if d.metadata else {})
            for d in parent_docs
        ]
        return self._assemble(parts)

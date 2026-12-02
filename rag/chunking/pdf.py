"""PDF 切块器：pymupdf4llm 转 Markdown，复用标题切块。"""
from __future__ import annotations

from pathlib import Path

import pymupdf4llm

from rag.chunking.markdown import MarkdownChunker


class PdfChunker(MarkdownChunker):
    """转 Markdown 后按标题划分父块的 PDF 切块器。"""

    def load(self, path: Path) -> str:
        """将 PDF 转换为带标题层级的 Markdown 文本。

        Args:
            path: PDF 文件路径。

        Returns:
            Markdown 文本。
        """
        return pymupdf4llm.to_markdown(str(path))

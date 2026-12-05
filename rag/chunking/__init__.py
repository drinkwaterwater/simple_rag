"""chunking — 按文件后缀选择切块器，统一加载与父子切块接口。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from base.log import get_logger

from rag.chunking.base import BaseChunker
from rag.chunking.markdown import MarkdownChunker
from rag.chunking.pdf import PdfChunker
from rag.chunking.text import TextChunker

logger = get_logger(__name__)

_SUFFIX_DOC_TYPES: dict[str, str] = {
    ".md": "markdown",
    ".markdown": "markdown",
    ".pdf": "pdf",
}


def resolve_doc_type(source_path: str) -> str:
    """按文件后缀解析文档类型，未识别后缀归为纯文本。

    Args:
        source_path: 文件路径。

    Returns:
        文档类型标识。
    """
    return _SUFFIX_DOC_TYPES.get(Path(source_path).suffix.lower(), "text")


class Chunking:
    """切块门面：按文档类型分发加载与父子切块。"""

    def __init__(self, config: dict[str, Any]) -> None:
        """初始化全部切块器。

        Args:
            config: chunking 配置字典，含 chunk_size、chunk_overlap。
        """
        self._chunkers: dict[str, BaseChunker] = {
            "markdown": MarkdownChunker(config),
            "pdf": PdfChunker(config),
            "text": TextChunker(config),
        }

    def load(self, path: Path) -> str:
        """按文件后缀选择加载器读取文档文本。

        Args:
            path: 文件路径。

        Returns:
            文档文本内容。
        """
        return self._chunkers[resolve_doc_type(str(path))].load(path)

    def split(self, text: str, doc_type: str) -> dict[str, list[dict[str, Any]]]:
        """按文档类型选择切块器执行父子切块。

        Args:
            text: 文档文本内容。
            doc_type: resolve_doc_type 返回的文档类型标识。

        Returns:
            {parents: [{parent_id, parent_text, metadata}], children: [{parent_id, child_text}]}。
        """
        result: dict[str, list[dict[str, Any]]] = self._chunkers[doc_type].split(text)
        logger.info(
            "文档切块完成: 类型=%s, 父块数=%d, 子块数=%d",
            doc_type, len(result["parents"]), len(result["children"]),
        )
        return result

"""RAG MCP 服务：streamable-http 传输，提供非流式索引与检索工具。"""
from __future__ import annotations

import sys
from typing import Any, cast

from fastmcp import FastMCP

from base.config import get_section

import rag

try:
    rag.init_storage()
except Exception as e:
    print(f"Qdrant 连接或集合初始化失败，请确认服务已启动（docker compose up -d）: {e}", file=sys.stderr)
    sys.exit(1)

_mcp_cfg: dict[str, Any] = get_section("mcp")
_HOST: str = str(_mcp_cfg.get("host", "127.0.0.1"))
_PORT: int = int(_mcp_cfg.get("port", 8000))

mcp: FastMCP = FastMCP(name="rag-mcp")


@mcp.tool
def index_doc(source_path: str) -> dict[str, Any]:
    """索引本地文档到向量库（集合名由服务端配置固定，标题自动取文件名）。

    Args:
        source_path: 待索引文件在服务端本机的路径。

    Returns:
        {status: 'ok', doc_id, chunk_num} / {status: 'duplicate', duplicate_of} /
        {status: 'error', err_msg}。
    """
    try:
        return rag.index_doc(source_path)
    except Exception as e:
        return {"status": "error", "err_msg": str(e)}


@mcp.tool
def retrieve(query: str, top_k: int | None = None) -> dict[str, Any]:
    """语义检索并生成答案。

    Args:
        query: 查询文本。
        top_k: 最大返回上下文条数，None 时取服务端配置 rag.retrieval.top_k。

    Returns:
        {contexts: [...], answer: ...}；错误时 {status: 'error', err_msg}。
    """
    try:
        return cast(dict[str, Any], rag.retrieve(
            query, top_k=top_k, streaming=False
        ))
    except Exception as e:
        return {"status": "error", "err_msg": str(e)}


def main() -> None:
    """启动 MCP streamable-http 服务。"""
    mcp.run(transport="http", host=_HOST, port=_PORT)


if __name__ == "__main__":
    main()

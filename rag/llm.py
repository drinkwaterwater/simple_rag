"""LLM — 大语言模型调用，OpenAI SDK 直连 DashScope 兼容端点。"""
from __future__ import annotations

import os
from typing import Any, Iterator

from openai import OpenAI

from base.config import require
from base.log import get_logger

logger = get_logger(__name__)

SYSTEM_PROMPT: str = (
    "你是知识问答助手，请根据检索到的上下文信息，准确、简洁地回答用户的问题。"
    "你只能依据检索到的上下文作答，若上下文不足以回答，请明确说明。"
)


class LLM:
    """大语言模型调用类，负责组装 RAG 问答提示词并调用模型。"""

    def __init__(
        self,
        config: dict[str, Any],
        *,
        client: OpenAI | None = None,
    ) -> None:
        """初始化 LLM 客户端。

        Args:
            config: llm 配置字典，chat_model、base_url、api_key_env 均必填。
            client: 可选的 OpenAI 实例（测试注入）。
        """
        model: str = require(config, "chat_model", "rag.llm")
        base_url: str = require(config, "base_url", "rag.llm")
        api_key_env: str = require(config, "api_key_env", "rag.llm")

        api_key: str = os.getenv(api_key_env, "")
        if not api_key:
            logger.warning("环境变量 %s 未设置 API key，LLM 调用将失败", api_key_env)
        self._client: OpenAI = client or OpenAI(base_url=base_url, api_key=api_key)
        self._model: str = model

    def _build_messages(self, query: str, contexts: list[str]) -> list[dict[str, Any]]:
        """组装 RAG 问答的消息列表。"""
        ctx: str = "\n\n".join(contexts) if contexts else "（无检索上下文）"
        return [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"上下文:\n{ctx}\n\n问题: {query}"},
        ]

    def generate(self, query: str, contexts: list[str]) -> str:
        """根据检索上下文生成答案。

        Args:
            query: 用户查询文本。
            contexts: 检索到的上下文文本列表。

        Returns:
            生成的答案文本。
        """
        completion = self._client.chat.completions.create(
            model=self._model,
            messages=self._build_messages(query, contexts),
            temperature=0.2,
        )
        return completion.choices[0].message.content or ""

    def generate_stream(self, query: str, contexts: list[str]) -> Iterator[str]:
        """根据检索上下文流式生成答案。

        Args:
            query: 用户查询文本。
            contexts: 检索到的上下文文本列表。

        Yields:
            增量文本片段，拼接后为完整答案。
        """
        stream = self._client.chat.completions.create(
            model=self._model,
            messages=self._build_messages(query, contexts),
            temperature=0.2,
            stream=True,
        )
        for event in stream:
            if not event.choices:
                continue
            delta: str = event.choices[0].delta.content or ""
            if delta:
                yield delta

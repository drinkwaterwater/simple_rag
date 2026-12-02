"""基于 LangGraph/LangChain 回调的通用节点观测框架：识别节点生命周期并分发给可插拔观察者。"""
from __future__ import annotations

import time
from typing import Any, Hashable, Protocol, runtime_checkable

from langchain_core.callbacks import BaseCallbackHandler

from base.log import get_logger

logger = get_logger(__name__)


@runtime_checkable
class NodeObserver(Protocol):
    """节点生命周期观察者协议：按需实现各阶段回调，用于扩展耗时、计数、追踪等指标。

    处理器只把每个节点最外层 run 的 start / end / error 事件派发过来，观察者无需关心
    LangGraph 的 run_id 关联与子调用去重细节。
    """

    def on_node_start(self, node: str, run_id: Hashable) -> None:
        """节点开始执行时调用。"""
        ...

    def on_node_end(self, node: str, run_id: Hashable) -> None:
        """节点正常结束时调用。"""
        ...

    def on_node_error(self, node: str, run_id: Hashable, error: BaseException) -> None:
        """节点执行出错时调用。"""
        ...

    def collect(self) -> dict[str, Any]:
        """返回本观察者汇总出的指标字典。"""
        ...


class TimingObserver:
    """节点耗时观察者：按 run_id 记录每个节点最外层执行的墙钟耗时（毫秒）。"""

    def __init__(self) -> None:
        """初始化空白的计时状态。"""
        self._starts: dict[Hashable, tuple[str, float]] = {}
        self.timings: dict[str, float] = {}

    def on_node_start(self, node: str, run_id: Hashable) -> None:
        """记录节点起始时间。

        Args:
            node: 节点名称。
            run_id: 本次节点 run 的唯一标识。
        """
        self._starts[run_id] = (node, time.perf_counter())

    def on_node_end(self, node: str, run_id: Hashable) -> None:
        """计算并保存节点耗时。

        Args:
            node: 节点名称。
            run_id: 本次节点 run 的唯一标识。
        """
        record: tuple[str, float] | None = self._starts.pop(run_id, None)
        if record:
            name, start = record
            self.timings[name] = round((time.perf_counter() - start) * 1000.0, 1)

    def on_node_error(self, node: str, run_id: Hashable, error: BaseException) -> None:
        """节点出错时仍结算已产生的耗时。

        Args:
            node: 节点名称。
            run_id: 本次节点 run 的唯一标识。
            error: 抛出到回调的异常。
        """
        self.on_node_end(node, run_id)

    def collect(self) -> dict[str, Any]:
        """返回节点耗时字典。

        Returns:
            节点名 -> 毫秒耗时。
        """
        return dict(self.timings)


class NodeTraceHandler(BaseCallbackHandler):
    """通用节点观测处理器：识别节点最外层 run，并把生命周期事件分发给多个观察者。

    仅跟踪每个节点的最外层 run（依据 metadata 的 langgraph_node），避免节点内部子调用
    （LLM、embedding 等）重复触发；run_id 关联使统计对并发与子调用也安全。新增观测维度
    只需实现一个 NodeObserver 并通过 observers 参数或 add_observer 注册。
    """

    def __init__(self, chain: str, observers: list[NodeObserver] | None = None) -> None:
        """初始化处理器。

        Args:
            chain: 链路名称（如 retrieve / index），用于日志标识。
            observers: 节点观察者列表；None 时默认仅挂载 TimingObserver（计时）。
        """
        self._chain: str = chain
        self._observers: list[NodeObserver] = (
            list(observers) if observers is not None else [TimingObserver()]
        )
        self._node_run: dict[str, Hashable] = {}
        self._run_node: dict[Hashable, str] = {}

    def add_observer(self, observer: NodeObserver) -> None:
        """注册额外的节点观察者。

        Args:
            observer: 待注册的观察者。
        """
        self._observers.append(observer)

    def on_chain_start(
        self,
        serialized: dict[str, Any] | None,
        inputs: dict[str, Any],
        *,
        run_id: Hashable | None = None,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        """run 开始时识别节点最外层 run 并派发 on_node_start。

        Args:
            serialized: 序列化的 Runnable 信息。
            inputs: 节点输入。
            run_id: 本次 run 的唯一标识。
            metadata: 回调元数据，含 LangGraph 注入的 langgraph_node。
            **kwargs: 其余回调参数。
        """
        node: str | None = (metadata or {}).get("langgraph_node")
        if not node or run_id is None or node in self._node_run:
            return
        self._node_run[node] = run_id
        self._run_node[run_id] = node
        for observer in self._observers:
            observer.on_node_start(node, run_id)

    def on_chain_end(
        self,
        outputs: dict[str, Any],
        *,
        run_id: Hashable | None = None,
        **kwargs: Any,
    ) -> None:
        """run 结束时按 run_id 匹配节点最外层 run 并派发 on_node_end。

        Args:
            outputs: 节点输出。
            run_id: 本次 run 的唯一标识。
            **kwargs: 其余回调参数。
        """
        node: str | None = self._run_node.pop(run_id, None) if run_id is not None else None
        if node is None:
            return
        self._node_run.pop(node, None)
        for observer in self._observers:
            observer.on_node_end(node, run_id)

    def on_chain_error(
        self,
        error: BaseException,
        *,
        run_id: Hashable | None = None,
        **kwargs: Any,
    ) -> None:
        """run 出错时按 run_id 匹配节点并派发 on_node_error。

        Args:
            error: 抛出到回调的异常。
            run_id: 本次 run 的唯一标识。
            **kwargs: 其余回调参数。
        """
        node: str | None = self._run_node.pop(run_id, None) if run_id is not None else None
        if node is None:
            return
        self._node_run.pop(node, None)
        for observer in self._observers:
            observer.on_node_error(node, run_id, error)

    def report(self, total_ms: float) -> dict[str, Any]:
        """汇总所有观察者指标，写入日志并返回。

        Args:
            total_ms: 整条链路的墙钟总耗时（毫秒）。

        Returns:
            各观察者 collect() 合并后的指标字典，附加 total 键。
        """
        merged: dict[str, Any] = {}
        for observer in self._observers:
            merged.update(observer.collect())
        summary: str = ", ".join(f"{name}={value}" for name, value in merged.items())
        logger.info("[%s] 节点观测: %s | 合计=%.1fms", self._chain, summary, total_ms)
        merged["total"] = round(total_ms, 1)
        return merged

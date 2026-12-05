"""RAG 交互式命令行：/index 索引、/ask 问答、/list 列举文档、/delete 删除文档，支持补全。"""
from __future__ import annotations

import itertools
import os
import sys
import threading
import unicodedata
from pathlib import Path
from typing import Any, Iterator

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.document import Document
from prompt_toolkit.history import FileHistory

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")
print("正在加载 RAG 资源，首次运行可能需要数分钟，请稍候……", file=sys.stderr)
import rag

try:
    rag.init_storage()
except Exception as e:
    print(f"Qdrant 连接或集合初始化失败，请确认服务已启动（docker compose up -d）: {e}", file=sys.stderr)
    sys.exit(1)

_COMMANDS: list[str] = ["/index", "/ask", "/list", "/delete", "/help", "/exit"]


def _display_width(text: str) -> int:
    """计算字符串在终端的显示列宽，CJK 全角字符按 2 列计。"""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


class _Spinner:
    """终端等待动画：后台线程向 stderr 循环输出旋转字符，适用于长耗时操作提示。"""

    def __init__(self, message: str) -> None:
        """初始化提示文本与停止事件。

        Args:
            message: 提示文字。
        """
        self._message: str = message
        self._stop: threading.Event = threading.Event()
        self._thread: threading.Thread | None = None
        self._width: int = 0

    def _run(self) -> None:
        frames: Iterator[str] = itertools.cycle(["|", "/", "-", "\\"])
        for ch in frames:
            if self._stop.is_set():
                break
            line: str = f"\r{ch} {self._message}"
            self._width = _display_width(line)
            sys.stderr.write(line)
            sys.stderr.flush()
            self._stop.wait(0.1)

    def start(self) -> None:
        """启动后台动画线程。"""
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """停止动画并清除当前行。"""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1)
        sys.stderr.write("\r" + " " * (self._width + 1) + "\r")
        sys.stderr.flush()


def _current_word(text_before_cursor: str) -> str:
    """取光标前最后一个空白分隔的词元（用于路径补全）。

    Args:
        text_before_cursor: 光标之前的输入文本。

    Returns:
        当前正在输入的词元，可能为空串。
    """
    i: int = len(text_before_cursor)
    while i > 0 and not text_before_cursor[i - 1].isspace():
        i -= 1
    return text_before_cursor[i:]


def _complete_path(word: str) -> Iterator[Completion]:
    """补全文件/目录路径，兼容 Windows 反斜杠与正斜杠。

    Args:
        word: 光标前当前路径词元（可含已输入的目录部分）。

    Yields:
        替换整个词元的补全项；目录补全后自动追加对应分隔符。
    """
    # 选择与用户输入一致的分隔符，默认跟随系统
    sep: str = "\\" if "\\" in word else ("/" if "/" in word else os.sep)
    cut: int = max(word.rfind("/"), word.rfind("\\"))
    if cut == -1:
        dir_part: str = ""
        prefix: str = word
        scan_dir: str = "."
    else:
        dir_part = word[: cut + 1]
        prefix = word[cut + 1:]
        scan_dir = os.path.expanduser(word[:cut])
    if not os.path.isdir(scan_dir):
        return
    try:
        entries: list[str] = os.listdir(scan_dir)
    except OSError:
        return
    case_insensitive: bool = os.name == "nt"
    low_prefix: str = prefix.lower()
    for name in sorted(entries, key=str.lower):
        matched: bool = (
            name.lower().startswith(low_prefix) if case_insensitive else name.startswith(prefix)
        )
        if not matched:
            continue
        is_dir: bool = os.path.isdir(os.path.join(scan_dir, name))
        shown: str = name + sep if is_dir else name
        yield Completion(
            text=dir_part + shown, start_position=-len(word), display=shown
        )


class RagCompleter(Completer):
    """交互式命令补全器：补全斜杠命令，为 /index 补全文件路径、/delete 补全文档名。"""

    def get_completions(
        self, document: Document, complete_event: Any
    ) -> Iterator[Completion]:
        """根据当前输入生成补全候选。

        Args:
            document: 当前输入文档。
            complete_event: 触发补全的事件对象。

        Yields:
            匹配的补全项。
        """
        text: str = document.text_before_cursor
        stripped: str = text.lstrip()
        if not stripped:
            return
        # 仅输入了命令词元（尚未输入参数）：补全命令名
        if " " not in stripped:
            if stripped.startswith("/"):
                for cmd in _COMMANDS:
                    if cmd.startswith(stripped):
                        yield Completion(cmd, start_position=-len(stripped))
            return
        # 已给出命令：/index 补全文件路径，/delete 补全知识库中的文档名
        cmd, _, _ = stripped.partition(" ")
        if cmd == "/index":
            yield from _complete_path(_current_word(text))
        elif cmd == "/delete":
            word: str = _current_word(text)
            low_word: str = word.lower()
            try:
                names: list[str] = rag.list_docs()
            except Exception:
                return
            for name in names:
                if name.lower().startswith(low_word):
                    yield Completion(name, start_position=-len(word))


def _do_index(path_str: str) -> None:
    """执行文档索引并打印结果（标题自动取文件名）。

    Args:
        path_str: 命令后的文件路径串（可含空格，自动去除首尾空白与引号）。
    """
    path_str = path_str.strip().strip('"').strip("'")
    if not path_str:
        print("用法: /index <文件路径>", file=sys.stderr)
        return
    spinner = _Spinner(f"正在索引 {path_str}，请耐心等待……")
    spinner.start()
    try:
        result: dict[str, Any] = rag.index_doc(path_str)
    finally:
        spinner.stop()

    status: str = result.get("status", "error")
    if status == "ok":
        print(f"索引成功: doc_id={result['doc_id']}, 切块数={result['chunk_num']}")
    elif status == "duplicate":
        print(f"重复文档，已存在: doc_id={result.get('duplicate_of', '')}")
    else:
        print(f"索引失败: {result.get('err_msg', '未知错误')}", file=sys.stderr)


def _do_ask(query: str) -> None:
    """执行流式检索问答，逐段打印答案（top_k 取自配置）。

    Args:
        query: 查询文本。
    """
    if not query:
        print("用法: /ask <问题>", file=sys.stderr)
        return
    spinner = _Spinner("正在检索并生成答案，请耐心等待……")
    spinner.start()
    answer_started: bool = False
    events: Iterator[dict[str, Any]] = rag.retrieve(
        query, streaming=True
    )
    try:
        for event in events:
            kind: str = event.get("event", "")
            if kind == "chunk":
                if not answer_started:
                    spinner.stop()
                    answer_started = True
                print(event.get("text", ""), end="", flush=True)
            elif kind == "done":
                if not answer_started:
                    spinner.stop()
                    answer_started = True
                print()
                contexts: list[dict[str, Any]] = event.get("contexts", [])
                titles: list[str] = [c.get("title", "") for c in contexts if c.get("title")]
                print(f"共引用 {len(contexts)} 条上下文: {', '.join(titles)}", file=sys.stderr)
                return
            elif kind == "error":
                if not answer_started:
                    spinner.stop()
                    answer_started = True
                print(f"\n检索失败: {event.get('err_msg', '未知错误')}", file=sys.stderr)
                return
    finally:
        if not answer_started:
            spinner.stop()


def _do_list() -> None:
    """列举知识库中已索引的文档文件名并打印。"""
    try:
        names: list[str] = rag.list_docs()
    except Exception as e:
        print(f"列举文档失败: {e}", file=sys.stderr)
        return
    if not names:
        print("知识库为空，可用 /index <文件路径> 索引文档。")
        return
    print(f"知识库共 {len(names)} 个文档:")
    for name in names:
        print(f"  {name}")


def _do_delete(file_name: str) -> None:
    """按文件名删除文档及其全部数据并打印结果。

    Args:
        file_name: 命令后的文件名串（自动去除首尾空白与引号）。
    """
    file_name = file_name.strip().strip('"').strip("'")
    if not file_name:
        print("用法: /delete <文件名>", file=sys.stderr)
        return
    result: dict[str, Any] = rag.delete_doc(file_name)
    status: str = result.get("status", "error")
    if status == "ok":
        print(f"已删除文档 {file_name}。")
    elif status == "not_found":
        print(f"未找到文档: {file_name}，可用 /list 查看知识库中的文档名。", file=sys.stderr)
    else:
        print(f"删除失败: {result.get('err_msg', '未知错误')}", file=sys.stderr)


def _print_help() -> None:
    """打印可用命令说明。"""
    print(
        "可用命令:\n"
        "  /index <文件路径>            索引文档，标题自动取文件名\n"
        "  /ask <问题>                检索并流式生成答案\n"
        "  /list                      列举知识库中的文档文件名\n"
        "  /delete <文件名>           按文件名删除文档及其全部数据\n"
        "  /help                      显示本帮助\n"
        "  /exit                      退出（也可按 Ctrl+D）\n"
        "提示: 输入 / 后按 Tab 补全命令；/index 补全文件路径；/delete 补全文档名。"
    )


def _print_banner() -> None:
    """打印欢迎横幅。"""
    print("=" * 48)
    print(" RAG 交互命令行  —  输入 /help 查看命令，/exit 退出")
    print("=" * 48)


def main() -> int:
    """交互式 CLI 主入口。

    Returns:
        进程退出码。
    """
    history_path: Path = Path.home() / ".simple_rag_history"
    session: PromptSession[str] = PromptSession(
        history=FileHistory(str(history_path)),
        completer=RagCompleter(),
        complete_while_typing=False,
    )

    _print_banner()
    while True:
        try:
            line: str = session.prompt(
                "rag> ",
                bottom_toolbar=" /index 索引  /ask 问答  /list 列举  /delete 删除  /help 帮助  /exit 退出 ",
            )
        except KeyboardInterrupt:
            continue
        except EOFError:
            print("再见！")
            break

        stripped: str = line.strip()
        if not stripped:
            continue

        cmd, _, rest = stripped.partition(" ")
        rest = rest.strip()

        try:
            if cmd == "/index":
                _do_index(rest)
            elif cmd == "/ask":
                _do_ask(rest)
            elif cmd == "/list":
                _do_list()
            elif cmd == "/delete":
                _do_delete(rest)
            elif cmd == "/help":
                _print_help()
            elif cmd in ("/exit", "/quit"):
                print("再见！")
                break
            else:
                print(f"未知命令: {cmd}，输入 /help 查看帮助", file=sys.stderr)
        except Exception as e:
            print(f"执行失败: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""日志模块：全项目统一的日志初始化与获取接口。"""
from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

_LOG_FORMAT: str = "[%(asctime)s] %(levelname)s %(name)s: %(message)s"
_DATE_FORMAT: str = "%Y-%m-%d %H:%M:%S"

_initialized: bool = False

_QUIET_LOGGERS: tuple[str, ...] = ("torch.distributed.elastic",)


def setup_logging(
    level: str = "INFO",
    file_path: str | Path = "data/logs/rag.log",
    max_bytes: int = 2_000_000,
    backup_count: int = 5,
) -> None:
    """初始化全局日志配置（文件轮转输出，幂等）。

    Args:
        level: 日志级别字符串。
        file_path: 日志文件路径，父目录不存在时自动创建。
        max_bytes: 单个日志文件最大字节数。
        backup_count: 保留的历史日志文件数量。
    """
    global _initialized
    if _initialized:
        return

    log_level: int = getattr(logging, level.upper(), logging.INFO)
    formatter: logging.Formatter = logging.Formatter(_LOG_FORMAT, datefmt=_DATE_FORMAT)

    log_file: Path = Path(file_path)
    log_file.parent.mkdir(parents=True, exist_ok=True)

    file_handler: RotatingFileHandler = RotatingFileHandler(
        filename=str(log_file),
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(log_level)

    root_logger: logging.Logger = logging.getLogger()
    root_logger.setLevel(log_level)
    root_logger.addHandler(file_handler)

    for name in _QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.ERROR)

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass

    _initialized = True


def console(message: str) -> None:
    """向标准错误输出一行用户可见的进度提示并立即刷新（用于启动期加载反馈）。

    Args:
        message: 提示文本。
    """
    print(message, file=sys.stderr, flush=True)


def get_logger(name: str) -> logging.Logger:
    """获取带模块名的 logger 实例。

    Args:
        name: 模块名称，通常传 __name__。

    Returns:
        对应的 Logger 实例。
    """
    return logging.getLogger(name)

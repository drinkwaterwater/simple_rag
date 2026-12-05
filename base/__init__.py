"""base — 基础设施：配置、日志、数据库、本地模型。导入本包即完成全局单例初始化。"""
from __future__ import annotations

from typing import Any

from base import config as config
from base import database as database
from base import log as log


def _bootstrap() -> None:
    """按依赖顺序初始化 base 层全局单例（幂等）。"""
    config.get_config()

    log_cfg: dict[str, Any] = config.get_section("base").get("log", {})
    log.setup_logging(
        level=log_cfg.get("level", "INFO"),
        file_path=str(config.resolve_path(log_cfg.get("file", "data/logs/rag.log"))),
        max_bytes=log_cfg.get("max_bytes", 2_000_000),
        backup_count=log_cfg.get("backup_count", 5),
    )

    database.init_database()


__all__ = ["config", "database", "log"]

_bootstrap()

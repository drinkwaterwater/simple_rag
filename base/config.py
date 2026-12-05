"""配置管理：读取项目根目录 config.yaml，提供全局配置访问接口。"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

ROOT_DIR: Path = Path(__file__).resolve().parent.parent
CONFIG_PATH: Path = ROOT_DIR / "config.yaml"


def _load_yaml() -> dict[str, Any]:
    """加载 YAML 配置文件，文件不存在时返回空字典。"""
    if CONFIG_PATH.exists():
        return yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    return {}


@lru_cache(maxsize=1)
def get_config() -> dict[str, Any]:
    """返回完整配置字典（单例缓存）。

    Returns:
        解析后的 config.yaml 全量字典。
    """
    return _load_yaml()


def get_section(section: str) -> dict[str, Any]:
    """获取指定顶层键的配置子字典。

    Args:
        section: 顶层键名，如 'base'、'rag'、'mcp'。

    Returns:
        该节的配置字典，不存在时返回空字典。
    """
    return get_config().get(section) or {}


def require(config: dict[str, Any], key: str, section: str = "") -> Any:
    """读取必填配置项，缺失时报错。

    Args:
        config: 配置字典。
        key: 配置键名。
        section: 所属配置节路径，用于错误提示。

    Returns:
        配置值。

    Raises:
        KeyError: 配置项缺失时抛出。
    """
    if key not in config:
        path: str = f"{section}.{key}" if section else key
        raise KeyError(f"缺少必填配置项: {path}")
    return config[key]


def resolve_path(path_str: str) -> Path:
    """将配置中的路径解析为绝对路径（相对路径基于项目根目录）。

    Args:
        path_str: 配置中声明的路径。

    Returns:
        绝对 Path 对象。
    """
    p: Path = Path(path_str)
    return p if p.is_absolute() else (ROOT_DIR / p)

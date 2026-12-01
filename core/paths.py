# -*- coding: utf-8 -*-
"""路径处理（平台插件版）。

插件以 Python 源码形式被平台同进程加载，没有 exe / _MEIPASS 概念。
app_dir() 仅用于定位包内只读资源；运行数据一律不写这里。
"""
from __future__ import annotations

import os


def is_frozen() -> bool:
    return False


def app_dir() -> str:
    """插件根目录（只读）。"""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resource_path(*parts: str) -> str:
    """包内只读资源路径，如样表。"""
    return os.path.join(app_dir(), *parts)

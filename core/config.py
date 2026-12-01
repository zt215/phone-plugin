# -*- coding: utf-8 -*-
"""配置读写（桌面版 / 平台插件版共用）。

两种运行模式：
  · 默认（桌面 GUI、网页版）：读写插件/项目根目录下的 config.json，保持原有行为。
  · 插件模式（main.py 设 PHONE_PLUGIN_MODE=1）：**不读也不写插件目录**，
    只读 DEFAULTS + 外部注入（环境变量 / PHONE_TOOL_CONFIG / 名单「配置」sheet）。
    因为平台更新插件时是整目录替换，往里写运行数据会丢，也不符合平台约束。

外部注入项：AMAP_KEY、BAIDU_AK、PHONE_BIZ_COOKIE、PHONE_TOOL_CONFIG(json 路径)。
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict

from .paths import app_dir

CONFIG_PATH = os.path.join(app_dir(), "config.json")

DEFAULTS: Dict[str, Any] = {
    # API Key
    "amap_key": "",
    "baidu_key": "",
    "biz_cookie": "",            # 天眼查/爱企查登录 Cookie（实验性源使用）
    # 数据源开关
    "enable_amap": True,
    "enable_baidu_map": True,
    "enable_website": True,
    "enable_search": True,
    "enable_biz_platform": False,
    # 抓取参数
    "concurrency": 4,            # 并发公司数
    "delay_ms": 800,             # 每次请求之间的随机间隔基准（毫秒）
    "timeout": 12,               # 单次请求超时（秒）
    "max_search_pages": 1,       # 搜索引擎翻页数
    "search_engines": ["baidu", "bing", "so"],
    # 手机号取向
    "mobile_focus": True,        # 检索词偏向"联系人手机"（适合发彩信场景）
    "prefer_mobile": True,       # 结果优先输出手机号；没有手机号才回落到座机
    "deep_fetch": True,          # 深挖搜索结果页正文
    "deep_pages": 2,             # 每个引擎深挖几条结果页
    # 其它
    "dedup_landline_area": True,
    "export_all_candidates": True,
}

ENV_CONFIG = "PHONE_TOOL_CONFIG"
ENV_KEYS = {
    "AMAP_KEY": "amap_key",
    "BAIDU_AK": "baidu_key",
    "PHONE_BIZ_COOKIE": "biz_cookie",
}


def plugin_mode() -> bool:
    return os.environ.get("PHONE_PLUGIN_MODE", "").strip() == "1"


def load() -> Dict[str, Any]:
    cfg = dict(DEFAULTS)

    # 1) 桌面/网页版：读项目根目录的 config.json（插件模式跳过）
    if not plugin_mode():
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cfg.update({k: v for k, v in data.items()
                            if k in DEFAULTS or k.startswith("_")})
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            pass

    # 2) 外部 JSON 配置（两种模式都支持）
    p = os.environ.get(ENV_CONFIG, "").strip()
    if p and os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cfg.update({k: v for k, v in data.items() if k in DEFAULTS})
        except (OSError, ValueError):
            pass

    # 3) 环境变量（Key 等敏感项）
    for env, key in ENV_KEYS.items():
        v = os.environ.get(env, "").strip()
        if v:
            cfg[key] = v
    return cfg


def save(cfg: Dict[str, Any]) -> None:
    """插件模式下绝不往插件目录写文件。"""
    if plugin_mode():
        p = os.environ.get(ENV_CONFIG, "").strip()
        if not p:
            return
        try:
            d = os.path.dirname(os.path.abspath(p))
            if d:
                os.makedirs(d, exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
        except OSError:
            pass
        return
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except OSError:
        pass

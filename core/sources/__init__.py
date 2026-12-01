# -*- coding: utf-8 -*-
"""数据源注册表。"""
from __future__ import annotations

from typing import Dict, List

from .amap import AmapSource
from .baidu import BaiduMapSource
from .base import Source
from .biz_platform import BizPlatformSource
from .search import SearchSource
from .website import WebsiteSource

ALL_SOURCES: List[Source] = [
    AmapSource(),
    BaiduMapSource(),
    WebsiteSource(),
    SearchSource(),
    BizPlatformSource(),
]

BY_ID: Dict[str, Source] = {s.id: s for s in ALL_SOURCES}

# 配置开关字段
ENABLE_FIELD = {
    "amap": "enable_amap",
    "baidu_map": "enable_baidu_map",
    "website": "enable_website",
    "search": "enable_search",
    "biz_platform": "enable_biz_platform",
}


def get_enabled_sources(cfg: Dict) -> List[Source]:
    out = []
    for s in ALL_SOURCES:
        if not cfg.get(ENABLE_FIELD.get(s.id, ""), True):
            continue
        if not s.available(cfg):
            continue
        out.append(s)
    return out

# -*- coding: utf-8 -*-
"""高德地图 POI 数据源。

使用高德开放平台 Web 服务「关键字搜索」接口（v3/place/text）。
免费个人 Key 每日有额度，返回 POI 的名称/地址/电话，是合规且稳定的企业电话来源。
申请：https://lbs.amap.com/  → 控制台 → 应用管理 → 创建应用 → 添加 Key（服务平台选「Web服务」）
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

from ..models import PhoneHit
from ..phone_utils import analyze
from ..utils import name_similarity
from .base import Source

API = "https://restapi.amap.com/v3/place/text"


class AmapSource(Source):
    id = "amap"
    name = "高德地图"
    requires_key = True
    key_field = "amap_key"

    def query(self, company: str, cfg: Dict[str, Any], session) -> List[PhoneHit]:
        key = cfg.get("amap_key", "").strip()
        if not key:
            return []
        params = {
            "key": key,
            "keywords": company,
            "city": cfg.get("amap_city", "全国") or "全国",
            "citylimit": "false",
            "offset": 20,
            "page": 1,
            "extensions": "all",
            "output": "JSON",
        }
        try:
            r = session.get(API, params=params, timeout=cfg.get("timeout", 12))
            data = r.json()
        except Exception:
            return []
        if data.get("status") != "1":
            return []

        hits: List[PhoneHit] = []
        for poi in data.get("pois", []):
            pname = poi.get("name", "") or ""
            sim = name_similarity(company, pname)
            if sim < 0.5:
                continue
            tel = poi.get("tel") or ""
            if not tel:
                continue
            for raw in re.split(r"[;,；，\s]+", tel):
                if not raw.strip():
                    continue
                info = analyze(raw)
                if not info:
                    continue
                hits.append(PhoneHit(
                    phone=info.normalized, raw=raw.strip(), source=self.id,
                    kind=info.kind, area=info.area, carrier=info.carrier,
                    company_in_hit=pname, name_match=sim,
                    context=f"{pname} {poi.get('address','')}",
                    url="",
                    evidence_key=f"poi:{pname}",
                ))
        return hits

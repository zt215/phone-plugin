# -*- coding: utf-8 -*-
"""百度地图 POI 数据源。

使用百度地图开放平台「地点检索」接口 place/v2/search（scope=2 返回电话）。
申请：https://lbsyun.baidu.com/ → 控制台 → 应用管理 → 创建应用（服务端）→ 获取 AK
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

from ..models import PhoneHit
from ..phone_utils import analyze
from ..utils import name_similarity
from .base import Source

API = "https://api.map.baidu.com/place/v2/search"


class BaiduMapSource(Source):
    id = "baidu_map"
    name = "百度地图"
    requires_key = True
    key_field = "baidu_key"

    def query(self, company: str, cfg: Dict[str, Any], session) -> List[PhoneHit]:
        ak = cfg.get("baidu_key", "").strip()
        if not ak:
            return []
        hits: List[PhoneHit] = []
        # 百度要求 region，先全国，失败再退化为无 region
        for region in ("全国", ""):
            params = {
                "query": company,
                "region": region,
                "output": "json",
                "ak": ak,
                "scope": 2,
                "page_size": 20,
                "page_num": 0,
            }
            try:
                r = session.get(API, params=params, timeout=cfg.get("timeout", 12))
                data = r.json()
            except Exception:
                break
            if data.get("status") != 0:
                continue
            results = data.get("results", []) or []
            for poi in results:
                pname = poi.get("name", "") or ""
                sim = name_similarity(company, pname)
                if sim < 0.5:
                    continue
                tel = poi.get("telephone") or ""
                if not tel:
                    continue
                for raw in re.split(r"[;,；，\s]+", tel):
                    if not raw.strip():
                        continue
                    info = analyze(raw)
                    if not info:
                        continue
                    add = (poi.get("address") or "")
                    hits.append(PhoneHit(
                        phone=info.normalized, raw=raw.strip(), source=self.id,
                        kind=info.kind, area=info.area, carrier=info.carrier,
                        company_in_hit=pname, name_match=sim,
                        context=f"{pname} {add}",
                        evidence_key=f"poi:{pname}",
                    ))
            if hits:
                break
        return hits

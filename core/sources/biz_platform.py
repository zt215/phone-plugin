# -*- coding: utf-8 -*-
"""企业信息平台数据源（实验性）。

爱企查 / 天眼查 / 企查查均对未登录请求做了强风控（验证码 / JS 渲染 / 登录墙），
普通抓取拿不到目标企业电话。本模块仅在用户提供「已登录浏览器 Cookie」时尝试，
成功率不保证，默认关闭。

更稳妥的做法：申请官方的企业数据 API（如天眼查开放平台、企查查开放平台等，多为付费）。
"""
from __future__ import annotations

import re
import urllib.parse
from typing import Any, Dict, List

from ..models import PhoneHit
from ..phone_utils import extract
from ..utils import name_similarity
from .base import Source

SEARCH_URL = {
    "tianyancha": "https://www.tianyancha.com/search?key={q}",
    "aiqicha": "https://aiqicha.baidu.com/s?q={q}",
    "qcc": "https://www.qcc.com/web/search?key={q}",
}


class BizPlatformSource(Source):
    id = "biz_platform"
    name = "企业信息平台"
    requires_key = True
    experimental = True
    key_field = "biz_cookie"

    def query(self, company: str, cfg: Dict[str, Any], session) -> List[PhoneHit]:
        cookie = (cfg.get("biz_cookie") or "").strip()
        if not cookie:
            return []
        headers = {"Cookie": cookie}
        hits: List[PhoneHit] = []
        for name, tpl in SEARCH_URL.items():
            url = tpl.format(q=urllib.parse.quote(company))
            try:
                r = session.get(url, headers=headers, timeout=cfg.get("timeout", 12))
            except Exception:
                continue
            text = re.sub(r"<[^>]+>", " ", r.text or "")
            text = re.sub(r"\s+", " ", text)
            if "验证" in text and len(text) < 5000:
                continue
            for info, ctx in extract(text, with_context=True):
                sim = 1.0 if company in ctx else 0.6
                hits.append(PhoneHit(
                    phone=info.normalized, raw=info.raw, source=self.id,
                    kind=info.kind, area=info.area, carrier=info.carrier,
                    company_in_hit=company, name_match=max(sim, name_similarity(company, company)),
                    context=ctx, url=url, evidence_key=name,
                ))
        return hits

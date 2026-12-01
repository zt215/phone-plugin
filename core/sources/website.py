# -*- coding: utf-8 -*-
"""企业官网数据源。

流程：搜索公司官网 → 抓首页与常见「联系我们/关于我们」页 → 抽取电话与联系人。
只抓页面可见文本，不碰登录墙；遵守 robots 基本礼仪（限速、少量页面）。
"""
from __future__ import annotations

import re
import urllib.parse
from typing import Any, Dict, List

from ..models import PhoneHit
from ..phone_utils import analyze, extract
from ..utils import company_text_match, html_to_text
from .base import Source
from .search import find_candidate_sites, extract_contact

# 常见「联系我们」路径
CONTACT_PATHS = [
    "contact", "contact.html", "contactus", "contactus.html", "contact-us",
    "lianxi", "lianxi.html", "lxwm", "lxwm.html", "contact/", "about",
    "aboutus", "about.html", "gywm", "gywm.html", "gywm.html", "gsjj.html",
]


class WebsiteSource(Source):
    id = "website"
    name = "企业官网"

    def query(self, company: str, cfg: Dict[str, Any], session) -> List[PhoneHit]:
        sites = find_candidate_sites(company, cfg, session, limit=2)
        if not sites:
            return []
        hits: List[PhoneHit] = []
        seen = set()

        for site in sites:
            parsed = urllib.parse.urlparse(site)
            base = "{0.scheme}://{0.netloc}".format(parsed)
            host = parsed.netloc
            pages = [site] + [urllib.parse.urljoin(base + "/", p) for p in CONTACT_PATHS]
            for page in pages:
                try:
                    r = session.get(page, timeout=cfg.get("timeout", 12))
                except Exception:
                    continue
                if r.status_code != 200 or not r.text:
                    continue
                text = html_to_text(r.text)
                if len(text) < 60:
                    continue
                # 页面里是否提到该公司 → 判定官网归属；未提及则整页不采信
                m = company_text_match(company, text)
                if m < 0.7:
                    # 若页面没提到公司名，说明可能不是官网，跳过（避免误采）
                    continue
                for info, ctx in extract(text, with_context=True):
                    if info.normalized in seen:
                        continue
                    seen.add(info.normalized)
                    hits.append(PhoneHit(
                        phone=info.normalized, raw=info.raw, source=self.id,
                        kind=info.kind, area=info.area, carrier=info.carrier,
                        contact=extract_contact(ctx),
                        company_in_hit=company,
                        name_match=m,
                        context=ctx, url=page, evidence_key=host,
                    ))
                # 首页若已拿到号码，就不必再翻该站的其它页
                if hits and page == site:
                    break
        return hits

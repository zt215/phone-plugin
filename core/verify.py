# -*- coding: utf-8 -*-
"""多源交叉验证与置信度评分。

核心思想：一个号码越是被多个「相互独立」的来源同时指向同一家公司，
其可信度越高。地图 POI 与官网属于强证据，搜索摘要属于弱证据；
若号码归属地与公司注册地一致，再加成。
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Dict, List, Tuple

from .models import CompanyResult, PhoneHit, SOURCE_NAMES
from .regions import guess_company_cities

# 强证据来源（单独出现也可能判定为该公司电话）
STRONG_SOURCES = {"amap", "baidu_map", "website"}


def _kind_priority(kind: str) -> int:
    # 分数相同时，座机（可核验属地）优先于手机，最后才是 400 服务热线
    return {"座机": 0, "手机": 1, "服务热线": 2}.get(kind, 3)


def aggregate(row_index: int, company: str, hits: List[PhoneHit],
              prefer_mobile: bool = True) -> CompanyResult:
    res = CompanyResult(row_index=row_index, company=company)
    res.hits = list(hits)
    if not hits:
        res.status = "未找到"
        res.note = "各渠道均未发现有效电话"
        return res

    cities = guess_company_cities(company)

    # 按归一化号码分组
    groups: Dict[str, List[PhoneHit]] = defaultdict(list)
    for h in hits:
        if h.phone:
            groups[h.phone].append(h)

    scored: List[Tuple[float, int, str, List[PhoneHit]]] = []
    for phone, hs in groups.items():
        # 每个来源取最好的那次命中，避免同一来源刷分
        best_per_source: Dict[str, float] = {}
        for h in hs:
            v = h.weight * max(0.0, min(1.0, h.name_match))
            if h.source not in best_per_source or v > best_per_source[h.source]:
                best_per_source[h.source] = v
        strongest = max(best_per_source.values())
        distinct = len(best_per_source)
        ev_units = len({h.ev_key for h in hs})

        kind = hs[0].kind
        area = hs[0].area
        city_hit = bool(cities) and any(c in (area or "") for c in cities)
        ctx_has_city = bool(cities) and any(
            c in (h.context or "") for h in hs for c in cities
        )

        # ---- 0~100 可信度分 ----
        score = strongest * 55.0                      # 最强证据（0~55）
        score += min(max(distinct - 1, 0), 3) * 14.0  # 跨来源佐证（最多 +42）
        score += min(max(ev_units - distinct, 0), 2) * 8.0  # 同源多引擎/多页面佐证（最多 +16）
        if city_hit:
            score += 12.0                             # 号码归属地与公司注册地一致
            if distinct == 1 and strongest >= 0.9:
                score += 10.0                         # 单一强证据(如地图精确匹配)+属地一致
        elif ctx_has_city:
            score += 8.0                              # 上下文出现公司所在城市
        if kind == "服务热线":
            score -= 14.0
        score = max(0.0, min(100.0, score))

        if score >= 72:
            conf = "高"
        elif score >= 45:
            conf = "中"
        else:
            conf = "低"
        priority = _kind_priority(kind)
        scored.append((score, conf, priority, ev_units, phone, hs))

    # 排序：分数高 → 独立佐证多 → 手机优先
    scored.sort(key=lambda x: (-x[0], -x[3], -x[2], x[4]))

    # 若"优先手机号"：只在手机候选里挑最优（找不到手机才回落到座机）
    mobile_rows = [s for s in scored if s[5][0].kind == "手机"]
    if prefer_mobile and mobile_rows:
        top_score, confidence, _, _, top_phone, top_hits = mobile_rows[0]
        res.has_mobile = True
    else:
        top_score, confidence, _, _, top_phone, top_hits = scored[0]
        res.has_mobile = bool(mobile_rows)

    # 全部手机号候选（发彩信首选），按分数排序
    res.mobile_phones = "；".join(
        f"{s[4]}({SOURCE_NAMES.get(s[5][0].source, s[5][0].source)})" for s in mobile_rows[:8]
    )

    distinct_sources = {h.source for h in top_hits}

    # ---- 判定：是 / 很可能 / 待核实 ----
    strong = any(h.source in STRONG_SOURCES and h.name_match >= 0.75 for h in top_hits)
    if confidence == "高" or (confidence == "中" and strong):
        verdict = "是"
    elif confidence == "中":
        verdict = "很可能"
    else:
        verdict = "待核实"
    is_target = verdict == "是"

    # 联系人：同一号码的各命中里，出现次数最多的非空联系人
    contacts = [h.contact for h in top_hits if h.contact]
    best_contact = ""
    if contacts:
        best_contact = max(set(contacts), key=contacts.count)
    if not best_contact:
        # 退而求其次：所有命中里有联系人的
        all_contacts = [h.contact for h in hits if h.contact]
        if all_contacts:
            best_contact = max(set(all_contacts), key=all_contacts.count)

    res.best_phone = top_phone
    res.best_contact = best_contact
    res.phone_kind = top_hits[0].kind
    res.area = top_hits[0].area
    res.carrier = top_hits[0].carrier
    res.score = round(top_score, 1)
    res.confidence = confidence
    res.verdict = verdict
    res.is_target = is_target
    res.source_count = len(distinct_sources)
    res.sources = "、".join(SOURCE_NAMES.get(s, s) for s in sorted(distinct_sources))
    res.best_url = next((h.url for h in top_hits if h.url), "")
    res.status = "完成"

    # 备注：把判断依据讲清楚
    parts = []
    if verdict == "是":
        parts.append("多源一致，判定可靠" if len(distinct_sources) >= 2 else "来源可靠，判定为该司电话")
    elif verdict == "很可能":
        parts.append("证据较充分，建议电话回访确认")
    else:
        parts.append("证据不足，建议电话回访核实")
    if cities and res.area and any(c in res.area for c in cities):
        parts.append("号码归属地与公司注册地一致")
    if len(distinct_sources) >= 2:
        parts.append(f"{len(distinct_sources)} 个独立来源一致")
    if res.phone_kind == "服务热线":
        parts.append("为400/800客服热线，通常非负责人专线")
    if res.best_contact:
        parts.append(f"来源提及联系人：{res.best_contact}")
    # 地图 POI 命中的主体名可能不是目标公司本部（如品牌门店/经销商），如实提示
    from .utils import clean_company, name_similarity
    shop_words = ("店", "专卖", "经销", "加盟", "超市", "商行", "门市", "连锁", "批发")
    core = clean_company(company)
    poi_names = []
    for h in top_hits:
        if h.source in ("amap", "baidu_map") and h.company_in_hit:
            nm = h.company_in_hit.strip()
            if not nm or nm == company or nm in poi_names:
                continue
            is_shop = any(w in nm for w in shop_words)
            same_entity = (core and (core in nm or nm in core)) or name_similarity(company, nm) >= 0.9
            if same_entity and not is_shop:
                continue
            poi_names.append(nm)
    if poi_names:
        parts.append(f"地图命中主体：{poi_names[0]}（疑似门店/经销商/非本部，请核对）")
    if res.has_mobile and res.phone_kind == "手机":
        parts.append("已找到手机号，可直接发彩信（建议先简短电话确认身份）")
    elif res.has_mobile:
        parts.append("另有手机号候选，见「手机号（发彩信）」列")
    else:
        parts.append("未找到手机号，公开渠道该企业仅见座机，如需彩信建议补充企业数据API")
    res.note = "；".join(parts)

    # 全部候选号码（备查）
    others = [f"{p}({SOURCE_NAMES.get(hs[0].source, hs[0].source)})"
              for _, _, _, _, p, hs in scored[1:6]]
    res.all_phones = "；".join(others)
    return res


def candidate_detail(hits: List[PhoneHit]) -> List[dict]:
    """返回逐条命中明细，供导出「全部候选」工作表使用。"""
    rows = []
    for h in hits:
        rows.append({
            "号码": h.phone,
            "原始写法": h.raw,
            "号码类型": h.kind,
            "归属地": h.area,
            "运营商": h.carrier,
            "来源": SOURCE_NAMES.get(h.source, h.source),
            "来源中公司名": h.company_in_hit,
            "公司名匹配度": round(h.name_match, 2),
            "联系人候选": h.contact,
            "上下文": (h.context or "")[:200],
            "链接": h.url,
        })
    return rows

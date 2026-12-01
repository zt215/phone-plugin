# -*- coding: utf-8 -*-
"""通用工具：HTTP 会话、礼貌延迟、公司名清洗与相似度、HTML 文本化。"""
from __future__ import annotations

import random
import re
import time
from difflib import SequenceMatcher

import requests

UA_POOL = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:123.0) Gecko/20100101 Firefox/123.0",
]


def new_session() -> requests.Session:
    s = requests.Session()
    s.headers.update({
        "User-Agent": random.choice(UA_POOL),
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })
    return s


def polite_sleep(delay_ms: int) -> None:
    """请求间随机停顿，降低被风控概率。"""
    if delay_ms <= 0:
        return
    base = delay_ms / 1000.0
    time.sleep(base * random.uniform(0.6, 1.6))


# ---------------------------------------------------------------------------
# 公司名处理
# ---------------------------------------------------------------------------
_STRIP_WORDS = [
    "有限责任公司", "股份有限公司", "有限公司", "集团有限公司", "有限",
    "股份公司", "公司", "集团", "股份", "分公司", "子公司",
]

# 行业通用词，用于剥离出"品牌词"
_INDUSTRY_WORDS = [
    "科技", "技术", "网络", "信息", "实业", "贸易", "商贸", "电子", "机械",
    "文化", "传媒", "生物", "医药", "食品", "建筑", "装饰", "物流", "咨询",
    "管理", "投资", "发展", "工程", "智能", "数据", "软件", "控股", "服务",
    "企业", "商贸", "制造", "材料", "能源", "环保", "教育", "健康", "电商",
]

_REGION_HEAD = re.compile(r"^(?:中国)?[\u4e00-\u9fa5]{2,4}(?:市|省|自治区|地区|县|自治州)")

from .regions import REGION_CITIES as _REGION_CITIES  # noqa: E402

_REGION_NAMES = sorted(_REGION_CITIES.keys(), key=len, reverse=True)


def clean_company(name: str) -> str:
    """去掉地区前缀与公司后缀，得到"核心字"（尽量保留品牌词）。"""
    s = (name or "").strip().replace("（", "(").replace("）", ")")
    # 去「XX市/省/自治区」形式的前缀
    stripped = _REGION_HEAD.sub("", s)
    s = stripped or s
    # 去开头无后缀的已知城市/省份名（如「杭州娃哈哈」→「娃哈哈」）
    for rn in _REGION_NAMES:
        if s.startswith(rn) and len(s) > len(rn) + 1:
            s = s[len(rn):]
            break
    # 去括号内容
    s = re.sub(r"\([^)]*\)", "", s)
    for w in _STRIP_WORDS:
        s = s.replace(w, "")
    return s.strip()


def brand_token(name: str) -> str:
    """尽量提取品牌词（用于在网页文本中判断是否提到该公司）。"""
    core = clean_company(name)
    for w in _INDUSTRY_WORDS:
        core = core.replace(w, "")
    core = core.strip()
    # 若剥离过度，回退到完整核心字
    return core if len(core) >= 2 else clean_company(name)


def company_text_match(company: str, text: str) -> float:
    """判断一段文本是否在谈论目标公司，返回 0~1。"""
    if not company or not text:
        return 0.0
    if company in text:
        return 1.0
    core = clean_company(company)
    if core and core in text:
        return 1.0
    brand = brand_token(company)
    if brand and brand in text:
        return 0.9
    # 前缀 token（品牌名通常在公司名前置位）
    for n, sc in ((4, 0.85), (3, 0.8), (2, 0.7)):
        if len(core) >= n and core[:n] in text:
            return sc
    return 0.0



def name_similarity(a: str, b: str) -> float:
    """两个公司名的相似度 0~1。核心字完全相同或互为子串 → 1.0。"""
    if not a or not b:
        return 0.0
    ca, cb = clean_company(a), clean_company(b)
    if not ca or not cb:
        return 0.0
    if ca == cb:
        return 1.0
    if ca in cb or cb in ca:
        return 0.9
    # 全称直接子串
    if a in b or b in a:
        return 0.95
    return SequenceMatcher(None, ca, cb).ratio()


def looks_like_company(text: str) -> bool:
    return bool(re.search(r"(公司|企业|厂|店|中心|事务所|商行|经营部|集团|有限|厂)", text or ""))


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------
_TAG_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.S | re.I)
_ALL_TAG_RE = re.compile(r"<[^>]+>")


def html_to_text(html: str) -> str:
    """粗糙但够用的 HTML→纯文本（保留 <a> 的 href 意义不大，这里只要文本）。"""
    if not html:
        return ""
    t = _TAG_RE.sub(" ", html)
    t = _ALL_TAG_RE.sub(" ", t)
    t = (t.replace("&nbsp;", " ").replace("&amp;", "&")
          .replace("&quot;", '"').replace("&#39;", "'")
          .replace("&lt;", "<").replace("&gt;", ">"))
    return re.sub(r"[ \t\r\f\v]+", " ", t)

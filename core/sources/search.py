# -*- coding: utf-8 -*-
"""搜索引擎数据源（百度 / 必应 / 360）。

从搜索结果标题、摘要、页面正文中抽取电话号码，并结合上下文提取联系人与公司名。
这一路覆盖最广，但噪声较大，置信度权重较低，主要作为"交叉验证"的补充证据。

注：平台插件依赖白名单不含 lxml，HTML 解析统一走 core/htmllite.py（标准库）。
"""
from __future__ import annotations

import re
import urllib.parse
from typing import Any, Dict, List

from .. import htmllite
from ..models import PhoneHit
from ..phone_utils import analyze, extract
from ..utils import company_text_match, html_to_text
from .base import Source

_ENGINE_URL = {
    "baidu": "https://www.baidu.com/s?wd={q}&rn=20&ie=utf-8",
    "bing": "https://cn.bing.com/search?q={q}&count=20&setlang=zh-CN",
    "so": "https://www.so.com/s?q={q}&pn={pn}",
}

# 目录/聚合类站点，不作为"官网"，命中其内容时降权
DIRECTORY_DOMAINS = (
    "qcc.com", "tianyancha.com", "aiqicha.baidu.com", "qixin.com", "11467.com",
    "58.com", "ganji.com", "zhaopin.com", "51job.com", "liepin.com", "zhipin.com",
    "1688.com", "made-in-china.com", "baike.baidu.com", "wikipedia.org",
    "zhihu.com", "sohu.com", "sina.com", "163.com", "qq.com", "ifeng.com",
    "douban.com", "tieba.baidu.com", "wenku.baidu.com", "docin.com",
    "gov.cn", "creditchina.gov.cn", "gsxt.gov.cn", "chinabidding",
    "b2b", "huangye", "sogou.com", "so.com", "bing.com", "baidu.com",
)

# 联系人抽取
_RE_CONTACT = re.compile(
    r"(?:联系人|负责人|总经理|董事长|法人代表|法定代表人|执行董事|销售经理|业务经理|"
    r"经理|主任|厂长|先生|女士|小姐)\s*[:：]?\s*([\u4e00-\u9fa5]{2,4})"
)

# 非人名黑名单（页面 UI 词汇误命中）
_CONTACT_STOP = (
    "首页", "百度", "搜索", "登录", "注册", "更多", "免费", "在线", "客服",
    "电话", "手机", "咨询", "服务", "我们", "您的", "相关", "详情", "查看",
    "进入", "了解", "联系", "欢迎", "官方", "网站", "产品", "公司", "企业",
    "集团", "中心", "有限", "页面", "风险", "信息", "简介", "地图",
    "导航", "查询", "结果", "发布", "时间", "地区", "地址", "邮箱", "微信",
    # 「联系人：未提供/暂无」这类占位词
    "未提供", "暂无", "待定", "保密", "不详", "未知", "面议", "招商",
    "产品中心", "新闻中心",
)

# 整个取值就是占位词的，不算人名
_CONTACT_BLACKWORD = (
    "未提供", "暂无", "待定", "保密", "不详", "未知", "面议", "来电咨询",
)

# 姓名里带称谓时，称谓后面的字多半是下一句被贪婪吞进来的（如「韩女士联系」→「韩女士联」）
_TITLE_WORDS = (
    "董事长", "总经理", "法人代表", "法定代表人", "执行董事",
    "先生", "女士", "小姐", "经理", "主任", "厂长",
)


def extract_contact(text: str) -> str:
    if not text:
        return ""
    for m in _RE_CONTACT.finditer(text):
        name = m.group(1)
        # 去掉「负责人为张三」「联系人是李四」里的连接词
        name = re.sub(r"^[为是系由的之名叫作]+", "", name).strip()
        # 称谓后多余的字截掉（「韩女士联」→「韩女士」）
        for t in _TITLE_WORDS:
            i = name.find(t)
            if i >= 0:
                name = name[: i + len(t)]
                break
        if len(name) < 2:
            continue
        if name in _CONTACT_BLACKWORD:
            continue
        if any(w in name for w in _CONTACT_STOP):
            continue
        if name in ("先生", "女士", "小姐", "经理", "负责", "联系"):
            continue
        # 必须是纯中文人名（不含数字/英文/符号）
        if not re.fullmatch(r"[\u4e00-\u9fa5]{2,4}", name):
            continue
        return name
    return ""


def _engine_blocks(engine: str, html_text: str) -> List[str]:
    return htmllite.result_blocks(html_text, engine)


class SearchSource(Source):
    id = "search"
    name = "搜索引擎"

    def _collect(self, company, scope_text, eng, url, hits, seen_keys, force_mobile=False):
        """从一段文本里抽取号码。force_mobile=True 时只收手机号。"""
        dup = set()
        for info, ctx in extract(scope_text, with_context=True):
            if info.normalized in dup:
                continue
            if force_mobile and info.kind != "手机":
                continue
            dup.add(info.normalized)
            key = (eng, info.normalized)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            sim = company_text_match(company, ctx)
            # 手机号是"发彩信"的硬需求：即使上下文没带上公司名也保留，
            # 但标记低匹配度，交由后续验证降权/标"待核实"。
            if sim < 0.5:
                sim = 0.45
            hits.append(PhoneHit(
                phone=info.normalized, raw=info.raw, source=self.id,
                kind=info.kind, area=info.area, carrier=info.carrier,
                contact=extract_contact(ctx),
                company_in_hit=company, name_match=sim,
                context=ctx, url=url, evidence_key=f"{eng}",
            ))

    def query(self, company: str, cfg: Dict[str, Any], session) -> List[PhoneHit]:
        engines = cfg.get("search_engines") or ["baidu", "bing", "so"]
        pages = max(1, int(cfg.get("max_search_pages", 1)))
        timeout = int(cfg.get("timeout", 12))
        mobile_focus = bool(cfg.get("mobile_focus", True))
        deep = bool(cfg.get("deep_fetch", True))
        deep_pages = max(0, int(cfg.get("deep_pages", 2)))

        from ..utils import brand_token
        keyword = brand_token(company) or company
        if mobile_focus:
            queries = [f'"{keyword}" 联系人 手机', f"{company} 联系电话"]
            if keyword != company:
                queries.append(f'"{keyword}" 手机号')
        else:
            queries = [f'"{keyword}" 联系电话 联系方式', f"{company} 电话"]
        queries = queries[:3 if mobile_focus else 2]

        hits: List[PhoneHit] = []
        seen_keys = set()

        for eng in engines:
            if eng not in _ENGINE_URL:
                continue
            first_page_html = ""
            for q in queries:
                for pn in range(pages):
                    url = _ENGINE_URL[eng].format(q=urllib.parse.quote(q), pn=pn)
                    try:
                        r = session.get(url, timeout=timeout)
                    except Exception:
                        continue
                    body = r.text or ""
                    if len(body) < 1500:
                        continue
                    if not first_page_html:
                        first_page_html = body
                    blocks = _engine_blocks(eng, body)
                    scope_text = " \n ".join(blocks) if blocks else re.sub(r"<[^>]+>", " ", body)
                    scope_text = re.sub(r"\s+", " ", scope_text)
                    if scope_text.strip():
                        self._collect(company, scope_text, eng, url, hits, seen_keys)

            # ---- 深挖：抓取该引擎前几条结果页正文，抽取手机号/联系人 ----
            if deep and deep_pages and first_page_html:
                links = htmllite.result_links(first_page_html, eng)[: deep_pages + 2]
                if eng in ("baidu", "so"):
                    links = [x for x in (_resolve(u, session, timeout) for u in links[:4]) if x]
                used = 0
                for link in links:
                    if used >= deep_pages:
                        break
                    if not link.startswith("http") or _is_blocked(link):
                        continue
                    used += 1
                    try:
                        rp = session.get(link, timeout=timeout)
                    except Exception:
                        continue
                    text = html_to_text(rp.text or "")
                    if len(text) < 100:
                        continue
                    # 页面必须确实在讲这家公司
                    if company_text_match(company, text) < 0.5:
                        continue
                    self._collect(company, re.sub(r"\s+", " ", text), eng,
                                  link, hits, seen_keys)
        return hits


# ---------------------------------------------------------------------------
# 官网发现（供 website 源使用）
# ---------------------------------------------------------------------------
_BLOCKED_HOSTS = DIRECTORY_DOMAINS + (
    "go.microsoft.com", "microsoft.com", "msn.com", "companyhomepages.com",
    "taobao.com", "tmall.com", "jd.com", "pinduoduo.com", "alibaba.com",
    "bing.com", "sogou.com", "so.com", "baidu.com", "sm.cn", "toutiao.com",
)


def _host_of(url: str) -> str:
    try:
        return urllib.parse.urlparse(url).netloc.lower()
    except Exception:
        return ""


def _is_blocked(url: str) -> bool:
    h = _host_of(url)
    if not h:
        return True
    return any(d in h for d in _BLOCKED_HOSTS)


def _resolve(url: str, session, timeout: int) -> str:
    """解析搜索跳转链（百度 / 360 的 link 中转），拿到真实 URL。"""
    try:
        r = session.get(url, timeout=timeout, allow_redirects=True)
        return r.url if r.url.startswith("http") else ""
    except Exception:
        return ""


def find_candidate_sites(company: str, cfg: Dict[str, Any], session, limit: int = 3) -> List[str]:
    """用搜索引擎找该公司的候选官网 URL（只取结果标题直链，排除目录/聚合站）。

    注意：搜索引擎对超长公司全称会"降智"（返回无关结果），
    因此这里用「品牌词」加引号检索更准。
    """
    from ..utils import brand_token
    keyword = brand_token(company) or company
    q = f'"{keyword}" 官网'
    timeout = int(cfg.get("timeout", 12))
    raw: List[str] = []

    # 1) 必应 / 360 / 百度 的结果标题链接
    for eng in ("bing", "so", "baidu"):
        if len(raw) >= limit * 2:
            break
        url = _ENGINE_URL[eng].format(q=urllib.parse.quote(q), pn=0)
        try:
            r = session.get(url, timeout=timeout)
        except Exception:
            continue
        links = htmllite.result_links(r.text or "", eng)
        # 百度/360 为跳转链，需还原真实地址
        if eng in ("baidu", "so"):
            links = [x for x in (_resolve(u, session, timeout) for u in links[:4]) if x]
        raw.extend(links)

    # 去重（按域名）+ 过滤目录站
    seen_host = set()
    result: List[str] = []
    for u in raw:
        if not u.startswith("http") or _is_blocked(u):
            continue
        h = _host_of(u)
        if h in seen_host:
            continue
        seen_host.add(h)
        result.append(u.split("#")[0])
        if len(result) >= limit:
            break
    return result

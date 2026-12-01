# -*- coding: utf-8 -*-
"""极简 HTML DOM：用标准库 html.parser 替代 lxml。

平台插件的依赖白名单不含 lxml，这里只实现抓取逻辑真正需要的三件事：
    1) 按 class 找搜索结果容器；
    2) 取容器内的全部文本（等价于 lxml 的 itertext）；
    3) 取容器里 h2/h3 下的标题直链 <a href>。

不追求完整 HTML 规范，容忍真实页面里的未闭合标签。
"""
from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Callable, Dict, List, Optional, Union

_VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}
_SKIP_TEXT_TAGS = {"script", "style", "noscript", "template"}

Child = Union["Node", str]


class Node:
    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag: str, attrs: Optional[Dict[str, str]] = None,
                 parent: Optional["Node"] = None):
        self.tag = tag
        self.attrs: Dict[str, str] = attrs or {}
        self.children: List[Child] = []
        self.parent = parent

    @property
    def classes(self) -> List[str]:
        return (self.attrs.get("class") or "").split()

    def cls_contains(self, sub: str) -> bool:
        return any(sub in c for c in self.classes)

    def descendants(self):
        for c in self.children:
            if isinstance(c, Node):
                yield c
                yield from c.descendants()

    def itertext(self) -> List[str]:
        out: List[str] = []
        for c in self.children:
            if isinstance(c, str):
                out.append(c)
            else:
                out.extend(c.itertext())
        return out

    def text_of(self) -> str:
        t = " ".join(self.itertext()).replace("\xa0", " ")
        return re.sub(r"\s+", " ", t).strip()


class _Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root")
        self.stack: List[Node] = [self.root]

    def _push(self, tag, attrs, keep_open: bool):
        a: Dict[str, str] = {}
        for k, v in (attrs or []):
            if k:
                a[k.lower()] = v or ""
        n = Node(tag, a, self.stack[-1])
        self.stack[-1].children.append(n)
        if keep_open and tag not in _VOID_TAGS:
            self.stack.append(n)

    def handle_starttag(self, tag, attrs):
        self._push(tag, attrs, True)

    def handle_startendtag(self, tag, attrs):
        self._push(tag, attrs, False)

    def handle_endtag(self, tag):
        # 容错：从栈顶往下找最近的匹配标签，中间未闭合的一并弹出
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        if not data:
            return
        for n in self.stack[1:]:
            if n.tag in _SKIP_TEXT_TAGS:
                return
        self.stack[-1].children.append(data)


def parse(html: str) -> Node:
    p = _Parser()
    try:
        p.feed(html or "")
        p.close()
    except Exception:
        pass
    return p.root


# ---------------------------------------------------------------------------
# 各搜索引擎的结果容器规则（对齐原 lxml 版 xpath）
# ---------------------------------------------------------------------------
def _predicates(engine: str) -> List[Callable[[Node], bool]]:
    if engine == "baidu":
        return [
            lambda n: n.tag == "div" and n.cls_contains("result")
            and not n.cls_contains("result-op"),
            lambda n: n.tag == "div" and n.cls_contains("c-container"),
        ]
    if engine == "bing":
        return [lambda n: n.tag in ("li", "div") and n.cls_contains("b_algo")]
    if engine == "so":
        return [
            lambda n: n.tag in ("li", "div") and n.cls_contains("res-list"),
            lambda n: n.tag in ("li", "div") and n.cls_contains("result"),
        ]
    return []


def _top_matches(root: Node, pred: Callable[[Node], bool]) -> List[Node]:
    """只保留最外层匹配节点，避免嵌套容器把同一段文本重复多次。"""
    out: List[Node] = []

    def walk(n: Node, ancestor_matched: bool):
        for c in n.children:
            if not isinstance(c, Node):
                continue
            m = pred(c)
            if m and not ancestor_matched:
                out.append(c)
            walk(c, ancestor_matched or m)

    walk(root, False)
    return out


def result_blocks(html: str, engine: str) -> List[str]:
    """返回搜索结果块的纯文本列表（等价 lxml 版 _engine_blocks）。"""
    root = parse(html)
    for pred in _predicates(engine):
        nodes = _top_matches(root, pred)
        if nodes:
            texts = [n.text_of() for n in nodes]
            texts = [t for t in texts if t]
            if texts:
                return texts
    return []


def result_links(html: str, engine: str) -> List[str]:
    """返回搜索结果块里 h2/h3 下的标题直链（等价 lxml 版 _result_links）。"""
    root = parse(html)
    links: List[str] = []
    for pred in _predicates(engine):
        nodes = _top_matches(root, pred)
        if not nodes:
            continue
        for blk in nodes:
            for d in blk.descendants():
                if d.tag not in ("h2", "h3"):
                    continue
                for a in [d] + list(d.descendants()):
                    if a.tag == "a":
                        href = (a.attrs.get("href") or "").strip()
                        if href.startswith("http"):
                            links.append(href)
        if links:
            break
    return links

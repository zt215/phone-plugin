# -*- coding: utf-8 -*-
"""数据源接口定义。"""
from __future__ import annotations

from typing import Any, Dict, List

from ..models import PhoneHit


class Source:
    """所有数据源的基类。

    子类需实现 query()，返回 List[PhoneHit]。
    """

    id: str = ""
    name: str = ""
    requires_key: bool = False
    experimental: bool = False          # 实验性（成功率低）
    # 当 requires_key=True 时，配置里对应的 Key 字段名
    key_field: str = ""

    def available(self, cfg: Dict[str, Any]) -> bool:
        """是否已具备运行条件（如已配置 Key）。"""
        if self.requires_key:
            return bool((cfg.get(self.key_field) or "").strip())
        return True

    def query(self, company: str, cfg: Dict[str, Any], session) -> List[PhoneHit]:
        raise NotImplementedError

    # 便捷：构造命中
    @staticmethod
    def hit(phone: str, raw: str, source: str, **kw) -> PhoneHit:
        from ..phone_utils import analyze
        info = analyze(phone)
        return PhoneHit(
            phone=info.normalized if info else phone,
            raw=raw or phone,
            source=source,
            kind=info.kind if info else "",
            area=info.area if info else "",
            carrier=info.carrier if info else "",
            **kw,
        )

# -*- coding: utf-8 -*-
"""数据模型：一条命中记录、一家公司的最终结果。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List


# 各来源的置信权重（越高越可信）
SOURCE_WEIGHTS = {
    "amap": 1.0,     # 高德地图 POI
    "baidu_map": 1.0,  # 百度地图 POI
    "website": 0.85,  # 企业官网
    "search": 0.68,   # 搜索引擎摘要
    "biz_platform": 0.7,  # 企业信息平台（实验性）
}

SOURCE_NAMES = {
    "amap": "高德地图",
    "baidu_map": "百度地图",
    "website": "企业官网",
    "search": "搜索引擎",
    "biz_platform": "企业信息平台",
}


@dataclass
class PhoneHit:
    """一个来源里发现的一次号码命中。"""
    phone: str                 # 归一化号码
    raw: str                   # 原始写法
    source: str                # 来源 id
    kind: str = ""             # 手机/座机/服务热线
    area: str = ""
    carrier: str = ""
    contact: str = ""          # 联系人/负责人候选（如有）
    company_in_hit: str = ""   # 该来源中出现的公司名（用于比对）
    context: str = ""          # 上下文原文
    url: str = ""
    name_match: float = 1.0    # 公司名匹配度 0~1
    evidence_key: str = ""     # 证据单元（引擎名/域名/POI），用于独立佐证计数

    @property
    def ev_key(self) -> str:
        return self.evidence_key or self.source

    @property
    def source_name(self) -> str:
        return SOURCE_NAMES.get(self.source, self.source)

    @property
    def weight(self) -> float:
        return SOURCE_WEIGHTS.get(self.source, 0.5)


@dataclass
class CompanyResult:
    """一家公司的最终汇总结果。"""
    row_index: int
    company: str
    status: str = "待处理"      # 待处理/查询中/完成/未找到/错误
    hits: List[PhoneHit] = field(default_factory=list)

    best_phone: str = ""
    best_contact: str = ""
    phone_kind: str = ""
    area: str = ""
    carrier: str = ""
    confidence: str = ""        # 高 / 中 / 低
    verdict: str = ""           # 是 / 很可能 / 待核实
    score: float = 0.0          # 0~100 可信度分
    is_target: bool = False     # 是否判定为"该公司的电话"
    sources: str = ""           # 命中来源（逗号分隔）
    source_count: int = 0
    note: str = ""
    best_url: str = ""
    all_phones: str = ""        # 所有候选号码（备查）
    mobile_phones: str = ""     # 全部手机号候选（发彩信首选）
    has_mobile: bool = False    # 是否找到手机号

    def as_row(self) -> list:
        return [
            self.company,
            self.best_contact or "",
            self.best_phone or "",
            self.mobile_phones or "",
            self.phone_kind or "",
            self.area or "",
            self.carrier or "",
            self.verdict or "",
            self.confidence or "",
            self.source_count,
            self.sources or "",
            self.note or "",
        ]



EXPORT_HEADERS = [
    "公司名称", "负责人/联系人", "推荐号码", "手机号（发彩信）", "号码类型", "归属地",
    "运营商", "判定为该司电话", "证据强度", "命中来源数", "命中来源", "备注",
]

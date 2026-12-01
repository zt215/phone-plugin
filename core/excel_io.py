# -*- coding: utf-8 -*-
"""Excel / CSV 名单导入与结果导出。"""
from __future__ import annotations

import csv
import os
import re
from typing import Dict, List, Tuple

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .models import EXPORT_HEADERS, CompanyResult
from .verify import candidate_detail

_COMPANY_HINTS = ("公司", "企业", "单位", "客户", "商户", "机构", "名称", "全称")
_CONTACT_HINTS = ("负责人", "联系人", "姓名", "法人", "老板", "对接人")


def _norm(s) -> str:
    return re.sub(r"\s+", "", str(s or "")).strip()


def _pick_column(header: List[str], hints) -> int:
    for i, h in enumerate(header):
        h = _norm(h)
        if any(k in h for k in hints):
            return i
    return -1


def read_companies(path: str) -> Tuple[List[str], List[str]]:
    """读取名单，返回 (公司名列表, 名单中自带的负责人列表)。

    自动识别公司名列与负责人列；无表头时取第一列。
    """
    ext = os.path.splitext(path)[1].lower()
    rows: List[List[str]] = []

    if ext in (".csv", ".txt"):
        for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
            try:
                with open(path, "r", encoding=enc, newline="") as f:
                    sample = f.read(4096)
                    f.seek(0)
                    dialect = csv.Sniffer().sniff(sample, delimiters=",\t;，")
                    rows = [list(map(str, r)) for r in csv.reader(f, dialect)]
                break
            except (UnicodeDecodeError, csv.Error, OSError):
                continue
    else:
        wb = load_workbook(path, read_only=True, data_only=True)
        ws = wb.active
        for r in ws.iter_rows(values_only=True):
            rows.append(["" if c is None else str(c) for c in r])
        wb.close()

    rows = [r for r in rows if any(_norm(c) for c in r)]
    if not rows:
        return [], []

    # 找表头行（前 5 行）
    header_idx, comp_col, cont_col = -1, 0, -1
    for i, r in enumerate(rows[:5]):
        c = _pick_column(r, _COMPANY_HINTS)
        if c >= 0:
            header_idx, comp_col = i, c
            cont_col = _pick_column(r, _CONTACT_HINTS)
            break

    companies, contacts = [], []
    start = header_idx + 1 if header_idx >= 0 else 0
    for r in rows[start:]:
        name = _norm(r[comp_col]) if comp_col < len(r) else ""
        if not name or name in ("公司名称", "公司", "企业名称"):
            continue
        # 跳过明显的表头残留
        if header_idx < 0 and any(k == name for k in _COMPANY_HINTS):
            continue
        companies.append(name)
        contact = ""
        if 0 <= cont_col < len(r):
            contact = _norm(r[cont_col])
        contacts.append(contact)
    return companies, contacts


def _style_header(ws, ncol: int) -> None:
    fill = PatternFill("solid", fgColor="1F6FEB")
    font = Font(color="FFFFFF", bold=True, size=11)
    for c in range(1, ncol + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.freeze_panes = "A2"


def _autosize(ws) -> None:
    for col in ws.columns:
        letter = get_column_letter(col[0].column)
        width = 10
        for cell in col:
            v = str(cell.value or "")
            # 中文按 2 个宽度估算
            w = sum(2 if ord(ch) > 127 else 1 for ch in v)
            width = max(width, min(w + 2, 60))
        ws.column_dimensions[letter].width = width


def write_results(path: str, results: List[CompanyResult], cfg: Dict) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "汇总结果"
    ws.append(EXPORT_HEADERS)
    for r in results:
        ws.append(r.as_row())
    _style_header(ws, len(EXPORT_HEADERS))
    _autosize(ws)

    if cfg.get("export_all_candidates", True):
        ws2 = wb.create_sheet("全部候选明细")
        h2 = ["公司名称", "号码", "原始写法", "号码类型", "归属地", "运营商",
              "来源", "来源中公司名", "公司名匹配度", "联系人候选", "上下文", "链接"]
        ws2.append(h2)
        for r in results:
            for d in candidate_detail(r.hits):
                ws2.append([r.company] + [d[k] for k in h2[1:]])
        _style_header(ws2, len(h2))
        _autosize(ws2)
        for row in ws2.iter_rows(min_row=2):
            row[-1].alignment = Alignment(wrap_text=False)

    wb.save(path)


def write_template(path: str) -> None:
    """生成一份导入模板。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "企业名单"
    ws.append(["公司名称", "负责人(选填)"])
    ws.append(["深圳市腾讯计算机系统有限公司", ""])
    ws.append(["北京字节跳动科技有限公司", ""])
    _style_header(ws, 2)
    _autosize(ws)
    wb.save(path)

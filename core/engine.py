# -*- coding: utf-8 -*-
"""抓取编排引擎：并发调度各数据源、汇总结果、支持中断。"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, Dict, List, Optional

from . import verify
from .models import CompanyResult, PhoneHit
from .sources import get_enabled_sources
from .utils import new_session, polite_sleep

LogFn = Callable[[str], None]
ResultFn = Callable[[CompanyResult], None]
ProgressFn = Callable[[int, int], None]


class Engine:
    def __init__(
        self,
        cfg: Dict,
        on_log: Optional[LogFn] = None,
        on_result: Optional[ResultFn] = None,
        on_progress: Optional[ProgressFn] = None,
    ):
        self.cfg = cfg
        self.on_log = on_log or (lambda m: None)
        self.on_result = on_result or (lambda r: None)
        self.on_progress = on_progress or (lambda d, t: None)
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._done = 0

    def stop(self) -> None:
        self._stop.set()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    # ------------------------------------------------------------------
    def query_one(self, company: str, row_index: int = 0) -> CompanyResult:
        """查询单家公司（供引擎内部与命令行测试复用）。"""
        session = new_session()
        hits: List[PhoneHit] = []
        for src in get_enabled_sources(self.cfg):
            if self._stop.is_set():
                break
            try:
                found = src.query(company, self.cfg, session)
                if found:
                    hits.extend(found)
                    self.on_log(f"  [{src.name}] 命中 {len(found)} 条")
            except Exception as e:  # 单个源失败不影响整体
                self.on_log(f"  [{src.name}] 出错：{type(e).__name__}: {e}")
            polite_sleep(int(self.cfg.get("delay_ms", 800)))
        return verify.aggregate(row_index, company, hits,
                                prefer_mobile=bool(self.cfg.get("prefer_mobile", True)))

    # ------------------------------------------------------------------
    def run(self, companies: List[str]) -> List[CompanyResult]:
        total = len(companies)
        results: List[Optional[CompanyResult]] = [None] * total
        self._done = 0
        self._stop.clear()

        srcs = get_enabled_sources(self.cfg)
        if not srcs:
            self.on_log("⚠️ 没有可用的数据源（未勾选或未配置 Key），请检查设置。")
        else:
            self.on_log(f"启用数据源：{ '、'.join(s.name for s in srcs) }")

        workers = max(1, int(self.cfg.get("concurrency", 4)))
        self.on_log(f"开始抓取，共 {total} 家，并发 {workers}")

        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {
                ex.submit(self.query_one, c, i): i
                for i, c in enumerate(companies)
            }
            for fut in as_completed(futs):
                idx = futs[fut]
                if self._stop.is_set():
                    # 中断后仍收集已完成的结果
                    if fut.done() and not fut.cancelled():
                        try:
                            results[idx] = fut.result(timeout=0)
                        except Exception:
                            pass
                    continue
                try:
                    r = fut.result()
                except Exception as e:
                    r = CompanyResult(row_index=idx, company=companies[idx],
                                      status="错误", note=f"{type(e).__name__}: {e}")
                results[idx] = r
                with self._lock:
                    self._done += 1
                    self.on_result(r)
                    self.on_progress(self._done, total)

        # 未完成的补空结果
        for i, r in enumerate(results):
            if r is None:
                results[i] = CompanyResult(row_index=i, company=companies[i], status="已取消")
        self.on_log("已停止。" if self._stop.is_set() else "抓取完成。")
        return [r for r in results if r is not None]

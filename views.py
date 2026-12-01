# -*- coding: utf-8 -*-
"""企业联系电话获取与验证工具 · 平台插件（B 自定义页面形态）。

对齐平台硬约束：
  · 同进程运行，不开端口 / 不做独立服务；core/ 是纯业务逻辑，不含 GUI。
  · 不开后台线程常驻：抓取是长耗时网络任务，改由前端拆成「逐家同步请求」，
    每次 api/query 只查一家公司、跑完即退，天然落在单次 timeout 内。
  · 不往插件目录写运行数据：**用户设置（含 API Key）按登录账号存平台 MySQL**，
    一人一行、互不可见（见 store.py）；结果存进程内存，名单只写系统临时目录用完即删，
    导出的 Excel 走内存字节流。
  · 依赖仅 requests / openpyxl / pymysql（平台白名单内）；lxml 已换成标准库解析器。
"""
from __future__ import annotations

import io
import os
import tempfile
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Tuple

from flask import Blueprint, jsonify, make_response, render_template, request, send_file

import store
from auth import current_user, login_required

from core import excel_io, verify
from core import config as cfgmod
from core.models import CompanyResult
from core.sources import get_enabled_sources
from core.utils import new_session, polite_sleep

bp = Blueprint("phone", __name__, url_prefix="/p/phone",
               template_folder="templates")

# 单家公司总耗时上限（秒），防止平台网关把整次请求掐断
_QUERY_DEADLINE = 45.0
_MAX_SESSIONS = 20
_MAX_COMPANIES = 200

# 运行期结果缓存（内存，不落盘）。热重启会丢，页面刷新重跑即可。
_CACHE_LOCK = threading.Lock()
_CACHE: Dict[str, Dict[str, Any]] = {}

BOOL_KEYS = ("enable_amap", "enable_baidu_map", "enable_website", "enable_search",
             "enable_biz_platform", "prefer_mobile", "mobile_focus", "deep_fetch",
             "dedup_landline_area", "export_all_candidates")
NUM_KEYS = ("concurrency", "delay_ms", "timeout", "max_search_pages", "deep_pages")
SECRET_KEYS = ("amap_key", "baidu_key", "biz_cookie")
ENV_SECRET = {"AMAP_KEY": "amap_key", "BAIDU_AK": "baidu_key",
              "PHONE_BIZ_COOKIE": "biz_cookie"}


# ---------------------------------------------------------------------------
# 用户 / 配置
# ---------------------------------------------------------------------------
def _uid() -> int:
    try:
        u = current_user() or {}
        return int(u.get("id") or 0)
    except Exception:  # noqa: BLE001
        return 0


def _server_cfg() -> Dict[str, Any]:
    """服务端默认配置：DEFAULTS + 环境变量，绝不读/写插件目录里的 config.json。"""
    cfg = dict(cfgmod.DEFAULTS)
    for env, key in ENV_SECRET.items():
        v = os.environ.get(env, "").strip()
        if v:
            cfg[key] = v
    return cfg


def _mine(uid: int) -> Dict[str, Any]:
    """当前登录用户自己保存的那一份（别人的读不到）。"""
    return store.load(uid) or {}


def _public_cfg(uid: int) -> Dict[str, Any]:
    """拼出返回给页面的配置。

    · 非敏感项：服务端默认 ← 本人保存的覆盖
    · 敏感项：本人保存的明文回传（只有本人拿得到）；管理员用环境变量统一配的
      不回传明文，只告诉前端「已由服务端配置，留空即用」
    """
    base = _server_cfg()
    mine = _mine(uid)
    cfg = dict(base)

    for k in BOOL_KEYS:
        if k in mine:
            cfg[k] = bool(mine[k])
    for k in NUM_KEYS:
        if k in mine:
            try:
                cfg[k] = int(mine[k])
            except (TypeError, ValueError):
                pass
    if isinstance(mine.get("search_engines"), list):
        engs = [str(x) for x in mine["search_engines"] if str(x) in ("baidu", "bing", "so")]
        if engs:
            cfg["search_engines"] = engs

    src: Dict[str, str] = {}
    for k in SECRET_KEYS:
        own = str(mine.get(k) or "").strip()
        if own:
            cfg[k] = own
            src[k] = "user"                       # 本人填的：明文回传
        elif str(base.get(k) or "").strip():
            src[k] = "env"                        # 管理员统一配的：不回传
        else:
            src[k] = ""

    out = {k: v for k, v in cfg.items() if k not in SECRET_KEYS}
    for k in SECRET_KEYS:
        out[k] = cfg[k] if src[k] == "user" else ""
    out["_src"] = src
    out["_has_amap"] = bool(cfg.get("amap_key"))
    out["_has_baidu"] = bool(cfg.get("baidu_key"))
    out["_has_cookie"] = bool(cfg.get("biz_cookie"))
    meta = store.load_meta(uid)
    out["_saved"] = bool(mine)
    out["_saved_at"] = meta.get("saved_at", "")
    return out


def _merge_cfg(data: Any, uid: int = 0) -> Dict[str, Any]:
    """抓取时真正生效的配置。

    Key 一律以**服务端存的那份**为准，不看前端传了什么 —— 前端只传开关和参数，
    这样 Key 不会出现在每次抓取的请求体里，别人也没法拿别人的 Key 用。
    """
    cfg = _server_cfg()
    mine = _mine(uid)
    if isinstance(mine, dict):
        for k in BOOL_KEYS:
            if k in mine:
                cfg[k] = bool(mine[k])
        for k in NUM_KEYS:
            if k in mine:
                try:
                    cfg[k] = int(mine[k])
                except (TypeError, ValueError):
                    pass
        if isinstance(mine.get("search_engines"), list):
            engs = [str(x) for x in mine["search_engines"] if str(x) in ("baidu", "bing", "so")]
            if engs:
                cfg["search_engines"] = engs
        for k in SECRET_KEYS:
            v = str(mine.get(k) or "").strip()
            if v:
                cfg[k] = v

    if not isinstance(data, dict):
        data = {}
    # 本次请求的临时覆盖（只认开关 / 数字 / 引擎，Key 不认）
    for k in BOOL_KEYS:
        if k in data:
            cfg[k] = bool(data[k])
    for k in NUM_KEYS:
        if k in data:
            try:
                cfg[k] = max(0, min(60000, int(data[k])))
            except (TypeError, ValueError):
                pass
    if isinstance(data.get("search_engines"), list):
        engs = [str(x) for x in data["search_engines"] if str(x) in ("baidu", "bing", "so")]
        cfg["search_engines"] = engs or ["baidu", "bing", "so"]

    # 兼容旧页面（浏览器缓存的老 JS 会把 Key 塞进请求体）：
    # 本人还没存过时，允许这一次临时用，但不落库、不影响别人。
    if not isinstance(mine, dict) or not any(str(mine.get(k) or "").strip() for k in SECRET_KEYS):
        for k in SECRET_KEYS:
            v = str(data.get(k) or "").strip()
            if v and set(v) != {"●"} and "****" not in v and not str(cfg.get(k) or "").strip():
                cfg[k] = v

    # 平台同进程保护：单请求内串行、缩短单次网络等待、限制深挖规模
    cfg["concurrency"] = 1
    cfg["timeout"] = min(int(cfg.get("timeout", 12)), 15)
    cfg["delay_ms"] = min(int(cfg.get("delay_ms", 800)), 1500)
    cfg["max_search_pages"] = min(int(cfg.get("max_search_pages", 1)), 2)
    cfg["deep_pages"] = min(int(cfg.get("deep_pages", 2)), 2)
    return cfg


def _release_db() -> None:
    """查完配置立刻把数据库连接还回池。

    一次抓取最长 45 秒，如果一直攥着连接，几个人同时用就把平台 20 条连接占满了。
    """
    try:
        import auth
        auth._core().release_db()
    except Exception:  # noqa: BLE001
        pass


def _row(r: CompanyResult) -> list:
    """与桌面版 12 列结果表对应（去掉首列序号，由前端补）。"""
    mob = (r.mobile_phones or "").split("；")
    return [
        r.status, r.company, r.best_contact or "", r.best_phone or "",
        mob[0].split("(")[0] if mob else "", r.phone_kind or "", r.area or "",
        r.verdict or "", r.confidence or "", r.source_count, r.note or "",
    ]


def _query_one(company: str, cfg: Dict[str, Any], deadline: float
               ) -> Tuple[CompanyResult, List[str]]:
    """串行跑一遍数据源查单家公司；带总时限，超时保留已拿到的结果。"""
    session = new_session()
    hits = []
    logs: List[str] = []
    srcs = get_enabled_sources(cfg)
    if not srcs:
        logs.append("没有可用数据源（未勾选或地图源缺 Key）")
    for src in srcs:
        if time.monotonic() >= deadline:
            logs.append("已达单家时限，跳过剩余数据源")
            break
        try:
            found = src.query(company, cfg, session)
            if found:
                hits.extend(found)
                logs.append("[%s] 命中 %d 条" % (src.name, len(found)))
        except Exception as e:  # 单源失败不影响其它源
            logs.append("[%s] 出错：%s: %s" % (src.name, type(e).__name__, e))
        polite_sleep(int(cfg.get("delay_ms", 800)))
    res = verify.aggregate(0, company, hits,
                           prefer_mobile=bool(cfg.get("prefer_mobile", True)))
    return res, logs


def _touch(sid: str, cfg: Dict[str, Any]) -> Dict[str, Any]:
    with _CACHE_LOCK:
        e = _CACHE.get(sid)
        if e is None:
            e = {"user": _uid(), "cfg": cfg, "results": {}, "ts": time.time()}
            _CACHE[sid] = e
        e["ts"] = time.time()
        if len(_CACHE) > _MAX_SESSIONS:
            for k, _ in sorted(_CACHE.items(), key=lambda kv: kv[1]["ts"])[:-_MAX_SESSIONS]:
                _CACHE.pop(k, None)
        return e


# ---------------------------------------------------------------------------
# 页面
# ---------------------------------------------------------------------------
@bp.route("/")
@login_required
def index():
    u = current_user()
    cfg = _public_cfg(_uid())
    return render_template("phone_index.html", user=u, cfg=cfg,
                           key_state=cfg.get("_src", {}),
                           title="企业联系电话获取与验证工具")


# ---------------------------------------------------------------------------
# 接口（前端用相对路径 fetch('api/xxx')，同源自动带登录态）
# ---------------------------------------------------------------------------
@bp.get("/api/config")
@login_required
def api_config():
    """当前账号自己的设置（含本人填的 Key），别人的看不到。"""
    uid = _uid()
    resp = make_response(jsonify(_public_cfg(uid)))
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    resp.headers["Pragma"] = "no-cache"
    return resp


@bp.post("/api/config")
@login_required
def api_config_save():
    """保存到「当前登录账号」名下：换电脑/换浏览器登录同一个账号也能接着用。

    请求体：{"cfg": {...}, "clear": ["amap_key"]}
      · cfg 里 Key 留空 = 保持原值不动（页面上的空输入框不代表要删）
      · 要真删某个 Key，把它放进 clear 数组
    """
    uid = _uid()
    if uid <= 0:
        return jsonify({"ok": False, "error": "未识别到登录用户"}), 401

    data = request.get_json(force=True, silent=True) or {}
    cfg_in = data.get("cfg") if isinstance(data.get("cfg"), dict) else data
    clear = data.get("clear") or []
    if not isinstance(clear, list):
        clear = []

    new = dict(_mine(uid))
    for k in BOOL_KEYS:
        if k in cfg_in:
            new[k] = bool(cfg_in[k])
    for k in NUM_KEYS:
        if k in cfg_in:
            try:
                new[k] = max(0, min(60000, int(cfg_in[k])))
            except (TypeError, ValueError):
                pass
    if isinstance(cfg_in.get("search_engines"), list):
        engs = [str(x) for x in cfg_in["search_engines"] if str(x) in ("baidu", "bing", "so")]
        new["search_engines"] = engs or ["baidu", "bing", "so"]

    for k in SECRET_KEYS:
        if k in clear:
            new[k] = ""
            continue
        v = str(cfg_in.get(k) or "").strip()
        # 空 / "●●●●" / "****abcd" 这类掩码都视为「不改」，避免把掩码存成真 Key
        if v and set(v) != {"●"} and "****" not in v:
            new[k] = v

    ok = store.save(uid, new)
    out = _public_cfg(uid)
    out["ok"] = ok
    if not ok:
        out["error"] = "保存失败：数据库暂时不可用，请稍后重试"
    resp = make_response(jsonify(out))
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.post("/api/config/reset")
@login_required
def api_config_reset():
    """清除本账号保存的全部设置（含 Key），回到服务端默认。别人不受影响。"""
    uid = _uid()
    ok = store.clear(uid)
    out = _public_cfg(uid)
    out["ok"] = ok
    if not ok:
        out["error"] = "清除失败：数据库暂时不可用，请稍后重试"
    return jsonify(out)


@bp.post("/api/preview")
@login_required
def api_preview():
    """名单上传或粘贴 → 公司名列表。上传文件只落系统临时目录，用完即删。"""
    names: List[str] = []
    f = request.files.get("file")
    if f and f.filename:
        ext = os.path.splitext(os.path.basename(f.filename))[1].lower() or ".xlsx"
        fd, path = tempfile.mkstemp(prefix="phone_list_", suffix=ext)
        os.close(fd)
        try:
            f.save(path)
            names, _ = excel_io.read_companies(path)
        except Exception as e:
            return jsonify({"error": "%s: %s" % (type(e).__name__, e)}), 400
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
    else:
        data = request.get_json(force=True, silent=True) or {}
        text = str(data.get("text") or "")
        for line in text.splitlines():
            line = line.strip().replace("，", ",")
            if line:
                names.append(line.split(",")[0].strip())
    names = [n for n in names if n][:_MAX_COMPANIES]
    return jsonify({"count": len(names), "companies": names})


@bp.post("/api/query")
@login_required
def api_query():
    """只查一家公司，跑完即返回。前端逐家调用，不需要后台线程。"""
    data = request.get_json(force=True, silent=True) or {}
    company = str(data.get("company") or "").strip()
    sid = str(data.get("sid") or "").strip()
    if not company:
        return jsonify({"error": "公司名为空"}), 400
    if not sid:
        return jsonify({"error": "缺少会话标识"}), 400
    try:
        index = int(data.get("index") or 0)
    except (TypeError, ValueError):
        index = 0

    uid = _uid()
    cfg = _merge_cfg(data.get("cfg"), uid)
    e = _touch(sid, cfg)
    if e["user"] != uid:
        return jsonify({"error": "会话不属于当前用户"}), 403
    _release_db()          # 配置已取到，别让这条长连接占着平台连接池

    t0 = time.monotonic()
    try:
        res, logs = _query_one(company, cfg, t0 + _QUERY_DEADLINE)
    except Exception as ex:  # 兜底，保证前端不会卡住
        res = CompanyResult(row_index=index, company=company, status="错误",
                            note="%s: %s" % (type(ex).__name__, ex))
        logs = ["查询异常：%s: %s" % (type(ex).__name__, ex)]

    with _CACHE_LOCK:
        if len(e["results"]) < _MAX_COMPANIES:
            e["results"][index] = res
    return jsonify({
        "index": index,
        "row": _row(res),
        "logs": logs,
        "elapsed": round(time.monotonic() - t0, 1),
    })


@bp.get("/api/export")
@login_required
def api_export():
    """导出汇总 Excel（含全部候选明细），走内存字节流，不写插件目录。"""
    sid = str(request.args.get("sid") or "").strip()
    uid = _uid()
    with _CACHE_LOCK:
        e = _CACHE.get(sid)
        if not e or e["user"] != uid:
            return jsonify({"error": "结果已失效（服务重启或超时），请重新抓取"}), 404
        results = [e["results"][i] for i in sorted(e["results"])]
        cfg = dict(e["cfg"])
    if not results:
        return jsonify({"error": "还没有可导出的结果"}), 400
    bio = io.BytesIO()
    excel_io.write_results(bio, results, cfg)
    bio.seek(0)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    return send_file(
        bio, as_attachment=True, download_name="企业电话汇总_%s.xlsx" % ts,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@bp.get("/api/template")
@login_required
def api_template():
    bio = io.BytesIO()
    excel_io.write_template(bio)
    bio.seek(0)
    return send_file(
        bio, as_attachment=True, download_name="企业名单模板.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

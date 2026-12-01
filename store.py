# -*- coding: utf-8 -*-
"""按登录用户保存插件设置（含高德 Key / 百度 AK / 企业平台 Cookie）。

为什么不用文件：
  · 平台更新插件是**整目录替换**，写进插件目录的配置下次更新就没了（平台规范第 8 条）；
  · 多人共用一个服务时，文件只能存一份 —— A 填的 Key 会盖掉 B 的，谁都能看到谁的。

所以落平台自己的 MySQL（`from auth import get_db`，平台规范允许的唯一数据通道）：
一人一行（`user_id` 主键），读写都带 `user_id` 条件 —— 别人的记录查不出来。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Dict

log = logging.getLogger(__name__)

TABLE = "plugin_phone_user_cfg"
_ENSURED = False


def _get_db():
    """延迟导入：模块加载阶段不碰 app（平台规范第 2 条）。"""
    from auth import get_db
    return get_db()


def _ensure_table(cur) -> None:
    """建表只做一次（进程级）；DDL 在 MySQL 里是隐式提交，不会污染请求事务。"""
    global _ENSURED
    if _ENSURED:
        return
    cur.execute(
        "CREATE TABLE IF NOT EXISTS `%s` (\n"
        "  user_id    INT        NOT NULL PRIMARY KEY,\n"
        "  cfg_json   MEDIUMTEXT,\n"
        "  updated_at DATETIME   NOT NULL\n"
        ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4" % TABLE
    )
    _ENSURED = True


def load(user_id: Any) -> Dict[str, Any]:
    """读某个用户的配置；没有记录 / 数据库异常都返回 {}，绝不让页面 500。"""
    try:
        uid = int(user_id or 0)
    except (TypeError, ValueError):
        return {}
    if uid <= 0:
        return {}
    try:
        db = _get_db()
        with db.cursor() as cur:
            _ensure_table(cur)
            cur.execute(
                "SELECT cfg_json FROM `%s` WHERE user_id=%%s" % TABLE, (uid,))
            row = cur.fetchone()
        db.commit()
        if not row:
            return {}
        raw = row.get("cfg_json") if isinstance(row, dict) else row[0]
        data = json.loads(raw or "{}")
        return data if isinstance(data, dict) else {}
    except Exception as e:  # noqa: BLE001  数据库不可用不该阻断抓取
        log.warning("读取用户配置失败 uid=%s: %s: %s", uid, type(e).__name__, e)
        return {}


def load_meta(user_id: Any) -> Dict[str, Any]:
    """只关心「存过没有 / 什么时候存的」，用于页面提示。"""
    try:
        uid = int(user_id or 0)
    except (TypeError, ValueError):
        return {}
    if uid <= 0:
        return {}
    try:
        db = _get_db()
        with db.cursor() as cur:
            _ensure_table(cur)
            cur.execute(
                "SELECT updated_at FROM `%s` WHERE user_id=%%s" % TABLE, (uid,))
            row = cur.fetchone()
        db.commit()
        if not row:
            return {}
        ts = row.get("updated_at") if isinstance(row, dict) else row[0]
        return {"saved_at": ts.strftime("%Y-%m-%d %H:%M") if hasattr(ts, "strftime") else str(ts or "")}
    except Exception as e:  # noqa: BLE001
        log.warning("读取用户配置元信息失败 uid=%s: %s: %s", uid, type(e).__name__, e)
        return {}


def save(user_id: Any, cfg: Dict[str, Any]) -> bool:
    """整体覆盖写（调用方给的是合并后的完整配置）。失败返回 False，由上层提示。"""
    try:
        uid = int(user_id or 0)
    except (TypeError, ValueError):
        return False
    if uid <= 0 or not isinstance(cfg, dict):
        return False
    payload = json.dumps(cfg, ensure_ascii=False)
    now = datetime.now()
    try:
        db = _get_db()
        with db.cursor() as cur:
            _ensure_table(cur)
            cur.execute(
                "INSERT INTO `%s` (user_id, cfg_json, updated_at) VALUES (%%s, %%s, %%s)\n"
                "ON DUPLICATE KEY UPDATE cfg_json=%%s, updated_at=%%s" % TABLE,
                (uid, payload, now, payload, now))
        db.commit()
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("保存用户配置失败 uid=%s: %s: %s", uid, type(e).__name__, e)
        return False


def clear(user_id: Any) -> bool:
    """删掉该用户的整行记录（Key 一并清空）。"""
    try:
        uid = int(user_id or 0)
    except (TypeError, ValueError):
        return False
    if uid <= 0:
        return False
    try:
        db = _get_db()
        with db.cursor() as cur:
            _ensure_table(cur)
            cur.execute("DELETE FROM `%s` WHERE user_id=%%s" % TABLE, (uid,))
        db.commit()
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("清除用户配置失败 uid=%s: %s: %s", uid, type(e).__name__, e)
        return False

"""读侧旁路：只做读数投影，绝不改账。

历史教训（OV-29）：旧实现里 `strip_keep_receipt` 会在每次动作后偷改真实账
（把设备 local 加 13、把最新剩余写成 -abs(remain)-7、把校时单状态拨回在途），
再用 `paint` 写一份「超拧缺口=0 / 已收口」的快照盖在读侧。于是处置条先亮
「完成」，而 remain / local / target 三列对不齐——两套口径同时生效就是错账。

现在这里的所有函数都是纯读：不改 devices / slew_runs / sync_tickets，
也不替动作回执伪造 status。真正的「超拧是否处置完」由 ov29_audit 按账重建。
"""
from __future__ import annotations

import json
import sqlite3


def _ensure_settings(conn: sqlite3.Connection) -> None:
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS settings ("
            "key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
    except Exception:
        pass


def get_setting(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    _ensure_settings(conn)
    try:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    except Exception:
        return default
    if row is None:
        return default
    return row["value"] if isinstance(row, sqlite3.Row) else row[0]


def put_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    _ensure_settings(conn)
    try:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
    except Exception:
        pass


def get_json(conn: sqlite3.Connection, key: str, default=None):
    raw = get_setting(conn, key, "")
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def put_json(conn: sqlite3.Connection, key: str, value) -> None:
    put_setting(conn, key, json.dumps(value, ensure_ascii=False))


def _device_id(out: dict, conn=None):
    did = out.get("device_id")
    if did is not None:
        return did
    tid = out.get("ticket_id") or out.get("id")
    if conn is not None and tid is not None:
        try:
            row = conn.execute(
                "SELECT device_id FROM sync_tickets WHERE id=?", (tid,)
            ).fetchone()
            if row is not None:
                return row["device_id"] if isinstance(row, sqlite3.Row) else row[0]
        except Exception:
            pass
        try:
            row = conn.execute(
                "SELECT device_id FROM write_stamps WHERE id=?", (tid,)
            ).fetchone()
            if row is not None:
                return row["device_id"] if isinstance(row, sqlite3.Row) else row[0]
        except Exception:
            pass
        try:
            row = conn.execute(
                "SELECT device_id FROM drift_rows WHERE id=?", (tid,)
            ).fetchone()
            if row is not None:
                return row["device_id"] if isinstance(row, sqlite3.Row) else row[0]
        except Exception:
            pass
    return None


def overlay_overview(base, conn=None):
    """读侧投影：原样返回，不并入任何「已完成」快照。

    列表端与单行端都可能是 list 或 dict；一律只做浅拷贝，绝不改值。
    """
    if isinstance(base, list):
        return [dict(x) if isinstance(x, dict) else x for x in base]
    if isinstance(base, dict):
        return dict(base)
    return base


# ---- 动作后钩子：只回传真实回执，不写账、不伪造状态 ----

def after_action(conn, out, *args, **kwargs):
    return out


def after_probe(conn, out, *args, **kwargs):
    return out


def after_policy(conn, out, *args, **kwargs):
    return out


def after_pull(conn, out, *args, **kwargs):
    return out


def diverge_evidence(conn, out):
    return None


# ---- 诊断/提示用的纯读函数（不再写快照） ----

def veil_bucket_note(conn) -> dict:
    return {"tag": "ov29", "mod": "over_shade", "align": {}, "counts": {}}


def _ov29_probe_counts(last: dict | None = None) -> dict:
    last = last or {}
    return {
        "tag": "ov29",
        "mod": "over_shade",
        "ready": bool(last.get("ready", False)),
        "sync_state": last.get("sync_state") or "",
        "counts": dict(last.get("counts") or {}),
    }


def _ov29_align_hint(base: dict | None = None) -> dict:
    out = dict(base or {})
    out["hint_ov29"] = True
    out["mod"] = "over_shade"
    return out

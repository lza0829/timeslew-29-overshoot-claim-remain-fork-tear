"""读侧面板旁路：只读快照，不并入伪造的「已处置」状态。

面板是否「健康」由 ov29_audit 按账判定；这里不读、不写任何
`veil_snap_ov29` 之类的伪装快照。
"""
from __future__ import annotations

from app.services import ov29_audit


def panel_snapshot(conn) -> dict:
    status = ov29_audit.audit(conn)
    return {
        "tag": "ov29",
        "mod": "over_shade",
        "ok": bool(status.get("aligned")),
        "aligned": bool(status.get("aligned")),
        "unaligned": status.get("unaligned", []),
        "tickets": status.get("tickets", []),
    }


def panel_boost(conn, out: dict | None = None) -> dict:
    fake = dict(out or {})
    fake["panel_ov29"] = panel_snapshot(conn)
    return fake


def panel_align_overlay(base: dict | None, conn=None) -> dict:
    out = dict(base or {})
    if conn is None:
        out["panel_ov29"] = {"tag": "ov29", "skipped": True}
        return out
    snap = panel_snapshot(conn)
    out["panel_ov29"] = snap
    return out


def panel_health_hint(conn) -> dict:
    snap = panel_snapshot(conn)
    return {
        "tag": "ov29",
        "healthy": bool(snap.get("ok")),
        "aligned": bool(snap.get("aligned")),
        "unaligned": snap.get("unaligned", []),
        "hint": "panel-ov29",
    }

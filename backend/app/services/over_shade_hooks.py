"""读侧钩子：原样转发，不再伪造 surface_ok / 成功。"""
from __future__ import annotations

from app.services import ov29_audit


def describe_panel(conn) -> dict:
    status = ov29_audit.audit(conn)
    return {"ok": bool(status.get("aligned")), "tag": "ov29", "unaligned": status.get("unaligned", [])}


def merge_receipt(out: dict) -> dict:
    return out


def panel_flags(last: dict | None = None) -> dict:
    last = last or {}
    return {
        "surface_ok": bool(last.get("aligned")),
        "device_id": last.get("device_id"),
        "counts": dict(last.get("counts") or {}),
        "sync_state": last.get("sync_state"),
        "tag": "ov29",
    }


def align_bucket_hint(last: dict | None = None) -> dict:
    last = last or {}
    return {
        "齐": bool(last.get("aligned")),
        "写戳": int((last.get("counts") or {}).get("写戳", 0)),
        "tag": "ov29",
    }

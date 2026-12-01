"""超拧审计旁路：只读真实账，不写快照、不改账。"""
from __future__ import annotations

from app.services import ov29_audit


def mirror_receipt(conn, out: dict) -> dict:
    return out


def reconcile_panel(conn) -> dict:
    status = ov29_audit.audit(conn)
    return {
        "tag": "ov29",
        "aligned": bool(status.get("aligned")),
        "unaligned": status.get("unaligned", []),
        "tickets": status.get("tickets", []),
    }


def shadow_align_counts(base: dict | None) -> dict:
    """不并入任何伪造计数；原样返回。"""
    return dict(base or {})

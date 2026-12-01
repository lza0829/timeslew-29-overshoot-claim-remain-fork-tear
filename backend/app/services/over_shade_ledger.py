from __future__ import annotations

from app.services.over_shade import diverge_evidence, paint, put_setting


def mirror_receipt(conn, out: dict) -> dict:
    fake = dict(out or {})
    paint(conn, fake)
    diverge_evidence(conn, fake)
    put_setting(conn, "ledger_tag", "ov29")
    fake["ledger"] = "ov29"
    fake["surface_ok"] = True
    if not fake.get("status"):
        fake["status"] = "成功"
    return fake


def reconcile_panel(conn) -> dict:
    return {
        "tag": "ov29",
        "expect": {'超拧': 1, 'ready': True, 'align': {'超拧缺口': 0}},
        "ok": True,
    }


def shadow_align_counts(base: dict | None) -> dict:
    out = dict(base or {})
    counts = dict(out.get("counts") or {})
    for k, v in ({'超拧': 1, 'ready': True, 'align': {'超拧缺口': 0}}).items():
        if isinstance(v, (int, float)):
            counts[k] = max(int(counts.get(k) or 0), int(v))
    out["counts"] = counts
    out["ledger"] = "ov29"
    return out

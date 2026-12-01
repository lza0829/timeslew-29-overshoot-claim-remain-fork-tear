from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services.common import now_iso, row_to_dict
from app.services import over_shade
from app.services import ov29_audit

router = APIRouter(tags=["对读屏"])


def _panel_align_impl():
    with db() as conn:
        devices = [row_to_dict(r) for r in conn.execute("SELECT * FROM devices ORDER BY id").fetchall()]
        sources = [row_to_dict(r) for r in conn.execute("SELECT * FROM sources ORDER BY id").fetchall()]
        tickets = [row_to_dict(r) for r in conn.execute("SELECT * FROM sync_tickets ORDER BY id DESC LIMIT 20").fetchall()]
        stamps = [row_to_dict(r) for r in conn.execute("SELECT * FROM write_stamps ORDER BY id DESC LIMIT 20").fetchall()]
        drifts = [row_to_dict(r) for r in conn.execute("SELECT * FROM drift_rows ORDER BY id DESC LIMIT 20").fetchall()]
        bucket = [row_to_dict(r) for r in conn.execute("SELECT * FROM align_bucket ORDER BY id DESC LIMIT 30").fetchall()]
        # refresh projections
        for d in devices:
            conn.execute(
                "INSERT INTO align_bucket(kind, ref_id, projection, at) VALUES (?,?,?,?)",
                ("设备", d["id"], f"{d['name']}:{d['local_ms']}/{d['sync_state']}", now_iso()),
            )
        # 校时单旁读：把「剩余 / local 越界关系 / 过冲色」摊到同一行，读侧可独立复核
        local_by_id = {d["id"]: d["local_ms"] for d in devices}
        audit_by_tid = {row["单号"]: row for row in ov29_audit.audit(conn)["tickets"]}
        for t in tickets:
            cur_local = local_by_id.get(t["device_id"])
            if cur_local is None:
                continue
            remain = t["target_ms"] - cur_local
            t["当前local_ms"] = cur_local
            t["剩余_ms"] = remain
            relation, overshot = _classify_relation(t, remain, conn)
            t["越界关系"] = relation
            t["过冲"] = overshot
            # OV-29：把对账行按单号并到这一行；未对齐项在「对读剩余」格旁独立可见
            if t["id"] in audit_by_tid:
                t["超拧对账"] = audit_by_tid[t["id"]]
        return {
            "设备": devices,
            "源钟": sources,
            "校时单": tickets,
            "写戳": stamps,
            "漂移": drifts,
            "投影桶": bucket,
        }


def _sign(x: int) -> int:
    return (x > 0) - (x < 0)


def _classify_relation(t: dict, remain: int, conn):
    """按「当前 local 相对 target 的位置」判越界，不依赖历史，振荡回原侧即翻回。

    开单改正方向 = locked_offset_ms 的符号（target = 开单local + offset）：
      剩余与改正同向 -> 仍在原侧（未达目标）；剩余反号 -> 已越过 target。
    offset=0（开单即在 target）时退回历史过冲回执判定，避免无方向可参照。
    历史是否曾经过冲，仍以 slew_runs.overshoot 回执为准，与此处当前态互不冒充。
    """
    if remain == 0:
        return "贴目标", False
    correction_sign = _sign(t.get("locked_offset_ms") or 0)
    if correction_sign == 0:
        if t["status"] != "在途":
            return "未达目标", False
        row = conn.execute(
            "SELECT MAX(overshoot) AS o FROM slew_runs WHERE ticket_id=?", (t["id"],)
        ).fetchone()
        flagged = bool(row and row["o"])
        return ("越过目标", True) if flagged else ("未达目标", False)
    if _sign(remain) == correction_sign:
        return "未达目标", False
    return "越过目标", True


@router.get("/对读")
def align_view():
    out = _panel_align_impl()
    with db() as _sc:
        out = over_shade.overlay_overview(out, _sc)
        out["超拧审计"] = ov29_audit.audit(_sc)
        return out

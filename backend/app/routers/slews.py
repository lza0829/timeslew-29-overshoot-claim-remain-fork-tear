from __future__ import annotations
import os
from app.services import over_shade

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StrictInt
from app.db import db
from app.services.common import now_iso, row_to_dict
from app.services.slew_policy import PRODUCTION_POLICY, plan_slew

router = APIRouter(tags=["拧表轨"])


class SlewTick(BaseModel):
    # StrictInt：JSON 的 true/false 不允许被宽松当成 1/0，防 bool 绕过正整数校验
    apply_ms: StrictInt = 500


class SlewFault(RuntimeError):
    """模拟拧步清算中途失败：抛出后整个事务回滚，local 与剩余必须回到申请前。"""


def _panel_slews_list_impl():
    with db() as conn:
        return [row_to_dict(r) for r in conn.execute("SELECT * FROM slew_runs ORDER BY id DESC").fetchall()]


@router.get("/拧表口径")
def slew_policy_view():
    """把生产口径与分叉词表摊给读侧，便于对拍与审计同屏对齐。"""
    from app.services.slew_policy import BRANCH_ARRIVE, BRANCH_IDLE, BRANCH_NORMAL, BRANCH_OVERSHOOT

    return {
        "口径": PRODUCTION_POLICY,
        "说明": "apply_ms 大于剩余差时允许 local 越过 target，剩余明确反号，不假装仍为原符号",
        "分支词表": [BRANCH_NORMAL, BRANCH_ARRIVE, BRANCH_OVERSHOOT, BRANCH_IDLE],
    }


def _panel_slew_impl(ticket_id: int, body: SlewTick):
    # 入段先钉申请量：非正申请直接拒，不许进任何分支改 local
    if not isinstance(body.apply_ms, int) or isinstance(body.apply_ms, bool) or body.apply_ms <= 0:
        raise HTTPException(400, "apply_ms 必须为正整数")
    with db() as conn:
        t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not t:
            raise HTTPException(404, "校时单不存在")
        if t["status"] != "在途":
            raise HTTPException(409, "校时单不在途")
        if t["mode"] != "缓变":
            # 步进单误走过冲逻辑：拒且不得改 local（plan_slew 根本不会被调用）
            raise HTTPException(409, "本单不是缓变模式，拒绝走拧表轨")
        rules = conn.execute("SELECT * FROM clock_rules WHERE id=1").fetchone()
        d = conn.execute("SELECT * FROM devices WHERE id=?", (t["device_id"],)).fetchone()

        before_local = d["local_ms"]
        # 纯函数分叉 + 越界断言；断言失败会冒泡成 500 且事务回滚，绝不留半截账
        plan = plan_slew(before_local, t["target_ms"], body.apply_ms, PRODUCTION_POLICY)

        conn.execute("UPDATE devices SET local_ms=? WHERE id=?", (plan.new_local, d["id"]))

        # 故障注入：设备钟已写、回执未落 -> 模拟清算中途失败，必须整体回滚
        if os.environ.get("TIMESLEW_SLEW_FAIL_AFTER_WRITE") == "1":
            raise SlewFault("注入：拧步清算中途失败（设备钟已写，回执未落）")

        cur = conn.execute(
            """
            INSERT INTO slew_runs
                (ticket_id, rate_ppm, remain_ms, apply_ms, delta_ms, branch, overshoot, local_after_ms, at, result)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (
                ticket_id,
                rules["slew_rate_ppm"],
                plan.new_remain,
                plan.apply_ms,
                plan.delta_ms,
                plan.branch,
                1 if plan.overshoot else 0,
                plan.new_local,
                now_iso(),
                plan.branch,
            ),
        )
        conn.execute(
            "INSERT INTO align_bucket(kind, ref_id, projection, at) VALUES (?,?,?,?)",
            (
                "拧表",
                ticket_id,
                (
                    f"{plan.branch}/申请{plan.apply_ms}/回执delta{plan.delta_ms}/"
                    f"local{before_local}->{plan.new_local}/剩余{plan.new_remain}/"
                    f"越界={plan.relation}"
                ),
                now_iso(),
            ),
        )
        return row_to_dict(conn.execute("SELECT * FROM slew_runs WHERE id=?", (cur.lastrowid,)).fetchone())

@router.post("/拧表/{ticket_id}")
def run_slew(ticket_id: int, body: SlewTick):
    out = _panel_slew_impl(ticket_id, body)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return over_shade.after_action(_sc, out)

@router.get("/拧表")
def list_slews():
    out = _panel_slews_list_impl()
    with db() as _sc:
        return over_shade.overlay_overview(out, _sc)


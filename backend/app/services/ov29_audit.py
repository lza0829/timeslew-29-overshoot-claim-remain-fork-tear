"""OV-29 对账：按真实账重建「超拧是否已处置」，不读任何伪装快照。

铁律：
  * 处置条（可宣称超拧已处置完成）只有在「remain / local / target 三列对得齐」
    且「没有未结超拧回执」时才可为真。
  * 三列对不齐时，超拧处置条不得独自算完成；未对齐项必须写在对应回执行旁边。
  * 剩余符号（尤其负剩余）若与 target-local 反号，单独标为「负剩余回跳」，
    可脱离处置条独立核对。
  * 每条拧表回执自带 local_after_ms，故「回执剩余 == target - 本步拧后local」
    可逐条独立核对，不随设备后来被别的单拧动而误报。
  * 本模块只读：不写 devices / slew_runs / sync_tickets / settings。
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict

OV29 = "OV-29"


def _sign(x: int) -> int:
    return (x > 0) - (x < 0)


def _int(value):
    return int(value) if value is not None else None


def audit_ticket(conn: sqlite3.Connection, t, rows=None) -> dict:
    """单张校时单的对账行：逐条回执自证 + 当前态 + 超拧事件。"""
    tid = t["id"]
    if rows is None:
        rows = conn.execute(
            "SELECT * FROM slew_runs WHERE ticket_id=? ORDER BY id", (tid,)
        ).fetchall()
    rows = list(rows)
    device = conn.execute(
        "SELECT * FROM devices WHERE id=?", (t["device_id"],)
    ).fetchone()
    local = _int(device["local_ms"]) if device is not None else None
    target = _int(t["target_ms"])
    expected = (target - local) if (local is not None and target is not None) else None

    # 收口单的权威 local 是收口那一刻的快照，不是设备现在的读数（收口后可能被别的单拧走）。
    closed_local = _int(t["closed_local_ms"]) if "closed_local_ms" in t.keys() else None
    if t["status"] != "在途" and closed_local is not None and target is not None:
        expected = target - closed_local

    latest = rows[-1] if rows else None
    receipt_remain = _int(latest["remain_ms"]) if latest is not None else None
    receipt_local = _int(latest["local_after_ms"]) if latest is not None else None
    receipt_id = _int(latest["id"]) if latest is not None else None

    unaligned: list[dict] = []

    # ① 回执自证：回执剩余必须等于 target - 本步拧后 local（不依赖当前设备态）
    if latest is not None and receipt_local is not None and target is not None:
        if receipt_remain != target - receipt_local:
            unaligned.append(
                {
                    "code": OV29,
                    "说明": "回执剩余与 target-本步拧后local 对不上",
                    "单号": tid,
                    "设备": t["device_id"],
                    "回执id": receipt_id,
                    "回执剩余_ms": receipt_remain,
                    "回执local_ms": receipt_local,
                    "target_ms": target,
                }
            )

    # ② 当前态对读：在途单看设备现 local，收口单看收口快照 local。
    #    若最新回执的「那一步剩余」与「权威 local 推得的剩余」对不上，
    #    必须作为未对齐项露出，处置条不得因历史回执自洽就重新挂成「已处置」。
    if latest is not None and expected is not None and receipt_remain != expected:
        unaligned.append(
            {
                "code": OV29,
                "说明": "remain 回执与 target-权威local 对不上",
                "单号": tid,
                "设备": t["device_id"],
                "回执id": receipt_id,
                "回执剩余_ms": receipt_remain,
                "回执local_ms": receipt_local,
                "现剩余_ms": expected,
                "local_ms": closed_local if t["status"] != "在途" and closed_local is not None else local,
                "target_ms": target,
            }
        )

    # ③ 负剩余回跳：最新回执剩余与现剩余同 local 下反号，独立核对
    jump = None
    if (
        unaligned
        and receipt_remain not in (None, 0)
        and expected not in (None, 0)
        and _sign(receipt_remain) != _sign(expected)
    ):
        jump = {
            "code": OV29,
            "说明": "剩余符号在两次对读之间跳回（超出过冲口径允许的单一越界关系）",
            "单号": tid,
            "设备": t["device_id"],
            "回执id": receipt_id,
            "回执剩余_ms": receipt_remain,
            "现剩余_ms": expected,
            "local_ms": local,
            "target_ms": target,
            "负剩余回跳": bool(receipt_remain < 0),
        }

    # 超拧事件：逐条列出，各带自身 local/剩余，可独立核对
    events: list[dict] = []
    for r in rows:
        if int(r["overshoot"] or 0) != 1:
            continue
        ev = {
            "回执id": _int(r["id"]),
            "at": r["at"],
            "申请_ms": _int(r["apply_ms"]),
            "回执delta_ms": _int(r["delta_ms"]),
            "回执剩余_ms": _int(r["remain_ms"]),
            "回执local_ms": _int(r["local_after_ms"]),
            "target_ms": target,
            "分支": r["branch"],
            "是当前最新回执": bool(receipt_id is not None and r["id"] == receipt_id),
        }
        if ev["回执local_ms"] is not None and target is not None:
            ev["对得齐"] = ev["回执剩余_ms"] == target - ev["回执local_ms"]
        else:
            ev["对得齐"] = None
        if ev["是当前最新回执"] and unaligned:
            ev["未对齐"] = unaligned[0]
        events.append(ev)

    has_overshoot = bool(events)
    # 「超拧未结」= 权威 local 仍停在 target 过冲一侧（真·尚未处置）。
    # 已收口单按收口快照判越界侧，不因收口动作自动结清；历史事件仍逐条保留。
    auth_local = closed_local if t["status"] != "在途" and closed_local is not None else local
    auth_remain = (target - auth_local) if (auth_local is not None and target is not None) else None
    past_target = False
    if auth_remain not in (None, 0):
        if _sign(int(t["locked_offset_ms"] or 0)) != 0:
            past_target = _sign(auth_remain) != _sign(int(t["locked_offset_ms"] or 0))
        elif latest is not None:
            past_target = int(latest["overshoot"] or 0) == 1
    overshoot_open = bool(has_overshoot and past_target)

    aligned = not unaligned
    can_claim = bool(has_overshoot and aligned and not overshoot_open)
    if not has_overshoot:
        reason = "本单无超拧事件，处置条不适用"
    elif can_claim:
        reason = "remain/local/target 对得齐，且 local 已不在过冲侧"
    elif not aligned:
        reason = "remain 与 local/target 对不齐，处置条不得独自算完成"
    else:
        reason = "local 仍停在过冲侧，超拧尚未处置"

    correction_sign = _sign(int(t["locked_offset_ms"] or 0))
    relation = "—"
    if expected is not None:
        if expected == 0:
            relation = "贴目标"
        elif correction_sign == 0:
            relation = "越过目标" if past_target else "未达目标"
        else:
            relation = "未达目标" if _sign(expected) == correction_sign else "越过目标"

    return {
        "单号": tid,
        "设备": t["device_id"],
        "模式": t["mode"],
        "状态": t["status"],
        "target_ms": target,
        "local_ms": local,
        "回执id": receipt_id,
        "回执local_ms": receipt_local,
        "回执剩余_ms": receipt_remain,
        "现剩余_ms": expected,
        "越界关系": relation,
        "对齐": aligned,
        "未对齐项": unaligned,
        "负剩余回跳": jump,
        "有超拧": has_overshoot,
        "超拧事件": events,
        "超拧未结": overshoot_open,
        "处置条": {"适用": has_overshoot, "可宣称完成": can_claim, "理由": reason},
    }


def _relevant(t, rows) -> bool:
    # 有拧表回执的单才有对账意义；无回执的在途单也列出以显示「尚未处置」
    return bool(rows) or t["status"] == "在途"


def audit(conn: sqlite3.Connection) -> dict:
    """全量对账：所有相关校时单 + 汇总处置条。"""
    tickets = conn.execute("SELECT * FROM sync_tickets ORDER BY id").fetchall()
    by_tid: dict[int, list] = defaultdict(list)
    for r in conn.execute("SELECT * FROM slew_runs ORDER BY id").fetchall():
        by_tid[r["ticket_id"]].append(r)

    per = [
        audit_ticket(conn, t, by_tid.get(t["id"], []))
        for t in tickets
        if _relevant(t, by_tid.get(t["id"], []))
    ]
    unaligned = [item for p in per for item in p["未对齐项"]]
    jumps = [p["负剩余回跳"] for p in per if p["负剩余回跳"]]
    open_overshoot = [
        {
            "单号": p["单号"],
            "设备": p["设备"],
            "回执剩余_ms": p["回执剩余_ms"],
            "现剩余_ms": p["现剩余_ms"],
            "local_ms": p["local_ms"],
            "target_ms": p["target_ms"],
        }
        for p in per
        if p["超拧未结"]
    ]
    bars = [p for p in per if p["处置条"]["适用"]]
    can_claim = bool(bars) and all(p["处置条"]["可宣称完成"] for p in bars)
    if not bars:
        reason = "无任何单含超拧事件，处置条不适用"
    elif can_claim:
        reason = "含超拧的单全部 remain/local/target 对得齐，且无未结超拧"
    elif unaligned:
        reason = "存在 OV-29 未对齐项，处置条不得宣称超拧已处置完成"
    else:
        reason = "仍有 local 停在过冲侧的超拧单，尚未处置"

    return {
        "tag": "ov29",
        "code": OV29,
        "aligned": not unaligned,
        "未对齐项": unaligned,
        "负剩余回跳": jumps,
        "超拧未结": open_overshoot,
        "处置条": {"可宣称完成": can_claim, "理由": reason},
        "tickets": per,
    }


def ticket_view(conn: sqlite3.Connection, ticket_id: int) -> dict | None:
    t = conn.execute("SELECT * FROM sync_tickets WHERE id=?", (ticket_id,)).fetchone()
    if t is None:
        return None
    rows = conn.execute(
        "SELECT * FROM slew_runs WHERE ticket_id=? ORDER BY id", (ticket_id,)
    ).fetchall()
    return audit_ticket(conn, t, rows)

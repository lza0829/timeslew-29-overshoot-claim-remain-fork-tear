"""超剩余截断/过冲对照 + local 越界断言对拍。

同一「apply 大于剩余」夹具下：
  截断口径: local 必须停在 target、回执 delta 须等于剩余、剩余归零
  过冲口径: local 必须大于(越过) target、剩余不得假装仍为正(须反号)
两侧读数相反；刚好等于剩余时两口径都只许走到目标臂。

运行: /tmp/timeslew-venv/bin/python -I tests/01_超剩余截断过冲对照.py
"""
from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import Checker  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services.slew_policy import (  # noqa: E402
    BRANCH_ARRIVE,
    BRANCH_IDLE,
    BRANCH_NORMAL,
    BRANCH_OVERSHOOT,
    POLICY_CLAMP,
    POLICY_OVERSHOOT,
    plan_slew,
)


def main() -> bool:
    c = Checker("01 超剩余 截断/过冲 对照与越界断言")
    T = 1_000_000  # target

    # 夹具 A：local 慢 300（remain=+300），apply=500 > 300
    local, apply = T - 300, 500
    clamp = plan_slew(local, T, apply, POLICY_CLAMP)
    over = plan_slew(local, T, apply, POLICY_OVERSHOOT)

    # --- 截断口径唯一越界关系：停 target ---
    c.eq(clamp.branch, BRANCH_ARRIVE, "截断 分支")
    c.eq(clamp.delta_ms, 300, "截断 回执 delta 须等于剩余(带符号 300)")
    c.eq(clamp.new_local, T, "截断 local 必须停在 target")
    c.eq(clamp.new_remain, 0, "截断 剩余必须归零")
    c.eq(clamp.overshoot, False, "截断 不得标过冲")
    c.eq(clamp.relation, "贴目标", "截断 越界关系")

    # --- 过冲口径唯一越界关系：越过 target ---
    c.eq(over.branch, BRANCH_OVERSHOOT, "过冲 分支")
    c.eq(over.delta_ms, 500, "过冲 回执 delta 须等于申请量 500")
    c.eq(over.new_local, T + 200, "过冲 local 必须越过 target(=T+200)")
    c.ok(over.new_local > T, "过冲 local 必须大于 target")
    c.eq(over.new_remain, -200, "过冲 剩余须反号为 -200，不得假装仍为正")
    c.ok(over.new_remain < 0, "过冲 剩余不得为正/零")
    c.eq(over.overshoot, True, "过冲 必须标过冲")
    c.eq(over.relation, "越过目标", "过冲 越界关系")

    # --- 两侧读数相反（硬钉） ---
    c.ok(clamp.new_local != over.new_local, "两侧 local 读数必须相反(停 T vs T+200)")
    c.ok(clamp.new_remain == 0 and over.new_remain < 0, "两侧剩余口径必须相反(截断=0 vs 过冲为负)")
    c.ok(clamp.overshoot != over.overshoot, "两侧过冲色必须相反")

    # 夹具 B：local 快 300（remain=-300），apply=500 -> 负方向过冲
    local_b = T + 300
    clamp_b = plan_slew(local_b, T, 500, POLICY_CLAMP)
    over_b = plan_slew(local_b, T, 500, POLICY_OVERSHOOT)
    c.eq(clamp_b.new_local, T, "负向截断 local 停 target")
    c.eq(clamp_b.delta_ms, -300, "负向截断 delta=剩余(-300)")
    c.eq(over_b.new_local, T - 200, "负向过冲 local 越过 target(=T-200)")
    c.ok(over_b.new_local < T, "负向过冲 local 必须小于 target")
    c.eq(over_b.new_remain, 200, "负向过冲 剩余反号为 +200")
    c.eq(over_b.branch, BRANCH_OVERSHOOT, "负向过冲分支")

    # 夹具 C：刚好等于剩余 -> 两口径都只许走到目标臂，绝不误进过冲臂
    eq = plan_slew(T - 300, T, 300, POLICY_OVERSHOOT)
    eq_clamp = plan_slew(T - 300, T, 300, POLICY_CLAMP)
    c.eq(eq.branch, BRANCH_ARRIVE, "等于剩余(过冲口径) 必须走到目标臂")
    c.eq(eq.overshoot, False, "等于剩余 不得标过冲")
    c.eq(eq.new_local, T, "等于剩余 local 停 target")
    c.eq(eq.new_remain, 0, "等于剩余 剩余归零")
    c.eq(eq_clamp.branch, BRANCH_ARRIVE, "等于剩余(截断口径) 同样到目标臂")
    c.eq(eq.delta_ms, eq_clamp.delta_ms, "等于剩余 两口径 delta 一致(=300)")

    # 夹具 D：未打平（apply<剩余）-> 两口径一致，拧动臂
    norm = plan_slew(T - 500, T, 200, POLICY_OVERSHOOT)
    c.eq(norm.branch, BRANCH_NORMAL, "未打平 走拧动臂")
    c.eq(norm.new_local, T - 300, "未打平 local 推进 200")
    c.eq(norm.new_remain, 300, "未打平 剩余仍为正 300")
    c.eq(norm.overshoot, False, "未打平 不得过冲")

    # 夹具 E：已在 target 空拧 -> 零 delta、不改 local
    idle = plan_slew(T, T, 500, POLICY_OVERSHOOT)
    c.eq(idle.branch, BRANCH_IDLE, "已到目标 空拧分支")
    c.eq(idle.delta_ms, 0, "空拧 delta=0")
    c.eq(idle.new_local, T, "空拧 local 不动")

    # 夹具 F：非法申请量拒绝（在纯函数层）
    for bad in (0, -1, -500):
        try:
            plan_slew(T - 300, T, bad)
            c.ok(False, f"apply_ms={bad} 必须拒绝")
        except ValueError:
            c.ok(True, f"apply_ms={bad} 被拒")

    return c.report()


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)

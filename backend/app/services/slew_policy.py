"""拧表口径的单一事实源。

生产口径（POLICY = 过冲）：
    apply_ms 的绝对值大于剩余差的绝对值时，允许 local 越过 target，
    剩余随之变号（明确为负/正），不得假装剩余仍是原来的符号或零。
    对照口径（截断）只在验收脚本里实现，见 tests/对拍模型.py。

边界铁律（两侧读数相反，且各自只许一种越界关系）：
    过冲口径: overshoot=True  -> local 与 target 越过，remain 带反号，local != target
    截断口径: overshoot=False -> local 必须停在 target，remain == 0
    刚好等于剩余: 两种口径都走「到目标」臂，绝不允许误进过冲臂
"""
from __future__ import annotations

from dataclasses import dataclass

# 生产只钉一种：允许 local 越过 target。落库形态由路由侧决定。
POLICY_OVERSHOOT = "过冲"
POLICY_CLAMP = "截断"
PRODUCTION_POLICY = POLICY_OVERSHOOT

# 分支名（落库 / 色皮 / 审计共用同一套词）
BRANCH_NORMAL = "拧动推进"   # 未越过 target
BRANCH_ARRIVE = "到目标"     # 恰好把剩余打平
BRANCH_OVERSHOOT = "过冲"    # 越过 target（仅过冲口径可达）
BRANCH_IDLE = "已到目标空拧"  # 申请前剩余即为 0，无 delta


@dataclass(frozen=True)
class SlewPlan:
    apply_ms: int          # 申请量（恒为正，方向由剩余符号决定）
    signed_apply: int      # 带方向的申请量
    delta_ms: int          # 回执实际 delta
    new_local: int         # 拧后本地钟
    new_remain: int        # 拧后剩余 = target - new_local
    branch: str            # 上面四个 BRANCH_* 之一
    overshoot: bool        # 是否越过 target
    relation: str          # local 相对 target 的越界关系，只许一种口径

    def check_invariants(self, before_local: int, target: int) -> "SlewPlan":
        """硬钉断言：过冲臂选错即 local 关系错账，直接抛 AssertionError。"""
        # 算术恒等式：回执 delta + 拧前 local == 拧后 local
        assert self.new_local == before_local + self.delta_ms, "delta 与 local 对不上"
        # 剩余恒等式：new_remain == target - new_local
        assert self.new_remain == target - self.new_local, "剩余与 local/target 对不上"
        if self.branch == BRANCH_OVERSHOOT:
            # 过冲口径唯一允许的越界关系：local 越过 target，剩余反号且非零
            assert self.overshoot is True
            assert self.new_local != target
            assert _sign(self.new_remain) == -_sign(target - before_local), "过冲后剩余未反号"
            assert self.relation == "越过目标"
        elif self.branch == BRANCH_ARRIVE:
            assert self.overshoot is False
            assert self.new_local == target, "到目标臂 local 必须停在 target"
            assert self.new_remain == 0, "到目标臂剩余必须归零"
            assert self.relation == "贴目标"
        elif self.branch == BRANCH_NORMAL:
            assert self.overshoot is False
            assert _sign(self.new_remain) == _sign(target - before_local), "拧动臂剩余符号不得改变"
            assert self.relation == "未达目标"
        else:  # BRANCH_IDLE
            assert self.delta_ms == 0 and self.new_local == before_local == target
            assert self.new_remain == 0
            assert self.relation == "贴目标"
        return self


def _sign(x: int) -> int:
    return (x > 0) - (x < 0)


def plan_slew(before_local: int, target: int, apply_ms: int, policy: str = PRODUCTION_POLICY) -> SlewPlan:
    """纯函数：给定拧前 local / target / 申请量，算出唯一的拧表结果。

    不碰数据库、不碰 HTTP，方便对拍脚本与后端共用同一份分叉判断。
    """
    if not isinstance(apply_ms, int) or isinstance(apply_ms, bool):
        raise TypeError("apply_ms 必须是整数")
    if apply_ms <= 0:
        raise ValueError("apply_ms 必须为正")
    if policy not in (POLICY_OVERSHOOT, POLICY_CLAMP):
        raise ValueError("口径只能是 过冲 或 截断")

    remain = target - before_local
    if remain == 0:
        return SlewPlan(apply_ms, 0, 0, before_local, 0, BRANCH_IDLE, False, "贴目标").check_invariants(
            before_local, target
        )

    direction = _sign(remain)
    signed_apply = direction * apply_ms
    if abs(apply_ms) < abs(remain):
        # 未打平：两侧口径一致，都只推进
        new_local = before_local + signed_apply
        return SlewPlan(
            apply_ms, signed_apply, signed_apply, new_local,
            target - new_local, BRANCH_NORMAL, False, "未达目标",
        ).check_invariants(before_local, target)

    if abs(apply_ms) == abs(remain):
        # 刚好等于剩余：只许走到目标臂，绝不可误进过冲臂
        new_local = target
        return SlewPlan(
            apply_ms, signed_apply, signed_apply, new_local,
            0, BRANCH_ARRIVE, False, "贴目标",
        ).check_invariants(before_local, target)

    # apply_ms > 剩余：分叉点，两侧读数相反
    if policy == POLICY_CLAMP:
        # 截断口径：delta 截到剩余，local 停 target，剩余归零，绝不为负
        delta = remain  # 带符号的整段剩余
        new_local = target
        return SlewPlan(
            apply_ms, signed_apply, delta, new_local,
            0, BRANCH_ARRIVE, False, "贴目标",
        ).check_invariants(before_local, target)

    # 过冲口径（生产）：delta 就是申请量，local 越过 target，剩余反号
    new_local = before_local + signed_apply
    new_remain = target - new_local
    return SlewPlan(
        apply_ms, signed_apply, signed_apply, new_local,
        new_remain, BRANCH_OVERSHOOT, True, "越过目标",
    ).check_invariants(before_local, target)

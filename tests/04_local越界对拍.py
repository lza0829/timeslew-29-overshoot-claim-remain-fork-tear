"""local 是否越界对拍脚本：纯模型逐步预测 vs 真实 API 实际读数。

每一步都用 plan_slew(过冲口径) 预测下一步 local/剩余/分支，再打真实接口，
然后把 设备local、回执delta、对读剩余/过冲色 三处与预测逐项对齐。
任何一处越界关系与模型不符即失败——过冲臂选错就是 local 关系错账。

运行: /tmp/timeslew-venv/bin/python -I tests/04_local越界对拍.py
"""
from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import ApiHarness, Checker, run  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services.slew_policy import PRODUCTION_POLICY, plan_slew  # noqa: E402


async def main() -> bool:
    c = Checker("04 local 是否越界对拍（纯模型 vs 真实接口 vs 对读屏）")
    async with ApiHarness() as h:
        # 源2 offset=40，剩余 +40 起步
        t = await h.open_ticket(device_id=1, source_id=2, mode="缓变")
        tid, target = t["id"], t["target_ms"]
        model_local = (await h.device(1))["local_ms"]
        correction_sign = 1 if target - model_local > 0 else (-1 if target - model_local < 0 else 0)
        c.eq(target - model_local, 40, "夹具: 起始剩余 +40")

        # 一串混合步：小拧 -> 超剩余过冲 -> 反向打平 -> 空拧 -> 再反向过冲
        applies = [10, 50, 60, 200]
        for i, apply_ms in enumerate(applies):
            plan = plan_slew(model_local, target, apply_ms, PRODUCTION_POLICY)
            r = await h.slew(tid, apply_ms)
            c.eq(r.status_code, 200, f"步{i} apply={apply_ms} HTTP 200")
            rec = r.json()
            live_local = (await h.device(1))["local_ms"]
            view = await h.align()
            trow = next(x for x in view["校时单"] if x["id"] == tid)

            # 模型 vs 回执（回执记的是「这一步」的历史事件，含过冲臂）
            c.eq(rec["delta_ms"], plan.delta_ms, f"步{i} 回执delta=模型delta")
            c.eq(rec["remain_ms"], plan.new_remain, f"步{i} 回执剩余=模型剩余")
            c.eq(rec["branch"], plan.branch, f"步{i} 回执分支=模型分支 {plan.branch}")
            c.eq(bool(rec["overshoot"]), plan.overshoot, f"步{i} 回执过冲位=模型")
            # 模型 vs 设备 local
            c.eq(live_local, plan.new_local, f"步{i} 设备local=模型new_local")
            # 模型 vs 对读旁读
            c.eq(trow["剩余_ms"], plan.new_remain, f"步{i} 对读剩余=模型剩余")
            c.eq(trow["当前local_ms"], plan.new_local, f"步{i} 对读local=模型local")

            # 对读过冲色 = 当前位置独立判定（与历史回执解耦：振荡回原侧即翻回未达）
            if plan.new_remain == 0:
                exp_rel, exp_over = "贴目标", False
            elif (1 if plan.new_remain > 0 else -1) == correction_sign:
                exp_rel, exp_over = "未达目标", False
            else:
                exp_rel, exp_over = "越过目标", True
            c.eq(trow["过冲"], exp_over, f"步{i} 对读过冲色=当前位置判定({exp_rel})")
            c.eq(trow["越界关系"], exp_rel, f"步{i} 对读越界关系={exp_rel}")

            # 越界关系唯一口径硬钉（针对确实处于过冲臂的步）
            if plan.overshoot:
                c.ok(live_local != target, f"步{i} 过冲步 local 不在 target 上")
                c.ok(plan.new_remain * (target - model_local) < 0, f"步{i} 过冲剩余已反号")

            model_local = plan.new_local

        # 终态三方对齐总检
        final_local = (await h.device(1))["local_ms"]
        final_view = next(x for x in (await h.align())["校时单"] if x["id"] == tid)
        c.eq(final_view["当前local_ms"], final_local, "终态 对读local==设备local")
        c.eq(final_view["剩余_ms"], target - final_local, "终态 对读剩余==target-local")
        c.eq(final_view["target_ms"], target, "终态 目标未被污染")

        # ---- 振荡回原侧：对读色按当前位置翻回，历史回执仍保留过冲事件 ----
        # 新单：源2 offset=+40，改正方向为正；先大拧过冲到 target 另一侧
        t2 = await h.open_ticket(device_id=2, source_id=2, mode="缓变")
        tid2, tgt2 = t2["id"], t2["target_ms"]
        ro = await h.slew(tid2, 100)  # 剩余+40，apply100 过冲 -> local=target+60，remain=-60
        c.eq(ro.json()["overshoot"], 1, "振荡夹具: 首步确为过冲回执")
        v_over = next(x for x in (await h.align())["校时单"] if x["id"] == tid2)
        c.eq(v_over["过冲"], True, "过冲当下 对读色=越过目标")
        c.eq(v_over["越界关系"], "越过目标", "过冲当下 越界关系")
        # 反向拧 90：当前 remain=-60，apply90>60 再越 target 回到原侧，新 remain=+30
        r_back = await h.slew(tid2, 90)
        c.eq(r_back.json()["overshoot"], 1, "回原侧这步本身也是过冲事件(回执仍记)")
        v_back = next(x for x in (await h.align())["校时单"] if x["id"] == tid2)
        c.eq(v_back["剩余_ms"], 30, "回原侧后 剩余=+30（与改正方向同向）")
        c.eq(v_back["过冲"], False, "回到原侧(未达target) 对读色必须翻回，不残留红")
        c.eq(v_back["越界关系"], "未达目标", "回原侧 越界关系=未达目标")
        # 历史回执里仍有两条 overshoot=1，审计不丢
        hist = [x for x in (await h.call("GET", "/拧表")).json() if x["ticket_id"] == tid2]
        c.eq(sum(1 for x in hist if x["overshoot"] == 1), 2, "历史过冲回执仍保留 2 条")

    return c.report()


if __name__ == "__main__":
    raise SystemExit(0 if run(main()) else 1)

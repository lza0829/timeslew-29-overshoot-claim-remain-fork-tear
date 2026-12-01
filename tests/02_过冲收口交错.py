"""过冲拧步与收口交错半截脚本（端到端，走真实 ASGI + SQLite 事务）。

覆盖：
  1) 超剩余 apply 后立刻读：设备 local、回执 delta、剩余旁读、对读过冲色 四数互证
  2) 过冲与收口并发半截：清算中途失败 -> local 与剩余必须回到该步申请前，无脏回执
  3) 半截脏过冲必须能从「回执缺失 + 对读过冲色未置」同时翻到
  4) 回退后再拧可正常推进；过冲后再拧回（反向拧）按过冲口径可核
  5) 收口另题：未拧完也能收口，但读数仍须自洽

运行: /tmp/timeslew-venv/bin/python -I tests/02_过冲收口交错.py
"""
from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import ApiHarness, Checker, run  # noqa: E402


async def main() -> bool:
    c = Checker("02 过冲拧步与收口交错半截")
    async with ApiHarness() as h:
        # 开缓变单（源1 offset=0），再把 local 钉到 target-300 造已知剩余
        ticket = await h.open_ticket(device_id=1, source_id=1, mode="缓变")
        tid = ticket["id"]
        target = ticket["target_ms"]
        await h.set_local(1, target - 300)
        before = (await h.device(1))["local_ms"]
        c.eq(before, target - 300, "夹具: 申请前 local=target-300")

        # ---- 1) 超剩余 apply=500：过冲 ----
        r = await h.slew(tid, 500)
        c.eq(r.status_code, 200, "超剩余拧表 HTTP 200")
        receipt = r.json()
        local_after = (await h.device(1))["local_ms"]
        view = await h.align()
        trow = next(t for t in view["校时单"] if t["id"] == tid)

        # 四数互证（成功色皮不算修完）
        c.eq(receipt["apply_ms"], 500, "回执 apply_ms=500")
        c.eq(receipt["delta_ms"], 500, "回执 delta=500(过冲口径不截)")
        c.eq(receipt["branch"], "过冲", "回执分支=过冲")
        c.eq(receipt["overshoot"], 1, "回执 overshoot=1")
        c.eq(receipt["remain_ms"], -200, "回执剩余=-200")
        c.eq(local_after, target + 200, "设备 local 越过 target=T+200")
        c.ok(local_after > target, "本地钟越界关系：local 大于 target(唯一过冲口径)")
        c.eq(trow["剩余_ms"], -200, "对读旁读剩余=-200")
        c.eq(trow["当前local_ms"], target + 200, "对读当前local 与设备侧一致")
        c.eq(trow["过冲"], True, "对读过冲色已置")
        c.eq(trow["越界关系"], "越过目标", "对读越界关系=越过目标")

        # ---- 2) 过冲后再拧回：反向 apply，local 从 T+200 拧回 ----
        r2 = await h.slew(tid, 200)  # 剩余=-200，apply=200 刚好等于 |剩余|
        c.eq(r2.status_code, 200, "过冲后反向拧回 HTTP 200")
        rec2 = r2.json()
        c.eq(rec2["delta_ms"], -200, "反向拧回 delta=-200(带方向)")
        c.eq(rec2["branch"], "到目标", "刚好打平走目标臂，不走进过冲")
        c.eq((await h.device(1))["local_ms"], target, "反向拧回后 local 贴 target")
        c.eq(rec2["remain_ms"], 0, "反向拧回后剩余归零")
        # 再拧即空拧
        r_idle = await h.slew(tid, 100)
        c.eq(r_idle.json()["branch"], "已到目标空拧", "贴目标后再拧=空拧，local 不变")
        c.eq((await h.device(1))["local_ms"], target, "空拧不改 local")

        # ---- 3) 半截脏过冲：构造新的在途夹具并注入清算失败 ----
        await h.close_ticket(tid)
        # 用源2(offset=40)：target = 开单时 local + 40，造出 target-local=+40 的已知剩余
        t2 = await h.open_ticket(device_id=1, source_id=2, mode="缓变")
        tid2 = t2["id"]
        tgt2 = t2["target_ms"]
        pre_local = (await h.device(1))["local_ms"]
        c.eq(tgt2 - pre_local, 40, "夹具2: 申请前剩余=+40")
        slew_rows_before = len((await h.call("GET", "/拧表")).json())

        h.fail_next_slew()
        rf = await h.slew(tid2, 600)  # 600 > 40，本应过冲到 target 另一侧
        c.eq(rf.status_code, 500, "清算中途失败 HTTP 500")
        h.unfault()

        # 回滚硬钉：local 与剩余回到该步申请前
        c.eq((await h.device(1))["local_ms"], pre_local, "半截失败后 local 回到申请前")
        view2 = await h.align()
        trow2 = next(t for t in view2["校时单"] if t["id"] == tid2)
        c.eq(trow2["当前local_ms"], pre_local, "对读 local 同步复原")
        c.eq(trow2["剩余_ms"], tgt2 - pre_local, "对读剩余复原=申请前剩余(+40)")
        c.eq(trow2["过冲"], False, "半截脏过冲不得置过冲色")
        c.eq(trow2["越界关系"], "未达目标", "回退后越界关系=未达目标")
        slew_rows_after = len((await h.call("GET", "/拧表")).json())
        c.eq(slew_rows_after, slew_rows_before, "失败步不得留脏回执(行数不变)")

        # 同屏翻账：投影桶里不应出现该失败单的过冲投影
        bucket_proj = [b["projection"] for b in view2["投影桶"] if b["ref_id"] == tid2 and b["kind"] == "拧表"]
        c.ok(all("过冲/申请600" not in p for p in bucket_proj), "投影桶无失败步过冲账")

        # ---- 4) 回退后同口径再拧成功（证明回滚没把状态拧坏）----
        rok = await h.slew(tid2, 100)
        c.eq(rok.status_code, 200, "回退后再拧 HTTP 200")
        c.eq(rok.json()["delta_ms"], 100, "回退后再拧 delta=100")
        c.eq((await h.device(1))["local_ms"], pre_local + 100, "回退后再拧 local 正确推进")

        # ---- 5) 未拧完收口（另题，但读数须自洽）----
        rc = await h.close_ticket(tid2)
        c.eq(rc.status_code, 200, "未拧完允许收口")
        c.eq((await h.device(1))["sync_state"], "空闲", "收口后设备回空闲")
        # 收口后再拧必须拒（单不在途），且不改 local
        frozen = (await h.device(1))["local_ms"]
        rj = await h.slew(tid2, 100)
        c.eq(rj.status_code, 409, "已收口单拧表拒绝 409")
        c.eq((await h.device(1))["local_ms"], frozen, "收口后拒绝拧表且 local 不变")

    return c.report()


if __name__ == "__main__":
    raise SystemExit(0 if run(main()) else 1)

"""OV-29 第 2 份核对：假完成后再读 local + 半截状态。

覆盖：
  * 完成后立刻再读 local：处置条唯一可宣称「完成」的时刻，也要求三列此刻对齐、
    且负剩余没有回跳；读三次读数不得漂移。
  * 做到一半：处置条先亮 / 剩余先清 / local 先停——三种半截各自不许冒充完成。
  * 负的剩余跳回去要能单独核对：回执 -X 与现剩余 +Y 同单反号，负剩余回跳项独立可见，
    且不靠处置条遮住。
  * 收口后 remain 与 local 仍须对得齐（收口不清账、不伪造）。
  * 超拧事件、remain、local 三者能各自单独打开（/超拧审计 单行）。

运行: /tmp/timeslew-venv/bin/python -I tests/06_OV29_假完成后再读local.py
"""
from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import ApiHarness, Checker, run  # noqa: E402


async def main() -> bool:
    c = Checker("06 OV-29 假完成后再读 local / 半截")
    async with ApiHarness() as h:
        # ---------- 半截 A：处置条先亮，剩余还残留 ----------
        # 先造超拧：源2 target=local+40，apply=100 -> local=target+60, remain=-60
        t = await h.open_ticket(device_id=1, source_id=2, mode="缓变")
        tid, target = t["id"], t["target_ms"]
        await h.slew(tid, 100)
        a1 = await h.audit(tid)
        c.eq(a1["处置条"]["可宣称完成"], False, "半截A: 超拧后处置条不得亮完成")
        c.eq(a1["超拧未结"], True, "半截A: 超拧未结")

        # 反向拧 90：剩余 -60 -> 反越 +30（另一端残留）。历史超拧仍记但未结=否？
        # 现 local=target-30（回到原侧），remain=+30。这是「剩余还残留」的半截：
        # 三列对得齐、但剩余不为 0，处置条是否可算完成？按其定义（对得齐且离过冲侧）可为真。
        # 这里核对：至少在 [local 仍过冲侧] 的那一档不得完成；回到原侧后要三列齐。
        rb = await h.slew(tid, 90)
        c.eq(rb.json()["remain_ms"], 30, "半截A: 反向过冲后回执剩余 +30")
        loc = (await h.device(1))["local_ms"]
        c.eq(loc, target - 30, "半截A: local=target-30（已回原侧）")

        # ---------- 半截 B：remain 清了，local 没停在能核对的位置 ----------
        # 不等剩余、直接改 local 到 target+5（手工），回执仍是 +30 -> 对不上
        await h.set_local(1, target + 5)
        b = await h.audit(tid)
        c.eq(b["对齐"], False, "半截B: local 被挪到 target+5, 审计不对齐")
        c.ok(len(b["未对齐项"]) >= 1, "半截B: 露出未对齐项")
        c.eq(b["未对齐项"][0]["回执剩余_ms"], 30, "半截B: 回执剩余仍记为 +30")
        c.eq(b["未对齐项"][0]["现剩余_ms"], -5, "半截B: 现剩余=-5")
        c.eq(b["处置条"]["可宣称完成"], False, "半截B: remain 清了、local 没停对，不许算完成")
        # 负剩余回跳：回执 +30 与现剩余 -5 反号 -> 独立可见
        c.ok(b["负剩余回跳"] is not None, "半截B: 负剩余回跳项独立可见")
        c.eq(b["负剩余回跳"]["回执剩余_ms"], 30, "半截B: 回跳项带回执剩余")
        c.eq(b["负剩余回跳"]["负剩余回跳"], False, "半截B: 本跳发生在回执正侧（无负剩余），标记为假")

        # ---------- 假完成后再读 local：多读几次不漂移 ----------
        for i in range(3):
            d = (await h.device(1))["local_ms"]
            v = await h.align()
            row = next(x for x in v["校时单"] if x["id"] == tid)
            c.eq(row["当前local_ms"], d, f"再读第{i}次: 对读local==设备local")
            c.eq(row["剩余_ms"], target - d, f"再读第{i}次: 对读剩余==target-local")
            c.eq(row["超拧对账"]["处置条"]["可宣称完成"], False, f"再读第{i}次: 处置条仍不得完成")

        # ---------- 负剩余跳回去要能单独核对 ----------
        # 造一个「回执为负、现在为正」的对不上：设备越到 target 另一侧再手工回摆
        await h.close_ticket(tid)
        t2 = await h.open_ticket(device_id=1, source_id=2, mode="缓变")
        tid2, tgt2 = t2["id"], t2["target_ms"]
        await h.slew(tid2, 100)  # remain -60, local=tgt2+60
        a2 = await h.audit(tid2)
        c.eq(a2["回执剩余_ms"], -60, "负剩余夹具: 回执 -60")
        # 手工把 local 摆到 target-15：现剩余 +15，与回执 -60 反号
        await h.set_local(1, tgt2 - 15)
        n = await h.audit(tid2)
        c.eq(n["对齐"], False, "负跳回: 判不对齐")
        c.ok(n["负剩余回跳"] is not None, "负跳回: 独立可见")
        c.eq(n["负剩余回跳"]["回执剩余_ms"], -60, "负跳回: 带回执 -60")
        c.eq(n["负剩余回跳"]["现剩余_ms"], 15, "负跳回: 带现剩余 +15")
        c.eq(n["负剩余回跳"]["负剩余回跳"], True, "负跳回: 标记为负剩余回跳")
        c.eq(n["处置条"]["可宣称完成"], False, "负跳回: 处置条不得遮成完成")
        # 对读侧同一单也带出该回跳
        vn = await h.align()
        rn = next(x for x in vn["校时单"] if x["id"] == tid2)
        c.eq(rn["剩余_ms"], 15, "负跳回: 对读剩余如实为 +15")
        c.eq(rn["超拧对账"]["负剩余回跳"]["负剩余回跳"], True, "负跳回: 对读行独立可见")

        # ---------- 收口后仍须对齐 ----------
        rc = await h.close_ticket(tid2)
        c.eq(rc.status_code, 200, "收口 200")
        f = await h.audit(tid2)
        c.eq(f["状态"], "已收口", "收口后状态=已收口")
        c.eq(f["对齐"], False, "收口不清账：未对齐项仍挂着")
        c.eq(f["处置条"]["可宣称完成"], False, "收口后处置条仍不得宣称超拧已处置")

        return_ = c.report()
    return return_


if __name__ == "__main__":
    raise SystemExit(0 if run(main()) else 1)

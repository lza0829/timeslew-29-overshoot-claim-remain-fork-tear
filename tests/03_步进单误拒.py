"""步进单误拒脚本 + 入段校验 + 等于剩余边界（端到端）。

硬钉：
  - 步进单走拧表轨(过冲逻辑)必须 409 拒，且 local 一个 ms 都不许变
  - 缓变单走拨表轨同样拒
  - apply_ms <= 0 在进任何分支前拒，local 不变、无回执
  - 刚好等于剩余不得误进过冲臂（端到端与纯函数两侧一致）
  - 非在途单 / 不存在单 的拒绝路径

运行: /tmp/timeslew-venv/bin/python -I tests/03_步进单误拒.py
"""
from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import ApiHarness, Checker, run  # noqa: E402


async def main() -> bool:
    c = Checker("03 步进单误走过冲逻辑须拒 + 边界拒绝")
    async with ApiHarness() as h:
        # ---- 1) 步进单误走拧表轨：拒且不改 local ----
        st = await h.open_ticket(device_id=1, source_id=1, mode="步进")
        sid = st["id"]
        local_before = (await h.device(1))["local_ms"]
        rows_before = len((await h.call("GET", "/拧表")).json())

        r = await h.slew(sid, 500)
        c.eq(r.status_code, 409, "步进单走拧表轨必须 409")
        c.eq((await h.device(1))["local_ms"], local_before, "拒走后 local 一个 ms 不变")
        c.eq(len((await h.call("GET", "/拧表")).json()), rows_before, "拒走不留拧表回执")
        view = await h.align()
        trow = next(t for t in view["校时单"] if t["id"] == sid)
        c.eq(trow["过冲"], False, "被拒步进单不得有过冲色")

        # 步进单走拨表轨才是正路，且拨表不受过冲口径影响（一次到 target）
        rs = await h.step(sid)
        c.eq(rs.status_code, 200, "步进单走拨表轨 200")
        c.eq((await h.device(1))["local_ms"], st["target_ms"], "步进一次到 target")

        # ---- 2) 缓变单误走拨表轨：同样拒且不改 local ----
        await h.close_ticket(sid)
        sl = await h.open_ticket(device_id=2, source_id=1, mode="缓变")
        lid = sl["id"]
        local2_before = (await h.device(2))["local_ms"]
        rj = await h.step(lid)
        c.eq(rj.status_code, 409, "缓变单走拨表轨必须 409")
        c.eq((await h.device(2))["local_ms"], local2_before, "缓变单被拒拨表后 local 不变")

        # ---- 3) 非法 apply_ms：进分支前拒 ----
        for bad in (0, -1, -500):
            pre = (await h.device(2))["local_ms"]
            rb = await h.slew(lid, bad)
            c.eq(rb.status_code, 400, f"apply_ms={bad} 必须 400")
            c.eq((await h.device(2))["local_ms"], pre, f"apply_ms={bad} 被拒后 local 不变")
        # 布尔型也必须挡下（True 是 int 的子类，防绕过）：422(pydantic) 或 400(本层) 皆可
        rb = await h.call("POST", f"/拧表/{lid}", {"apply_ms": True})
        c.ok(rb.status_code in (400, 422), f"apply_ms=bool 必须被挡(400/422)，实际 {rb.status_code}")
        c.eq((await h.device(2))["local_ms"], local2_before, "bool 被挡后 local 不变")

        # ---- 4) 刚好等于剩余：端到端不得误进过冲臂 ----
        # 源2 offset=40：target = local+40，剩余 40；apply=40 恰好打平
        await h.close_ticket(lid)
        eqt = await h.open_ticket(device_id=2, source_id=2, mode="缓变")
        eid = eqt["id"]
        etgt = eqt["target_ms"]
        epre = (await h.device(2))["local_ms"]
        c.eq(etgt - epre, 40, "夹具: 剩余恰好 40")
        req = await h.slew(eid, 40)
        c.eq(req.status_code, 200, "等于剩余 拧表 200")
        rec = req.json()
        c.eq(rec["branch"], "到目标", "等于剩余 分支必须是到目标(非过冲)")
        c.eq(rec["overshoot"], 0, "等于剩余 绝不标过冲")
        c.eq(rec["delta_ms"], 40, "等于剩余 delta=40")
        c.eq((await h.device(2))["local_ms"], etgt, "等于剩余 local 精确停 target")
        c.eq(rec["remain_ms"], 0, "等于剩余 剩余归零(不为负)")
        ev = await h.align()
        erow = next(t for t in ev["校时单"] if t["id"] == eid)
        c.eq(erow["过冲"], False, "对读侧 等于剩余不得显过冲色")
        c.eq(erow["越界关系"], "贴目标", "对读侧 越界关系=贴目标")

        # ---- 5) 非在途 / 不存在单拒绝 ----
        await h.close_ticket(eid)
        c.eq((await h.slew(eid, 100)).status_code, 409, "已收口单拧表 409")
        c.eq((await h.slew(99999, 100)).status_code, 404, "不存在单拧表 404")

    return c.report()


if __name__ == "__main__":
    raise SystemExit(0 if run(main()) else 1)

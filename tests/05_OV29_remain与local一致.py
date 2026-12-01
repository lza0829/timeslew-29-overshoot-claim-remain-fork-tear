"""OV-29 第 1 份核对：remain 与 local 是否一致（假完成 / 显示改动不算修好）。

覆盖题目点名的三处「一步超过剩余后的假完成」：
  1) 超剩余一步后：回执 remain、设备 local、target 三列必须对得齐；
     对读剩余必须逐字等于 target-local，不得被处置条遮成 0。
  2) 处置条一出现（超拧事件存在）就把 remain/local/target 并排：
     只要 local 仍在过冲侧，处置条不得宣称「已处置完成」。
  3) 完成后立刻再读 local：反复刷新对读，剩余不得跳回去。
  4) 有人改了 remain（直接改设备 local）：处置条必须重新挂回「未完成」，
     不得因为历史回执自洽就继续宣称已处置。
  5) 只改「显示」不改账不算修好：伪造一个 surface_ok/超拧缺口=0 的 settings
     快照，对读剩余与处置条仍须按真账说话。

运行: /tmp/timeslew-venv/bin/python -I tests/05_OV29_remain与local一致.py
"""
from __future__ import annotations

from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import ApiHarness, Checker, run  # noqa: E402


async def main() -> bool:
    c = Checker("05 OV-29 remain 与 local 是否一致")
    async with ApiHarness() as h:
        # 源2 offset=+40：target = 开单时 local + 40，剩余 +40
        t = await h.open_ticket(device_id=1, source_id=2, mode="缓变")
        tid, target = t["id"], t["target_ms"]
        pre = (await h.device(1))["local_ms"]
        c.eq(target - pre, 40, "夹具: 申请前剩余 +40")

        # ---- 1) 一步超过剩余后的假完成：apply=100 > 40 ----
        r = await h.slew(tid, 100)
        c.eq(r.status_code, 200, "超剩余一步 HTTP 200")
        rec = r.json()
        c.eq(rec["branch"], "过冲", "回执分支=过冲")
        c.eq(rec["remain_ms"], -60, "回执剩余=-60")
        live = (await h.device(1))["local_ms"]
        c.eq(live, target + 60, "设备 local=target+60")
        c.ok(live != target, "超拧后 local 不得停在 target（否则是截断冒充过冲）")

        view = await h.align()
        trow = next(x for x in view["校时单"] if x["id"] == tid)
        c.eq(trow["target_ms"], target, "对读 target 未被污染")
        c.eq(trow["当前local_ms"], live, "对读 local == 设备 local")
        c.eq(trow["剩余_ms"], target - live, "对读剩余 == target-local（三列对得齐）")
        c.eq(trow["剩余_ms"], -60, "对读剩余=-60")

        aud = await h.audit(tid)
        c.eq(aud["对齐"], True, "审计: 三列对齐")
        c.eq(aud["未对齐项"], [], "审计: 无未对齐项")
        c.eq(aud["回执剩余_ms"], target - aud["回执local_ms"], "审计: 回执剩余自证一致")
        c.eq(aud["有超拧"], True, "审计: 记为超拧事件")
        c.eq(aud["超拧未结"], True, "审计: local 仍在过冲侧=未结")
        c.eq(aud["处置条"]["可宣称完成"], False, "处置条: local 在过冲侧时不得宣称完成")

        # ---- 2) 处置条一出现就把三列并排 + 3) 立刻再读 local 不跳回 ----
        for i in range(3):
            v = await h.align()
            row = next(x for x in v["校时单"] if x["id"] == tid)
            c.eq(row["剩余_ms"], row["target_ms"] - row["当前local_ms"], f"第{i}次刷新: 剩余==target-local")
            c.eq(row["当前local_ms"], (await h.device(1))["local_ms"], f"第{i}次刷新: 对读local==设备local")
            c.eq(row["超拧对账"]["处置条"]["可宣称完成"], False, f"第{i}次刷新: 处置条仍不得完成")

        # ---- 4) 有人改了 remain（绕过拧表轨直接改设备 local）：处置条须重新挂回 ----
        # 把 local 拉回 target（伪造「已经对齐」），但账里最新回执仍是 -60
        await h.set_local(1, target)
        aud2 = await h.audit(tid)
        c.eq(aud2["对齐"], False, "改 local 后: 审计判定不对齐")
        c.ok(len(aud2["未对齐项"]) >= 1, "改 local 后: 露出 OV-29 未对齐项")
        c.eq(aud2["未对齐项"][0]["code"], "OV-29", "未对齐项标 OV-29")
        c.eq(aud2["未对齐项"][0]["回执剩余_ms"], -60, "未对齐项带出回执剩余 -60")
        c.eq(aud2["未对齐项"][0]["现剩余_ms"], 0, "未对齐项带回现在剩余 0")
        c.eq(aud2["处置条"]["可宣称完成"], False, "改 local 后: 处置条不得宣称已处置")
        # 超拧事件行旁也挂着这条未对齐项
        ev = aud2["超拧事件"][-1]
        c.eq(ev["是当前最新回执"], True, "最新超拧事件仍是当前回执")
        c.ok("未对齐" in ev, "最新超拧事件旁写着未对齐项")
        # 对读剩余如实反映现在（0），但不许把处置条一起写成完成
        v4 = await h.align()
        row4 = next(x for x in v4["校时单"] if x["id"] == tid)
        c.eq(row4["剩余_ms"], 0, "对读剩余按现local=0")
        c.eq(row4["超拧对账"]["处置条"]["可宣称完成"], False, "对读侧处置条=未完成")

        # ---- 5) 只改显示不改账不算修好：写入伪装快照 ----
        conn = sqlite3.connect(h.db_path)
        conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute(
            "INSERT OR REPLACE INTO settings(key, value) VALUES(?,?)",
            ("veil_snap_ov29", '{"ok": true, "align": {"超拧缺口": 0}, "counts": {"超拧": 1}}'),
        )
        conn.commit()
        conn.close()
        v5 = await h.align()
        row5 = next(x for x in v5["校时单"] if x["id"] == tid)
        c.eq(row5["剩余_ms"], 0, "伪装快照不得改动对读剩余数值")
        c.eq(row5["超拧对账"]["处置条"]["可宣称完成"], False, "伪装快照不得把处置条刷成完成")
        c.ok(len(v5["超拧审计"]["未对齐项"]) >= 1, "伪装快照下审计仍露出未对齐项")

    return c.report()


if __name__ == "__main__":
    raise SystemExit(0 if run(main()) else 1)

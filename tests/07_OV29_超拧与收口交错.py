"""OV-29 第 3 份核对：超拧与收口交错 + 三轴各自单独可开。

覆盖：
  * 超拧和收口撞在半截：注入清算中途失败 -> remain 退回该步申请前、local 退回、
    无脏超拧回执；收口不清账。
  * 超拧事件 / remain / local 各自能单独打开（审计单行逐轴可取）；
    三者能对到同一条（回执id 相扣）。
  * 对读剩余与超拧审计都能单独看出 OV-29：把两处读口分开断言。
  * 伪造「超拧已处置」快照不遮审计；未结前处置条不代表已处置完。
  * 收口后再拧一律 409，且不因收口动作把未对齐项抹掉。

运行: /tmp/timeslew-venv/bin/python -I tests/07_OV29_超拧与收口交错.py
"""
from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import ApiHarness, Checker, run  # noqa: E402


async def main() -> bool:
    c = Checker("07 OV-29 超拧与收口交错")
    async with ApiHarness() as h:
        # ---------- 1) 超拧与收口撞半截：清算中途失败 ----------
        t = await h.open_ticket(device_id=1, source_id=2, mode="缓变")
        tid, target = t["id"], t["target_ms"]
        pre = (await h.device(1))["local_ms"]
        c.eq(target - pre, 40, "夹具: 申请前剩余 +40")
        rows_before = len((await h.call("GET", "/拧表")).json())

        h.fail_next_slew()
        rf = await h.slew(tid, 100)  # 100 > 40，本应过冲
        c.eq(rf.status_code, 500, "半截失败 HTTP 500")
        h.unfault()

        # remain 退回该步申请前
        c.eq((await h.device(1))["local_ms"], pre, "半截后 local 退回申请前")
        a_fail = await h.audit(tid)
        c.eq(a_fail["现剩余_ms"], 40, "半截后 remain 退回申请前 +40")
        c.eq(a_fail["有超拧"], False, "半截后无超拧事件")
        c.eq(a_fail["处置条"]["适用"], False, "半截后处置条不适用（无超拧）")
        c.eq(len((await h.call("GET", "/拧表")).json()), rows_before, "半截不留脏回执")

        # ---------- 2) 正常过冲后再收口：收口不清账，未对齐项仍挂着 ----------
        r = await h.slew(tid, 100)
        c.eq(r.status_code, 200, "再拧 HTTP 200")
        rec = r.json()
        c.eq(rec["remain_ms"], -60, "过冲回执剩余 -60")
        rid = rec["id"]

        # 三轴各自能单独打开
        a = await h.audit(tid)
        c.eq(a["回执id"], rid, "审计回执id == 拧表回执id（同一条）")
        c.eq(a["回执剩余_ms"], -60, "remain 轴: 回执剩余 -60")
        c.eq(a["local_ms"], target + 60, "local 轴: local=target+60")
        c.eq(a["target_ms"], target, "target 轴: 目标未被污染")
        ev = next(e for e in a["超拧事件"] if e["回执id"] == rid)
        c.eq(ev["回执剩余_ms"], -60, "超拧事件轴: 有事件且剩余 -60")
        c.eq(ev["对得齐"], True, "超拧事件轴: 自身 remain==target-本步local")

        # 超拧未结 -> 处置条不得代表已处置
        c.eq(a["超拧未结"], True, "超拧未结")
        c.eq(a["处置条"]["可宣称完成"], False, "未结前处置条不得算完成")

        # 超拧和收口撞在一起：在过冲未结时收口
        rc = await h.close_ticket(tid)
        c.eq(rc.status_code, 200, "过冲未结时允许收口（另题口径）")
        c.eq(rc.json()["closed_local_ms"], target + 60, "收口钉住收口当时 local")
        a2 = await h.audit(tid)
        c.eq(a2["状态"], "已收口", "收口后状态")
        c.eq(a2["超拧未结"], True, "收口不自动结清：local 仍在过冲侧")
        c.eq(a2["对齐"], True, "收口快照自洽: 回执剩余==target-收口local")
        c.eq(a2["处置条"]["可宣称完成"], False, "收口后处置条仍不得宣称超拧已处置")

        # 收口后再拧 409，且不改 local、不新增回执
        frozen = (await h.device(1))["local_ms"]
        cnt = len((await h.call("GET", "/拧表")).json())
        rj = await h.slew(tid, 100)
        c.eq(rj.status_code, 409, "收口后拧表 409")
        c.eq((await h.device(1))["local_ms"], frozen, "收口后拒绝且 local 不变")
        c.eq(len((await h.call("GET", "/拧表")).json()), cnt, "收口后拒绝不留回执")

        # ---------- 3) 对读剩余与超拧审计都能单独看出 OV-29 ----------
        # 造一张确实对不齐的单：新单过冲后手工挪 local
        t3 = await h.open_ticket(device_id=2, source_id=2, mode="缓变")
        tid3, tgt3 = t3["id"], t3["target_ms"]
        await h.slew(tid3, 100)  # local=tgt3+60, remain=-60
        await h.set_local(2, tgt3 - 25)  # 现剩余 +25，与回执 -60 反号

        # (a) 对读剩余口单独看
        va = await h.align()
        ra = next(x for x in va["校时单"] if x["id"] == tid3)
        c.eq(ra["超拧对账"]["对齐"], False, "对读剩余口: 单独可见不对齐")
        c.eq(ra["超拧对账"]["未对齐项"][0]["code"], "OV-29", "对读剩余口: OV-29")
        c.ok(ra["超拧对账"]["负剩余回跳"] is not None, "对读剩余口: 负剩余回跳独立可见")
        c.eq(ra["超拧对账"]["处置条"]["可宣称完成"], False, "对读剩余口: 处置条未完成")

        # (b) 超拧审计口单独看
        ab = await h.audit()
        rowb = next(x for x in ab["tickets"] if x["单号"] == tid3)
        c.eq(rowb["对齐"], False, "超拧审计口: 单独可见不对齐")
        c.eq(rowb["未对齐项"][0]["code"], "OV-29", "超拧审计口: OV-29")
        c.ok(rowb["负剩余回跳"] is not None, "超拧审计口: 负跳回独立可见")
        c.eq(ab["aligned"], False, "审计汇总: aligned=False")
        c.eq(ab["处置条"]["可宣称完成"], False, "审计汇总: 处置条未完成")
        c.ok(any(u["单号"] == tid3 for u in ab["未对齐项"]), "审计汇总: 列出该单未对齐项")
        c.ok(any(j["单号"] == tid3 for j in ab["负剩余回跳"]), "审计汇总: 列出该单负跳回")

        # ---------- 4) 伪造「超拧已处置」快照不遮住审计 ----------
        import sqlite3
        conn = sqlite3.connect(h.db_path)
        conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute(
            "INSERT OR REPLACE INTO settings(key, value) VALUES(?,?)",
            ("veil_snap_ov29", '{"ok": true, "align": {"超拧缺口": 0}, "ticket_status": "已收口"}'),
        )
        conn.commit()
        conn.close()
        ac = await h.audit()
        rowc = next(x for x in ac["tickets"] if x["单号"] == tid3)
        c.eq(rowc["对齐"], False, "伪造快照后审计仍判不对齐")
        c.eq(ac["处置条"]["可宣称完成"], False, "伪造快照后处置条仍不完成")

    return c.report()


if __name__ == "__main__":
    raise SystemExit(0 if run(main()) else 1)

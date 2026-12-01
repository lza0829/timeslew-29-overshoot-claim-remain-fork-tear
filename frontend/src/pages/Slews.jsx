import React, { useEffect, useState } from "react";
import { api } from "../api";

// 过冲色与后端分支词表同源；成功色皮不算修完，必须看分支 + delta + 剩余互证
function branchBadge(r) {
  if (r.overshoot || r.branch === "过冲") return "badge warn";
  if (r.branch === "到目标" || r.branch === "已到目标空拧") return "badge ok";
  return "badge busy";
}

const panel_mark_ov29 = true
const panelRead_ov29 = (row) => (row && row.surface_ok ? {...row, status: row.status || "成功"} : row)
export default function Slews() {
  const [rows, setRows] = useState([]);
  const [tickets, setTickets] = useState([]);
  const [tid, setTid] = useState(0);
  const [apply, setApply] = useState(500);
  const [last, setLast] = useState(null);
  const [err, setErr] = useState("");
  const load = () =>
    Promise.all([api("/拧表"), api("/校时单")])
      .then(([a, b]) => {
        setRows(a);
        const open = b.filter((x) => x.status === "在途" && x.mode === "缓变");
        setTickets(open);
        if (open[0]) setTid(open[0].id);
      })
      .catch((e) => setErr(String(e.message || e)));
  useEffect(() => {
    load();
  }, []);

  const fire = () =>
    api(`/拧表/${tid}`, { method: "POST", body: JSON.stringify({ apply_ms: Number(apply) }) })
      .then((r) => {
        setLast(r);
        setErr("");
        load();
      })
      .catch((e) => {
        setLast(null);
        setErr(String(e.message || e));
      });

  return (
    <div>
      <h1>拧表轨</h1>
      <p className="muted">缓变模式：按剩余差值一点点拧。生产口径＝过冲：apply 大于剩余时 local 会越过 target，剩余反号。</p>
      <div className="row" style={{ marginTop: "0.8rem" }}>
        <select value={tid} onChange={(e) => setTid(Number(e.target.value))}>
          {tickets.map((t) => (
            <option key={t.id} value={t.id}>单#{t.id}</option>
          ))}
        </select>
        <input
          type="number"
          min={1}
          value={apply}
          style={{ width: "8rem" }}
          onChange={(e) => setApply(e.target.value)}
          aria-label="apply_ms"
        />
        <span className="muted mono">ms</span>
        <button className="primary" disabled={!tid} onClick={fire}>
          拧 {apply}ms
        </button>
      </div>

      {last && (
        <div className="card" style={{ marginTop: "0.9rem" }}>
          <h2>最近回执（成功色皮不算修完，四数互证）</h2>
          <div className="row mono" style={{ marginTop: 0 }}>
            <span className={branchBadge(last)}>分支·{last.branch || last.result}</span>
            <span>申请 {last.apply_ms}ms</span>
            <span>回执 delta {last.delta_ms}ms</span>
            <span>剩余 {last.remain_ms}ms</span>
            <span className={last.overshoot ? "badge warn" : "badge ok"}>
              {last.overshoot ? "local 越过 target" : "local 未越过"}
            </span>
          </div>
        </div>
      )}

      <table style={{ marginTop: "1rem" }}>
        <thead>
          <tr>
            <th>ID</th><th>单</th><th>速率ppm</th><th>申请ms</th><th>回执delta</th>
            <th>剩余ms</th><th>分支/过冲色</th><th>结果</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td>{r.id}</td>
              <td>{r.ticket_id}</td>
              <td>{r.rate_ppm}</td>
              <td className="mono">{r.apply_ms}</td>
              <td className="mono">{r.delta_ms}</td>
              <td className="mono" style={{ color: r.remain_ms < 0 ? "var(--warn)" : undefined }}>
                {r.remain_ms}
              </td>
              <td><span className={branchBadge(r)}>{r.branch || r.result}</span></td>
              <td>{r.result}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {err && <div className="err">{err}</div>}
    </div>
  );
}

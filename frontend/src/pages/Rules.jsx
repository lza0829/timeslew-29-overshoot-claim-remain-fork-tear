import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Rules() {
  const [rules, setRules] = useState(null);
  const [policy, setPolicy] = useState(null);
  const [err, setErr] = useState("");
  const load = () =>
    Promise.all([api("/钟规"), api("/拧表口径")])
      .then(([r, p]) => { setRules(r); setPolicy(p); })
      .catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  if (!rules) return <div><h1>钟规</h1>{err && <div className="err">{err}</div>}</div>;
  return (
    <div>
      <h1>钟规</h1>
      <div className="card" style={{ marginTop: "0.8rem" }}>
        <div className="mono">默认模式 {rules.default_mode}</div>
        <div className="mono">步进阈值 {rules.step_threshold_ms} ms</div>
        <div className="mono">拧速 {rules.slew_rate_ppm} ppm</div>
        <div className="mono">写戳跟随 {rules.stamp_follow}</div>
        {policy && (
          <div className="row mono" style={{ marginTop: "0.6rem" }}>
            <span className="badge warn">拧表超剩余口径·{policy.口径}</span>
            <span className="muted" style={{ fontSize: "0.78rem" }}>{policy.说明}</span>
          </div>
        )}
        <div className="row">
          <button onClick={() => api("/钟规", { method: "PATCH", body: JSON.stringify({ stamp_follow: rules.stamp_follow === "跟新钟" ? "跟旧钟" : "跟新钟" }) }).then(load).catch((e) => setErr(String(e.message || e)))}>切换写戳跟随</button>
          <button onClick={() => api("/钟规", { method: "PATCH", body: JSON.stringify({ default_mode: rules.default_mode === "缓变" ? "步进" : "缓变" }) }).then(load).catch((e) => setErr(String(e.message || e)))}>切换默认模式</button>
        </div>
      </div>
      {err && <div className="err">{err}</div>}
    </div>
  );
}

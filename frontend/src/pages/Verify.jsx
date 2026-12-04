import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Verify() {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const load = () => api("/对读").then(setData).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, []);
  return (
    <div>
      <h1>对读</h1>
      <p className="lead">压力册、进程台账、限流态投影互证。</p>
      {err && <div className="err">{err}</div>}
      <div className="grid">
        {(data?.投影 || []).map((r) => (
          <div className="card" key={r.id}>
            <h2>{r.kind}</h2>
            <div className="muted" style={{ fontSize: 14 }}>{r.projection}</div>
            <div className="muted" style={{ marginTop: 8 }}>{r.at}</div>
          </div>
        ))}
      </div>
      <div className="muted" style={{ marginTop: 12 }}>实测压感分 {data?.压感?.score ?? "-"} · 占用 {data?.压感?.used_mb ?? "-"}/{data?.压感?.total_mb ?? "-"}</div>
      {(data?.同拍 || []).length > 0 && (
        <div className="card" style={{ marginTop: 12 }}>
          <h2>同拍对读</h2>
          {(data.同拍 || []).map((t) => (
            <div className="muted" key={t.id}>
              拍 {t.tick_id} · 听 {t.listen} · 靶 {t.alive_before}→{t.alive_after}
              · 占用 {t.usage_before}→{t.usage_after} · 分 {t.score_before}→{t.score_after}
              · 处决 {t.kill_ok === "是" ? "落杀" : "未落"} · 急释 {t.reclaim_ok === "是" ? "成功" : t.reclaim_state}
              {t.contradiction
                ? <span className="bad"> · {t.contradiction}</span>
                : <span className="ok"> · 对</span>}
            </div>
          ))}
        </div>
      )}
      <div className="row"><button onClick={load}>刷新投影</button></div>
    </div>
  );
}

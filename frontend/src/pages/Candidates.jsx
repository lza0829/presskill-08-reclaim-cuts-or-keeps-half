import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Candidates() {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [mark, setMark] = useState("");
  const load = async () => {
    try {
      setErr("");
      setData(await api("/候选"));
      const t = await api("/同拍");
      const live = (t.同拍 || []).filter((x) => x.resolved === "否");
      const p = live.find((x) => x.reclaim_state !== "未按" && x.reclaim_proc_id) || live.find((x) => x.kill_state === "暂挂");
      setMark(p ? `拍${p.tick_id}|${p.reclaim_proc_name || p.proc_name}|听${p.listen}` : "");
    } catch (e) { setErr(String(e.message || e)); }
  };
  useEffect(() => { load(); }, []);
  return (
    <div>
      <h1>候选</h1>
      <p className="lead">按压规排序键排出可杀队列。受护进程沉底。</p>
      {err && <div className="err">{err}</div>}
      <div className="muted" style={{ marginBottom: 10 }}>排序键 {(data?.压规 || {}).sort_key || "-"} · 触发分 {(data?.压规 || {}).trigger_score ?? "-"}</div>
      {mark && <div className="muted" style={{ marginBottom: 10 }}>同拍急释靶旁读：{mark}</div>}
      <div className="card">
        <table>
          <thead><tr><th>ID</th><th>进程</th><th>RSS</th><th>OOM分</th><th>受护</th><th>可杀</th><th>群组</th></tr></thead>
          <tbody>
            {(data?.候选 || []).map((r) => (
              <tr key={r.id}>
                <td>{r.id}</td><td>{r.name}</td><td>{r.rss_mb}</td><td>{r.oom_score}</td>
                <td>{r.受护}</td><td className={r.可杀 === "是" ? "bad" : "ok"}>{r.可杀}</td><td>{r.group_id}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="row"><button onClick={load}>刷新</button></div>
    </div>
  );
}

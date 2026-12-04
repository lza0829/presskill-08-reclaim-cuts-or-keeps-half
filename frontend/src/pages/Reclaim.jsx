import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Reclaim() {
  const [data, setData] = useState(null);
  const [cands, setCands] = useState([]);
  const [ticks, setTicks] = useState([]);
  const [freed, setFreed] = useState(512);
  const [procId, setProcId] = useState("");
  const [tickId, setTickId] = useState("");
  const [outcome, setOutcome] = useState("成功");
  const [result, setResult] = useState(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const load = async () => {
    try {
      setErr("");
      const [r, c, t] = await Promise.all([api("/急释"), api("/候选"), api("/同拍")]);
      setData(r);
      setCands(c.候选 || []);
      setTicks((t.同拍 || []).filter((x) => x.resolved === "否"));
      if (!procId && c.候选?.length) setProcId(String(c.候选[0].id));
    } catch (e) { setErr(String(e.message || e)); }
  };

  useEffect(() => { load(); }, []);

  const go = async () => {
    try {
      setErr("");
      const body = { freed_mb: Number(freed), outcome };
      if (procId) body.proc_id = Number(procId);
      const tid = tickId || (ticks[0]?.tick_id ?? "");
      if (tid) body.tick_id = Number(tid);
      const r = await api("/急释", { method: "POST", body: JSON.stringify(body) });
      setResult(r);
      setMsg(`${r.结果} · 释放 ${r.释放} MB · 听 ${r.听} · 占用差 ${r.占用差 ?? "-"} · 压力分降幅 ${r.压力分降幅 ?? "-"}`);
      load();
    } catch (e) { setErr(String(e.message || e)); }
  };

  return (
    <div>
      <h1>急释</h1>
      <p className="lead">强制回收页。可带靶进程与同拍号；半截失败时存活与占用同回写前。</p>
      {err && <div className="err">{err}</div>}
      {msg && <div className="muted">{msg}</div>}

      {ticks.length > 0 && (
        <div className="card" style={{ marginBottom: 12 }}>
          <h2>未结账同拍</h2>
          {ticks.map((t) => (
            <div className="muted" key={t.id}>
              拍 {t.tick_id} · 听 {t.listen} · 靶 {t.proc_name || "-"} · 处决 {t.kill_result}
            </div>
          ))}
        </div>
      )}

      <div className="row">
        <input type="number" value={freed} onChange={(e) => setFreed(e.target.value)} />
        <select value={procId} onChange={(e) => setProcId(e.target.value)}>
          <option value="">无靶</option>
          {cands.map((c) => <option key={c.id} value={c.id}>{c.id} {c.name}</option>)}
        </select>
        <select value={tickId} onChange={(e) => setTickId(e.target.value)}>
          <option value="">自动选未结账拍</option>
          {ticks.map((t) => <option key={t.id} value={t.tick_id}>拍 {t.tick_id} · {t.listen}</option>)}
        </select>
        <select value={outcome} onChange={(e) => setOutcome(e.target.value)}>
          <option value="成功">成功</option>
          <option value="半截">半截失败</option>
        </select>
        <button className="primary" onClick={go}>执行急释</button>
        <button onClick={load}>刷新</button>
      </div>

      {result && (
        <div className="card" style={{ marginBottom: 12 }}>
          <h2>本笔五格</h2>
          <div className="muted">
            靶存活 {result.靶存活 ?? "-"} · 占用差 {result.占用差 ?? "-"} · 压力分降幅 {result.压力分降幅 ?? "-"}<br />
            结果 {result.结果} · 拍 {result.同拍 ?? "-"}
            {result.判定 && <div>判读 {result.判定}</div>}
            {result.错账 && <div className="bad">{result.错账}</div>}
          </div>
        </div>
      )}

      <div className="card">
        <table>
          <thead><tr><th>ID</th><th>释放MB</th><th>结果</th><th>拍</th><th>时刻</th></tr></thead>
          <tbody>
            {(data?.急释 || []).map((r) => (
              <tr key={r.id}>
                <td>{r.id}</td><td>{r.freed_mb}</td>
                <td className={String(r.result).startsWith("成功") ? "ok" : "bad"}>{r.result}</td>
                <td>{r.tick_id || "-"}</td><td>{r.at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

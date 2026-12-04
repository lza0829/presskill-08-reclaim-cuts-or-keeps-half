import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Kill() {
  const [data, setData] = useState(null);
  const [cands, setCands] = useState([]);
  const [procId, setProcId] = useState("");
  const [listen, setListen] = useState("");
  const [tick, setTick] = useState(null);
  const [result, setResult] = useState(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const load = async () => {
    try {
      setErr("");
      const [k, c, t, l] = await Promise.all([
        api("/处决"), api("/候选"), api("/同拍"), api("/听法"),
      ]);
      setData(k);
      setCands(c.候选 || []);
      setListen(l.听法);
      if (!procId && c.候选?.length) {
        setProcId(String(c.候选.find((x) => x.可杀 === "是")?.id || c.候选[0].id));
      }
      if (tick) {
        const fresh = await api(`/同拍/${tick}`);
        setTick(fresh.同拍);
      }
    } catch (e) { setErr(String(e.message || e)); }
  };

  useEffect(() => { load(); }, []);

  const openTick = async () => {
    try {
      setErr("");
      const r = await api("/同拍", { method: "POST", body: JSON.stringify({ listen }) });
      setTick(r.同拍);
      setMsg(`开拍 ${r.同拍.tick_id} · 听 ${r.同拍.listen} · 写前存活 ${r.同拍.alive_before}`);
      load();
    } catch (e) { setErr(String(e.message || e)); }
  };

  const submit = async () => {
    try {
      setErr("");
      const body = { proc_id: Number(procId) };
      if (tick && tick.resolved === "否") body.tick_id = tick.id;
      const r = await api("/处决", { method: "POST", body: JSON.stringify(body) });
      setResult(r);
      setMsg(`${r.结果} · ${r.进程} · 听 ${r.听} · 压感分 ${r.压感分}`);
      load();
    } catch (e) { setErr(String(e.message || e)); }
  };

  const closeTick = async () => {
    if (!tick) return;
    try {
      setErr("");
      const r = await api("/同拍/收拍", { method: "POST", body: JSON.stringify({ id: tick.id }) });
      setTick(r.同拍);
      setMsg(`收拍 · ${r.结果}`);
      load();
    } catch (e) { setErr(String(e.message || e)); }
  };

  const t = tick || {};

  return (
    <div>
      <h1>处决</h1>
      <p className="lead">对候选下达处决。受护、冻结、仅限流都会挡回执。同拍需先开拍，与急释页共用一拍。</p>
      {err && <div className="err">{err}</div>}
      {msg && <div className="muted">{msg}</div>}

      <div className="card" style={{ marginBottom: 12 }}>
        <h2>当前同拍</h2>
        {tick ? (
          <div className="muted">
            拍 {t.tick_id} · 听 {t.listen} · 状态 {t.resolved === "是" ? "已结账" : "进行中"} · 袋 {t.bag}<br />
            靶 {t.proc_name || "-"} 存活 {t.alive_before} → {t.alive_after}<br />
            占用 {t.usage_before} → {t.usage_after} · 分 {t.score_before} → {t.score_after}<br />
            处决 {t.kill_result}/{t.kill_ok} · 急释 {t.reclaim_result}/{t.reclaim_ok}
            {t.contradiction && <div className="bad">{t.contradiction}</div>}
            {t.verdict && <div className="muted">判读 {t.verdict}</div>}
          </div>
        ) : <div className="muted">未开拍</div>}
      </div>

      <div className="row">
        <select value={listen} onChange={(e) => setListen(e.target.value)}>
          <option value="听急释">听急释（处决可被切断）</option>
          <option value="听处决">听处决（处决先完成落杀）</option>
        </select>
        <button onClick={openTick}>开拍</button>
        <button onClick={closeTick} disabled={!tick}>收拍</button>
        <button onClick={load}>刷新</button>
      </div>

      <div className="row">
        <select value={procId} onChange={(e) => setProcId(e.target.value)}>
          {cands.map((c) => <option key={c.id} value={c.id}>{c.id} {c.name} RSS{c.rss_mb}</option>)}
        </select>
        <button className="primary" onClick={submit}>下达处决</button>
      </div>

      {result && (
        <div className="card" style={{ marginBottom: 12 }}>
          <h2>本笔五格</h2>
          <div className="muted">写前存活 {result.靶存活 ?? "-"} · 结果 {result.结果} · 拍 {result.同拍 ?? "-"}</div>
        </div>
      )}

      <div className="card">
        <table>
          <thead><tr><th>ID</th><th>进程</th><th>结果</th><th>压感分</th><th>拍</th><th>时刻</th></tr></thead>
          <tbody>
            {(data?.回执 || []).map((r) => (
              <tr key={r.id}>
                <td>{r.id}</td><td>{r.proc_name}</td>
                <td className={String(r.result).startsWith("成功") ? "ok" : "bad"}>{r.result}</td>
                <td>{r.score_seen}</td><td>{r.tick_id || "-"}</td><td>{r.at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

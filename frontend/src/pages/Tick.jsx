import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Tick() {
  const [data, setData] = useState(null);
  const [listen, setListen] = useState("");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const load = async () => {
    try {
      setErr("");
      const [t, l] = await Promise.all([api("/同拍"), api("/听法")]);
      setData(t);
      setListen(l.听法);
    } catch (e) { setErr(String(e.message || e)); }
  };
  useEffect(() => { load(); }, []);

  const save = async () => {
    try {
      setErr("");
      const r = await api("/听法", { method: "POST", body: JSON.stringify({ mode: listen }) });
      setMsg(`听法已写：${r.听法}`);
      load();
    } catch (e) { setErr(String(e.message || e)); }
  };

  return (
    <div>
      <h1>同拍</h1>
      <p className="lead">处决与急释同拍对账。一次只听一种；未结账时不得翻听。</p>
      {err && <div className="err">{err}</div>}
      {msg && <div className="muted">{msg}</div>}

      <div className="row">
        <select value={listen} onChange={(e) => setListen(e.target.value)}>
          <option value="听急释">听急释（急释打断处决）</option>
          <option value="听处决">听处决（处决先完成落杀）</option>
        </select>
        <button className="primary" onClick={save}>写入听法</button>
        <button onClick={load}>刷新</button>
      </div>
      <div className="muted" style={{ marginBottom: 10 }}>
        全局听法 {data?.听法 || "-"} · 当前节点 {data?.节点 ?? "-"}
      </div>

      <div className="card">
        <table>
          <thead>
            <tr>
              <th>拍</th><th>听</th><th>袋</th><th>靶</th><th>存活</th>
              <th>占用</th><th>分</th><th>处决</th><th>急释</th><th>判读</th>
            </tr>
          </thead>
          <tbody>
            {(data?.同拍 || []).map((t) => (
              <tr key={t.id}>
                <td>{t.tick_id}{t.resolved === "是" ? "✔" : "…"}</td>
                <td>{t.listen}</td>
                <td>{t.bag}</td>
                <td>{t.reclaim_proc_name || t.proc_name || "-"}</td>
                <td>{t.alive_before}→{t.alive_after}</td>
                <td>{t.usage_before}→{t.usage_after}</td>
                <td>{t.score_before}→{t.score_after}</td>
                <td className={t.kill_ok === "是" ? "ok" : "bad"}>{t.kill_result}</td>
                <td className={t.reclaim_ok === "是" ? "ok" : "bad"}>{t.reclaim_result}</td>
                <td className={t.contradiction ? "bad" : "muted"}>{t.contradiction || t.verdict || "-"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

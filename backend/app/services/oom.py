from __future__ import annotations
import sqlite3
from app.services.common import now, row_dict


def active_node_id(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT id FROM nodes WHERE active='是' ORDER BY id LIMIT 1").fetchone()
    if not row:
        raise RuntimeError("无活动节点")
    return int(row["id"])


def get_pressure(conn: sqlite3.Connection, node_id: int) -> dict:
    row = conn.execute("SELECT * FROM pressure WHERE node_id=?", (node_id,)).fetchone()
    return row_dict(row)


def get_rules(conn: sqlite3.Connection) -> dict:
    row = conn.execute("SELECT * FROM rules WHERE id=1").fetchone()
    return row_dict(row)


def get_watermarks(conn: sqlite3.Connection, node_id: int) -> dict:
    row = conn.execute("SELECT * FROM watermarks WHERE node_id=?", (node_id,)).fetchone()
    return row_dict(row)


def get_throttle(conn: sqlite3.Connection, node_id: int) -> dict:
    row = conn.execute("SELECT * FROM throttle WHERE node_id=?", (node_id,)).fetchone()
    return row_dict(row)


def add_event(conn: sqlite3.Connection, node_id: int, kind: str, detail: str = "") -> None:
    conn.execute(
        "INSERT INTO events(node_id, kind, detail, at) VALUES (?,?,?,?)",
        (node_id, kind, detail, now()),
    )


def protected_ids(conn: sqlite3.Connection, node_id: int) -> set[int]:
    rows = conn.execute(
        "SELECT proc_id FROM protect WHERE node_id=? AND active='是'",
        (node_id,),
    ).fetchall()
    ids = {int(r["proc_id"]) for r in rows}
    for r in conn.execute(
        "SELECT id FROM procs WHERE node_id=? AND protected='是' AND alive='是'",
        (node_id,),
    ):
        ids.add(int(r["id"]))
    return ids


def list_candidates(conn: sqlite3.Connection, node_id: int) -> list[dict]:
    rules = get_rules(conn)
    sort_key = (rules or {}).get("sort_key") or "oom_score"
    rows = conn.execute(
        "SELECT * FROM procs WHERE node_id=? AND alive='是' ORDER BY id",
        (node_id,),
    ).fetchall()
    prot = protected_ids(conn, node_id)
    items = []
    for r in rows:
        d = row_dict(r)
        d["受护"] = "是" if int(d["id"]) in prot else "否"
        d["可杀"] = "否" if d["受护"] == "是" else "是"
        items.append(d)
    if sort_key == "rss_mb":
        items.sort(key=lambda x: (-int(x["rss_mb"]), int(x["id"])))
    elif sort_key == "started_at":
        items.sort(key=lambda x: (x["started_at"], -int(x["oom_score"])))
    else:
        items.sort(key=lambda x: (-int(x["oom_score"]), -int(x["rss_mb"]), int(x["id"])))
    items.sort(key=lambda x: (0 if x["可杀"] == "是" else 1,))
    return items


def refresh_verify(conn: sqlite3.Connection, node_id: int) -> None:
    p = get_pressure(conn, node_id)
    alive = conn.execute(
        "SELECT COUNT(*) AS c, COALESCE(SUM(rss_mb),0) AS s FROM procs WHERE node_id=? AND alive='是'",
        (node_id,),
    ).fetchone()
    dead = conn.execute(
        "SELECT COUNT(*) AS c FROM procs WHERE node_id=? AND alive='否'",
        (node_id,),
    ).fetchone()
    th = get_throttle(conn, node_id)
    ticks = conn.execute(
        "SELECT * FROM ticks WHERE node_id=? ORDER BY id DESC LIMIT 5", (node_id,)
    ).fetchall()
    tick_lines = []
    for t in ticks:
        tick_lines.append(
            f"拍{t['tick_id']} {t['listen']} 靶{t['alive_before']}->{t['alive_after']} "
            f"占用{int(t['usage_before'])}->{int(t['usage_after'])} "
            f"分{float(t['score_before'])}->{float(t['score_after'])} "
            f"处决{t['kill_result']}/{t['kill_ok']} 急释{t['reclaim_result']}/{t['reclaim_ok']} "
            f"{'错' if t['contradiction'] else '对'}"
        )
    if tick_lines:
        t0 = row_dict(ticks[0])
        want = ("靶应存活" if t0["listen"] == "听急释" and t0["reclaim_ok"] == "是"
                else "靶应死" if t0["listen"] == "听处决" and t0["kill_ok"] == "是"
                else "按未落")
        actual = {"是": "活", "否": "死", "无靶": "无靶"}.get(t0["alive_after"], t0["alive_after"])
        tick_lines.append(f"存活结论 {t0['listen']}｜{want}｜实{actual}")
    projections = [
        ("压力册", f"占用{p.get('used_mb',0)}/{p.get('total_mb',0)} 分{p.get('score',0)}"),
        ("进程台账", f"存活{alive['c']} RSS合计{alive['s']} 已死{dead['c']}"),
        ("限流态", f"{th.get('mode','无')}|帽{th.get('cap_mb',0)}"),
        ("听法", get_listen(conn)),
        ("同拍投影", " ; ".join(tick_lines) if tick_lines else "无同拍"),
    ]
    conn.execute("DELETE FROM verify_proj WHERE node_id=?", (node_id,))
    ts = now()
    for kind, proj in projections:
        conn.execute(
            "INSERT INTO verify_proj(node_id, kind, projection, at) VALUES (?,?,?,?)",
            (node_id, kind, proj, ts),
        )


def recompute_score(conn: sqlite3.Connection, node_id: int) -> float:
    p = get_pressure(conn, node_id)
    if not p or not p.get("total_mb"):
        return 0.0
    used = int(p["used_mb"])
    total = int(p["total_mb"])
    score = round(used / total * 100.0, 1)
    conn.execute(
        "UPDATE pressure SET score=?, at=? WHERE node_id=?",
        (score, now(), node_id),
    )
    return score


def bump_pressure(conn: sqlite3.Connection, node_id: int, delta_mb: int) -> dict:
    p = get_pressure(conn, node_id)
    used = max(0, min(int(p["total_mb"]), int(p["used_mb"]) + delta_mb))
    conn.execute(
        "UPDATE pressure SET used_mb=?, at=? WHERE node_id=?",
        (used, now(), node_id),
    )
    score = recompute_score(conn, node_id)
    out = get_pressure(conn, node_id)
    out["score"] = score
    return out


# ------------------------------------------------------------------ 听法 / 同拍
# 一个“拍”是一行 ticks。开拍时抄下写前存活/占用/压力分。
# 处决与急释必须显式带 tick_id 才进入同一拍；否则进独立袋（单杀/单急释）。
# 收拍时按听法结账并判五格；矛盾写 contradiction。

LISTEN_MODES = ("听急释", "听处决")


def get_listen(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT mode FROM listen_ctl WHERE id=1").fetchone()
    return row["mode"] if row else "听急释"


def set_listen(conn: sqlite3.Connection, mode: str) -> str:
    if mode not in LISTEN_MODES:
        raise ValueError("听法只能是听急释或听处决")
    open_ticks = conn.execute(
        "SELECT COUNT(*) AS c FROM ticks WHERE resolved='否'"
    ).fetchone()["c"]
    if open_ticks:
        raise ValueError("有未结账同拍，不得翻听")
    conn.execute("UPDATE listen_ctl SET mode=? WHERE id=1", (mode,))
    return mode


def get_proc(conn: sqlite3.Connection, node_id: int, proc_id: int) -> dict:
    row = conn.execute(
        "SELECT * FROM procs WHERE id=? AND node_id=?", (proc_id, node_id)
    ).fetchone()
    return row_dict(row)


def proc_alive(conn: sqlite3.Connection, proc_id: int | None) -> str:
    if proc_id is None:
        return "无靶"
    row = conn.execute("SELECT alive FROM procs WHERE id=?", (proc_id,)).fetchone()
    return row["alive"] if row else "否"


def kill_gate(conn: sqlite3.Connection, node_id: int, proc: dict) -> str:
    rules = get_rules(conn)
    th = get_throttle(conn, node_id)
    if rules.get("frozen") == "是":
        return "失败:压规已冻结"
    if rules.get("allow_kill") != "是" or rules.get("throttle_only") == "是":
        return "失败:仅限流禁处决"
    if proc.get("alive") != "是":
        return "失败:已死"
    if int(proc["id"]) in protected_ids(conn, node_id):
        return "失败:受护"
    return ""


def _tick(conn, tick_id) -> dict | None:
    if tick_id is None:
        return None
    row = conn.execute("SELECT * FROM ticks WHERE id=?", (int(tick_id),)).fetchone()
    return row_dict(row) if row else None


def open_tick(conn, node_id, listen=None, bag="配对袋") -> dict:
    listen = listen or get_listen(conn)
    for stale in conn.execute(
        "SELECT id FROM ticks WHERE node_id=? AND resolved='否'", (node_id,)
    ).fetchall():
        _close_tick(conn, _tick(conn, stale["id"]), "超时收拍")
    p = get_pressure(conn, node_id)
    cur = conn.execute(
        """INSERT INTO ticks(node_id, listen, bag, usage_before, usage_after,
               score_before, score_after, at)
           VALUES (?,?,?,?,?,?,?,?)""",
        (node_id, listen, bag, int(p["used_mb"]), int(p["used_mb"]),
         float(p.get("score") or 0), float(p.get("score") or 0), now()),
    )
    tid = cur.lastrowid
    conn.execute("UPDATE ticks SET tick_id=? WHERE id=?", (str(tid), tid))
    add_event(conn, node_id, "开拍", f"{listen}|拍{tid}")
    return _tick(conn, tid)


def get_tick(conn, tick_id) -> dict | None:
    return _tick(conn, tick_id)


def list_ticks(conn, node_id, limit=20):
    rows = conn.execute(
        "SELECT * FROM ticks WHERE node_id=? ORDER BY id DESC LIMIT ?", (node_id, limit)
    ).fetchall()
    return [row_dict(r) for r in rows]


def judge(t: dict) -> tuple[bool, str]:
    """错账红线：存活态与急释占用差组合同听法矛盾。"""
    usd = int(t["usage_after"]) - int(t["usage_before"])
    kill_freed = int(t.get("kill_freed_mb") or 0)
    if t["bag"] == "单杀袋":
        if t["kill_ok"] == "是":
            if t["alive_after"] != "否":
                return True, "单杀袋:处决成功但存活态非死"
            expected = -min(kill_freed, int(t["usage_before"]))
            if usd != expected:
                return True, "单杀袋:占用差与处决释放不一致"
            return False, "单杀袋:只处决不急释，另袋不配对"
        return False, "单杀袋:处决未落"
    if t["bag"] == "无靶袋":
        if usd >= 0:
            return True, "无靶袋:急释成功却无占用差"
        return False, "无靶袋:急释只降占用"
    kill_ok = t["kill_ok"] == "是"
    rec_ok = t["reclaim_ok"] == "是"
    alive_after = t["alive_after"]
    rec_target = t["reclaim_proc_id"]

    if t["listen"] == "听急释":
        if rec_ok:
            if kill_ok:
                return True, "听急释:急释已成功，本笔处决仍落杀"
            if rec_target is not None and alive_after == "否":
                return True, "听急释:急释靶存活态被本笔处决变死"
            if usd >= 0:
                return True, "听急释:急释成功却无占用差"
            return False, "听急释:急释打断，处决不落杀，占用下降"
        if kill_ok:
            return True, "听急释:处决先落杀（应听急释）"
        return False, "听急释:两笔皆未落，占用未动"
    # 听处决
    if kill_ok:
        if alive_after != "否":
            return True, "听处决:处决已落杀但靶存活态非死"
        if usd < 0 and rec_ok:
            return False, "听处决:处决先完成，急释只降占用与压力分"
        if usd < 0 and not rec_ok and usd == -kill_freed:
            return False, "听处决:只处决落杀（急释未按）"
        if usd < 0 and not rec_ok:
            return True, "听处决:落杀后占用被非急释路径清掉"
        return False, "听处决:处决先完成落杀"
    if rec_ok:
        if alive_after == "否":
            return True, "听处决:急释成功后处决却把靶落杀"
        if usd >= 0:
            return True, "听处决:急释清占用却无占用差"
        if t["kill_attempted"] == "是":
            return True, "听处决:处决先按却未落杀，反被急释清账"
        return False, "听处决:处决未落，急释清占用"
    return False, "听处决:两笔皆未落"


def _receipt(conn, node_id, proc_id, name, result, score, tick_id):
    conn.execute(
        "INSERT INTO kill_log(node_id, proc_id, proc_name, result, score_seen, tick_id, at) "
        "VALUES (?,?,?,?,?,?,?)",
        (node_id, proc_id, name, result, score, str(tick_id or ""), now()),
    )


def do_kill(conn, node_id, proc_id, tick_id=None, listen=None) -> dict:
    listen = listen or get_listen(conn)
    proc = get_proc(conn, node_id, proc_id)
    if not proc:
        raise LookupError("进程不存在")
    score = float(get_pressure(conn, node_id).get("score") or 0)
    t = _tick(conn, tick_id)

    if t is not None:
        if t["node_id"] != node_id:
            raise LookupError("拍不属于当前节点")
        if t["resolved"] == "是":
            res = "失败:本拍已结账"
            _receipt(conn, node_id, proc_id, proc["name"], res, score, t["id"])
            add_event(conn, node_id, "处决", f"{res}|{proc['name']}|拍{t['id']}")
            return {"听": t["listen"], "结果": res, "进程": proc["name"], "同拍": t["id"],
                    "压感分": score}
        if t["listen"] == "听急释" and t["reclaim_ok"] == "是":
            # 急释已先落：处决必须失败，靶存活不得变死
            res = "失败:急释已打断处决"
            _receipt(conn, node_id, proc_id, proc["name"], res, score, t["id"])
            add_event(conn, node_id, "急释打断", f"拍{t['id']}|靶{proc['name']}|处决不落杀")
            conn.execute(
                """UPDATE ticks SET proc_id=?, proc_name=?, kill_attempted='是',
                       kill_state='失败', kill_result=?, kill_ok='否', interrupted='是',
                       alive_before=?, alive_after=?,
                       trail=CASE WHEN trail='' THEN ? ELSE trail||? END WHERE id=?""",
                (proc_id, proc["name"], res, proc["alive"], proc_alive(conn, proc_id),
                 f"急释打断|{proc['name']}", "|处决打断句", t["id"]),
            )
            return {"听": t["listen"], "结果": res, "进程": proc["name"], "同拍": t["id"],
                    "压感分": score, "靶存活": proc_alive(conn, proc_id)}
        gate = kill_gate(conn, node_id, proc)
        if gate:
            _receipt(conn, node_id, proc_id, proc["name"], gate, score, t["id"])
            add_event(conn, node_id, "处决", f"{gate}|{proc['name']}|拍{t['id']}")
            conn.execute(
                """UPDATE ticks SET proc_id=?, proc_name=?, kill_attempted='是',
                       kill_state='失败', kill_result=?, kill_ok='否',
                       alive_before=?, alive_after=?,
                       trail=CASE WHEN trail='' THEN ? ELSE trail||? END WHERE id=?""",
                (proc_id, proc["name"], gate, proc["alive"], proc["alive"],
                 f"处接拒|{proc['name']}", "|处接拒", t["id"]),
            )
            return {"听": t["listen"], "结果": gate, "进程": proc["name"], "同拍": t["id"],
                    "压感分": score}
        if t["listen"] == "听急释":
            # 处决先按：暂挂等本拍急释
            conn.execute(
                """UPDATE ticks SET proc_id=?, proc_name=?, kill_attempted='是',
                       kill_state='暂挂', kill_result='待急释', kill_ok='否',
                       alive_before=?, alive_after=?,
                       trail=CASE WHEN trail='' THEN ? ELSE trail||? END WHERE id=?""",
                (proc_id, proc["name"], proc["alive"], proc["alive"],
                 f"处决暂挂|{proc['name']}", "|暂挂", t["id"]),
            )
            add_event(conn, node_id, "处决", f"暂挂|{proc['name']}|拍{t['id']}")
            return {"听": t["listen"], "结果": "暂挂待急释", "进程": proc["name"],
                    "同拍": t["id"], "压感分": score}
        # 听处决：立即落杀
        return _kill_now(conn, node_id, proc, t, score)

    # 无拍：独立处决（单杀袋）
    t = open_tick(conn, node_id, listen, "单杀袋")
    conn.execute(
        """UPDATE ticks SET proc_id=?, proc_name=?, alive_before=?, alive_after=?,
               order_mark='只处决', trail='单杀袋|无急释旁证' WHERE id=?""",
        (proc_id, proc["name"], proc["alive"], proc["alive"], t["id"]),
    )
    t = _tick(conn, t["id"])
    gate = kill_gate(conn, node_id, proc)
    if gate:
        _receipt(conn, node_id, proc_id, proc["name"], gate, score, t["id"])
        add_event(conn, node_id, "处决", f"{gate}|{proc['name']}（单杀袋）")
        conn.execute(
            """UPDATE ticks SET kill_attempted='是', kill_state='失败', kill_result=?,
                   kill_ok='否', usage_after=?, score_after=?, resolved='是',
                   contradiction='单杀袋:处决被挡',
                   verdict=?, closed_at=? WHERE id=?""",
            (gate, int(get_pressure(conn, node_id)["used_mb"]), score, gate, now(), t["id"]),
        )
        return {"听": listen, "结果": gate, "进程": proc["name"], "同拍": t["id"],
                "压感分": score, "袋": "单杀袋"}
    return _kill_now(conn, node_id, proc, t, score)


def _kill_now(conn, node_id, proc, t, score_before):
    conn.execute("UPDATE procs SET alive='否' WHERE id=?", (int(proc["id"]),))
    after = bump_pressure(conn, node_id, -int(proc["rss_mb"]))
    _receipt(conn, node_id, int(proc["id"]), proc["name"], "成功", score_before, t["id"])
    add_event(conn, node_id, "处决", f"成功|{proc['name']}|拍{t['id']}")
    conn.execute(
        """UPDATE ticks SET proc_id=?, proc_name=?, kill_attempted='是',
               kill_state='成功', kill_result='成功', kill_ok='是',
               alive_before=?, alive_after='否', usage_after=?, score_after=?,
               kill_freed_mb=? WHERE id=?""",
        (int(proc["id"]), proc["name"], proc["alive"],
         int(after["used_mb"]), float(after.get("score") or 0), int(proc["rss_mb"]), t["id"]),
    )
    t = _tick(conn, t["id"])
    out = _maybe_close(conn, t)
    refresh_verify(conn, node_id)
    return {"听": t["listen"], "结果": "成功", "进程": proc["name"], "同拍": t["id"],
            "压感分": out.get("score_after", float(after.get("score") or 0)),
            "袋": t["bag"], "判定": out.get("verdict"), "错账": out.get("contradiction", "")}


def _close_tick(conn, t, note=""):
    bad, why = judge(t)
    verdict = note + (" | " if note else "") + why
    conn.execute(
        "UPDATE ticks SET resolved='是', verdict=?, contradiction=?, closed_at=? WHERE id=?",
        (verdict, "错账:" + why if bad else "", now(), t["id"]),
    )
    return {**t, "resolved": "是", "verdict": verdict,
            "contradiction": "错账:" + why if bad else ""}


def close_tick(conn, node_id, tick_id, note="手动收拍"):
    t = _tick(conn, tick_id)
    if not t or t["node_id"] != node_id:
        raise LookupError("拍不存在")
    if t["resolved"] == "是":
        return {"同拍": t, "结果": "已结账"}
    out = _close_tick(conn, t, note)
    add_event(conn, node_id, "收拍", f"拍{t['id']}|{out['verdict']}")
    refresh_verify(conn, node_id)
    return {"同拍": out, "结果": out["verdict"], "错账": out["contradiction"]}


def _maybe_close(conn, t):
    """两笔都到齐（或独立袋已落）才结账。配对袋留到显式收拍或下一拍。"""
    if t["resolved"] == "是":
        return t
    both = (t["kill_state"] in ("成功", "失败")) and (t["reclaim_state"] in ("成功", "失败"))
    single = t["bag"] == "单杀袋" and t["kill_state"] in ("成功", "失败")
    single_rec = t["bag"] in ("单急释袋", "无靶袋") and t["reclaim_state"] in ("成功", "失败")
    if not (both or single or single_rec):
        return t
    bad, why = judge(t)
    conn.execute(
        "UPDATE ticks SET resolved='是', verdict=?, contradiction=?, closed_at=? WHERE id=?",
        (why, "错账:" + why if bad else "", now(), t["id"]),
    )
    return {**t, "resolved": "是", "verdict": why,
            "contradiction": "错账:" + why if bad else ""}


def do_reclaim(conn, node_id, proc_id=None, freed_mb=512, outcome="成功", tick_id=None,
               listen=None) -> dict:
    listen = listen or get_listen(conn)
    freed = max(0, int(freed_mb))
    p0 = get_pressure(conn, node_id)
    b_used, b_score = int(p0["used_mb"]), float(p0.get("score") or 0)
    t = _tick(conn, tick_id)
    name = get_proc(conn, node_id, proc_id).get("name", "") if proc_id is not None else ""

    if t is not None and t["node_id"] != node_id:
        raise LookupError("拍不属于当前节点")
    if t is not None and t["resolved"] == "是":
        conn.execute(
            "INSERT INTO reclaim_log(node_id, freed_mb, result, tick_id, at) VALUES (?,?,?,?,?)",
            (node_id, 0, "失败:本拍已结账", str(t["id"]), now()),
        )
        return {"听": t["listen"], "结果": "失败:本拍已结账", "释放": 0, "同拍": t["id"],
                "靶存活": proc_alive(conn, proc_id)}
    if t is None:
        t = open_tick(conn, node_id, listen, "单急释袋" if proc_id else "无靶袋")
        conn.execute(
            "UPDATE ticks SET reclaim_proc_id=?, reclaim_proc_name=?, alive_before=?, alive_after=? WHERE id=?",
            (proc_id, name, proc_alive(conn, proc_id), proc_alive(conn, proc_id), t["id"]),
        )
        t = _tick(conn, t["id"])

    if outcome != "成功":
        conn.execute(
            "INSERT INTO reclaim_log(node_id, freed_mb, result, tick_id, at) VALUES (?,?,?,?,?)",
            (node_id, 0, "失败:半截急释未确认", str(t["id"]), now()),
        )
        add_event(conn, node_id, "急释半截", f"靶{name or '无靶'}|拍{t['id']}")
        alive = proc_alive(conn, proc_id)
        conn.execute(
            """UPDATE ticks SET reclaim_attempted='是', reclaim_state='半截',
                   reclaim_result='失败:半截急释未确认', reclaim_ok='否',
                   reclaim_proc_id=?, reclaim_proc_name=?, alive_after=?,
                   usage_after=?, score_after=?, reclaim_freed_mb=0 WHERE id=?""",
            (proc_id, name, alive, b_used, b_score, t["id"]),
        )
        t = _tick(conn, t["id"])
        out = _maybe_close(conn, t)
        refresh_verify(conn, node_id)
        return {"听": t["listen"], "结果": "失败:半截急释未确认", "释放": 0, "同拍": t["id"],
                "靶存活": alive, "占用差": 0, "压力分降幅": 0.0,
                "半截": "存活与占用同回写前",
                "判定": out.get("verdict"), "错账": out.get("contradiction", "")}

    after = bump_pressure(conn, node_id, -freed)
    conn.execute(
        "INSERT INTO reclaim_log(node_id, freed_mb, result, tick_id, at) VALUES (?,?,?,?,?)",
        (node_id, freed, "成功", str(t["id"]), now()),
    )
    add_event(conn, node_id, "急释", f"-{freed}MB|靶{name or '无靶'}|拍{t['id']}")
    alive = proc_alive(conn, proc_id)
    usd = int(after["used_mb"]) - b_used
    drop = round(b_score - float(after.get("score") or 0), 1)

    conn.execute(
        """UPDATE ticks SET reclaim_attempted='是', reclaim_state='成功', reclaim_result='成功',
               reclaim_ok='是', reclaim_proc_id=?, reclaim_proc_name=?,
               alive_before=CASE WHEN alive_before='无靶' AND ?<>'无靶' THEN ? ELSE alive_before END,
               alive_after=?, usage_after=?, score_after=?, reclaim_freed_mb=? WHERE id=?""",
        (proc_id, name, alive, alive, alive, int(after["used_mb"]),
         float(after.get("score") or 0), freed, t["id"]),
    )

    if t["kill_state"] == "暂挂":
        # 听急释打断：处决回退，靶存活
        tail = f"急释打断旁证|拍{t['id']}|靶{name}|处决未落"
        conn.execute(
            """UPDATE ticks SET kill_state='失败', kill_result='失败:急释已打断处决',
                   kill_ok='否', interrupted='是',
                   trail=CASE WHEN trail='' THEN ? ELSE trail||? END WHERE id=?""",
            (tail, "|" + tail, t["id"]),
        )
        _receipt(conn, node_id, t["proc_id"], t["proc_name"], "失败:急释已打断处决",
                 b_score, t["id"])
        add_event(conn, node_id, "急释打断", tail)
        note = ""
    elif t["kill_ok"] == "是":
        tail = f"急释旁证|拍{t['id']}|只降占用不撤落杀"
        conn.execute(
            """UPDATE ticks SET alive_after='否',
                   trail=CASE WHEN trail='' THEN ? ELSE trail||? END WHERE id=?""",
            (tail, "|" + tail, t["id"]),
        )
        add_event(conn, node_id, "急释旁证", tail)
        note = ""
    else:
        note = ""

    t = _tick(conn, t["id"])
    out = _maybe_close(conn, t)
    refresh_verify(conn, node_id)
    return {"听": t["listen"], "结果": "成功", "释放": freed, "同拍": t["id"],
            "靶存活": alive, "占用差": usd, "压力分降幅": drop,
            "判定": out.get("verdict"), "错账": out.get("contradiction", ""),
            "压感": get_pressure(conn, node_id)}

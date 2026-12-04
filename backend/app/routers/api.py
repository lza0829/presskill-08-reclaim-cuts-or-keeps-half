from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from app.db import db
from app.services.common import now, row_dict
from app.services import oom as om

router = APIRouter()


class PressureBumpIn(BaseModel):
    delta_mb: int = 200


class KillIn(BaseModel):
    proc_id: int
    tick_id: int | None = None
    listen: str | None = None


class ThrottleIn(BaseModel):
    mode: str = "开启"
    cap_mb: int = 1024


class ProtectIn(BaseModel):
    proc_id: int
    reason: str = "临时护名"
    expires_at: str | None = None


class ProtectToggleIn(BaseModel):
    id: int
    active: str


class GroupMoveIn(BaseModel):
    proc_id: int
    group_id: int


class WatermarkIn(BaseModel):
    low_pct: float | None = None
    high_pct: float | None = None
    crit_pct: float | None = None


class RulesIn(BaseModel):
    trigger_score: float | None = None
    sort_key: str | None = None
    allow_kill: str | None = None
    throttle_only: str | None = None
    frozen: str | None = None


class NodeIn(BaseModel):
    node_id: int


class InflightIn(BaseModel):
    kind: str = "升压"
    target: str = Field(min_length=1, max_length=64)


class ListenIn(BaseModel):
    mode: str


class TickOpenIn(BaseModel):
    listen: str | None = None


class TickCloseIn(BaseModel):
    id: int
    note: str = "手动收拍"


class TwoTickIn(BaseModel):
    proc_id: int
    proc2_id: int | None = None
    freed_mb: int = 512
    listen: str | None = None
    second_listen: str | None = None


class InflightFinishIn(BaseModel):
    id: int
    success: bool = True


class ReclaimIn(BaseModel):
    freed_mb: int = 512
    proc_id: int | None = None
    outcome: str = "成功"
    tick_id: int | None = None
    listen: str | None = None


@router.get("/压感")
def get_pressure():
    with db() as conn:
        nid = om.active_node_id(conn)
        p = om.get_pressure(conn, nid)
        wm = om.get_watermarks(conn, nid)
        return {"节点": nid, "压感": p, "水位": wm}


@router.post("/压感/加压")
def bump_up(body: PressureBumpIn):
    with db() as conn:
        nid = om.active_node_id(conn)
        p = om.bump_pressure(conn, nid, abs(int(body.delta_mb)))
        om.add_event(conn, nid, "加压", f"+{body.delta_mb}")
        # open half-pressure if crossing trigger
        rules = om.get_rules(conn)
        if p.get("score", 0) >= float(rules.get("trigger_score", 85)):
            conn.execute(
                "INSERT INTO inflight(node_id, kind, target, state, score_at_start, at) VALUES (?,?,?,?,?,?)",
                (nid, "升压", "自动", "进行中", p.get("score", 0), now()),
            )
        om.refresh_verify(conn, nid)
        return {"节点": nid, "压感": p}


@router.post("/压感/降压")
def bump_down(body: PressureBumpIn):
    with db() as conn:
        nid = om.active_node_id(conn)
        p = om.bump_pressure(conn, nid, -abs(int(body.delta_mb)))
        om.add_event(conn, nid, "降压", f"-{body.delta_mb}")
        om.refresh_verify(conn, nid)
        return {"节点": nid, "压感": p}


@router.get("/候选")
def candidates():
    with db() as conn:
        nid = om.active_node_id(conn)
        items = om.list_candidates(conn, nid)
        return {"节点": nid, "候选": items, "压规": om.get_rules(conn)}


@router.get("/处决")
def kill_list():
    with db() as conn:
        nid = om.active_node_id(conn)
        rows = conn.execute(
            "SELECT * FROM kill_log WHERE node_id=? ORDER BY id DESC LIMIT 40", (nid,)
        ).fetchall()
        return {"节点": nid, "回执": [row_dict(r) for r in rows]}


@router.post("/处决")
def do_kill(body: KillIn):
    with db() as conn:
        nid = om.active_node_id(conn)
        try:
            r = om.do_kill(conn, nid, body.proc_id, body.tick_id, body.listen)
        except LookupError as e:
            raise HTTPException(404, str(e))
        r["听法全局"] = om.get_listen(conn)
        return r


@router.get("/限流")
def throttle_get():
    with db() as conn:
        nid = om.active_node_id(conn)
        return {"节点": nid, "限流": om.get_throttle(conn, nid), "压规": om.get_rules(conn)}


@router.post("/限流")
def throttle_set(body: ThrottleIn):
    with db() as conn:
        nid = om.active_node_id(conn)
        conn.execute(
            "UPDATE throttle SET mode=?, cap_mb=?, at=? WHERE node_id=?",
            (body.mode, body.cap_mb, now(), nid),
        )
        if body.mode == "开启":
            conn.execute(
                "UPDATE rules SET throttle_only='是' WHERE id=1"
            )
        om.add_event(conn, nid, "限流", f"{body.mode}|{body.cap_mb}")
        om.refresh_verify(conn, nid)
        return {"节点": nid, "限流": om.get_throttle(conn, nid)}


@router.get("/护名")
def protect_list():
    with db() as conn:
        nid = om.active_node_id(conn)
        rows = conn.execute(
            """
            SELECT pr.*, p.name AS proc_name FROM protect pr
            JOIN procs p ON p.id = pr.proc_id
            WHERE pr.node_id=? ORDER BY pr.id
            """,
            (nid,),
        ).fetchall()
        return {"节点": nid, "护名": [row_dict(r) for r in rows]}


@router.post("/护名")
def protect_add(body: ProtectIn):
    with db() as conn:
        nid = om.active_node_id(conn)
        proc = conn.execute(
            "SELECT id FROM procs WHERE id=? AND node_id=?", (body.proc_id, nid)
        ).fetchone()
        if not proc:
            raise HTTPException(404, "进程不存在")
        conn.execute(
            "INSERT INTO protect(node_id, proc_id, reason, expires_at, active) VALUES (?,?,?,?, '是')",
            (nid, body.proc_id, body.reason, body.expires_at),
        )
        conn.execute("UPDATE procs SET protected='是' WHERE id=?", (body.proc_id,))
        om.add_event(conn, nid, "护名", f"+{body.proc_id}")
        om.refresh_verify(conn, nid)
        return {"结果": "成功"}


@router.post("/护名/切换")
def protect_toggle(body: ProtectToggleIn):
    with db() as conn:
        nid = om.active_node_id(conn)
        row = conn.execute("SELECT * FROM protect WHERE id=? AND node_id=?", (body.id, nid)).fetchone()
        if not row:
            raise HTTPException(404, "护名不存在")
        conn.execute("UPDATE protect SET active=? WHERE id=?", (body.active, body.id))
        if body.active != "是":
            conn.execute("UPDATE procs SET protected='否' WHERE id=?", (row["proc_id"],))
        om.add_event(conn, nid, "护名切换", f"{body.id}->{body.active}")
        om.refresh_verify(conn, nid)
        return {"结果": "成功"}


@router.get("/群组")
def groups_list():
    with db() as conn:
        nid = om.active_node_id(conn)
        groups = conn.execute(
            "SELECT * FROM groups WHERE node_id=? ORDER BY id", (nid,)
        ).fetchall()
        members = conn.execute(
            "SELECT id, name, rss_mb, group_id, alive FROM procs WHERE node_id=? ORDER BY id",
            (nid,),
        ).fetchall()
        return {
            "节点": nid,
            "群组": [row_dict(r) for r in groups],
            "成员": [row_dict(r) for r in members],
        }


@router.post("/群组/迁入")
def group_move(body: GroupMoveIn):
    with db() as conn:
        nid = om.active_node_id(conn)
        g = conn.execute(
            "SELECT id FROM groups WHERE id=? AND node_id=?", (body.group_id, nid)
        ).fetchone()
        if not g:
            raise HTTPException(404, "群组不存在")
        conn.execute(
            "UPDATE procs SET group_id=? WHERE id=? AND node_id=?",
            (body.group_id, body.proc_id, nid),
        )
        om.add_event(conn, nid, "迁群", f"{body.proc_id}->{body.group_id}")
        om.refresh_verify(conn, nid)
        return {"结果": "成功"}


@router.get("/水位")
def watermarks_get():
    with db() as conn:
        nid = om.active_node_id(conn)
        return {"节点": nid, "水位": om.get_watermarks(conn, nid)}


@router.post("/水位")
def watermarks_set(body: WatermarkIn):
    with db() as conn:
        nid = om.active_node_id(conn)
        cur = om.get_watermarks(conn, nid)
        low = body.low_pct if body.low_pct is not None else cur["low_pct"]
        high = body.high_pct if body.high_pct is not None else cur["high_pct"]
        crit = body.crit_pct if body.crit_pct is not None else cur["crit_pct"]
        conn.execute(
            "UPDATE watermarks SET low_pct=?, high_pct=?, crit_pct=? WHERE node_id=?",
            (low, high, crit, nid),
        )
        om.add_event(conn, nid, "改水位", f"{low}/{high}/{crit}")
        om.refresh_verify(conn, nid)
        return {"节点": nid, "水位": om.get_watermarks(conn, nid)}


@router.get("/压规")
def rules_get():
    with db() as conn:
        return {"压规": om.get_rules(conn)}


@router.post("/压规")
def rules_set(body: RulesIn):
    with db() as conn:
        cur = om.get_rules(conn)
        fields = {
            "trigger_score": body.trigger_score if body.trigger_score is not None else cur["trigger_score"],
            "sort_key": body.sort_key if body.sort_key is not None else cur["sort_key"],
            "allow_kill": body.allow_kill if body.allow_kill is not None else cur["allow_kill"],
            "throttle_only": body.throttle_only if body.throttle_only is not None else cur["throttle_only"],
            "frozen": body.frozen if body.frozen is not None else cur["frozen"],
        }
        conn.execute(
            "UPDATE rules SET trigger_score=?, sort_key=?, allow_kill=?, throttle_only=?, frozen=? WHERE id=1",
            (fields["trigger_score"], fields["sort_key"], fields["allow_kill"], fields["throttle_only"], fields["frozen"]),
        )
        om.add_event(conn, om.active_node_id(conn), "改压规", str(fields))
        return {"压规": om.get_rules(conn)}


@router.get("/杀迹")
def events_list():
    with db() as conn:
        nid = om.active_node_id(conn)
        rows = conn.execute(
            "SELECT * FROM events WHERE node_id=? ORDER BY id DESC LIMIT 50", (nid,)
        ).fetchall()
        return {"节点": nid, "杀迹": [row_dict(r) for r in rows]}


@router.get("/半压")
def inflight_list():
    with db() as conn:
        nid = om.active_node_id(conn)
        rows = conn.execute(
            "SELECT * FROM inflight WHERE node_id=? ORDER BY id DESC LIMIT 30", (nid,)
        ).fetchall()
        return {"节点": nid, "半压": [row_dict(r) for r in rows]}


@router.post("/半压")
def inflight_open(body: InflightIn):
    with db() as conn:
        nid = om.active_node_id(conn)
        p = om.get_pressure(conn, nid)
        conn.execute(
            "INSERT INTO inflight(node_id, kind, target, state, score_at_start, at) VALUES (?,?,?,?,?,?)",
            (nid, body.kind, body.target, "进行中", float(p.get("score") or 0), now()),
        )
        om.add_event(conn, nid, "半压开", body.target)
        return {"结果": "成功"}


@router.post("/半压/收口")
def inflight_finish(body: InflightFinishIn):
    with db() as conn:
        nid = om.active_node_id(conn)
        row = conn.execute(
            "SELECT * FROM inflight WHERE id=? AND node_id=?", (body.id, nid)
        ).fetchone()
        if not row:
            raise HTTPException(404, "半压行不存在")
        state = "完成" if body.success else "失败"
        conn.execute("UPDATE inflight SET state=? WHERE id=?", (state, body.id))
        om.add_event(conn, nid, "半压收", f"{body.id}|{state}")
        return {"结果": state}


@router.get("/对读")
def verify_get():
    with db() as conn:
        nid = om.active_node_id(conn)
        om.refresh_verify(conn, nid)
        rows = conn.execute(
            "SELECT * FROM verify_proj WHERE node_id=? ORDER BY id", (nid,)
        ).fetchall()
        return {"节点": nid, "投影": [row_dict(r) for r in rows],
                "听法": om.get_listen(conn), "同拍": om.list_ticks(conn, nid),
                "压感": om.get_pressure(conn, nid)}


@router.get("/急释")
def reclaim_list():
    with db() as conn:
        nid = om.active_node_id(conn)
        rows = conn.execute(
            "SELECT * FROM reclaim_log WHERE node_id=? ORDER BY id DESC LIMIT 30", (nid,)
        ).fetchall()
        return {"节点": nid, "急释": [row_dict(r) for r in rows]}


@router.post("/急释")
def reclaim_do(body: ReclaimIn):
    with db() as conn:
        nid = om.active_node_id(conn)
        try:
            r = om.do_reclaim(conn, nid, body.proc_id, body.freed_mb, body.outcome,
                              body.tick_id, body.listen)
        except LookupError as e:
            raise HTTPException(404, str(e))
        r["听法全局"] = om.get_listen(conn)
        return r


@router.get("/听法")
def listen_get():
    with db() as conn:
        return {"听法": om.get_listen(conn)}


@router.post("/听法")
def listen_set(body: ListenIn):
    with db() as conn:
        try:
            mode = om.set_listen(conn, body.mode)
        except ValueError as e:
            raise HTTPException(400, str(e))
        nid = om.active_node_id(conn)
        om.add_event(conn, nid, "改听法", mode)
        return {"听法": mode}


@router.get("/同拍")
def tick_list():
    with db() as conn:
        nid = om.active_node_id(conn)
        return {"节点": nid, "听法": om.get_listen(conn), "同拍": om.list_ticks(conn, nid)}


@router.post("/同拍")
def tick_open(body: TickOpenIn):
    with db() as conn:
        nid = om.active_node_id(conn)
        listen = body.listen or om.get_listen(conn)
        if listen not in om.LISTEN_MODES:
            raise HTTPException(400, "听法只能是听急释或听处决")
        return {"节点": nid, "同拍": om.open_tick(conn, nid, listen)}


@router.post("/同拍/收拍")
def tick_close(body: TickCloseIn):
    with db() as conn:
        nid = om.active_node_id(conn)
        try:
            return om.close_tick(conn, nid, body.id, body.note)
        except LookupError as e:
            raise HTTPException(404, str(e))


@router.get("/同拍/{tick_id}")
def tick_get(tick_id: int):
    with db() as conn:
        nid = om.active_node_id(conn)
        t = om.get_tick(conn, tick_id)
        if not t or t["node_id"] != nid:
            raise HTTPException(404, "拍不存在")
        return {"节点": nid, "听法": om.get_listen(conn), "同拍": t}


@router.post("/同拍/两拍")
def tick_two_ticks(body: TwoTickIn):
    """连续两拍：第二拍沿用第一拍听法，不得翻听；两拍各自独立结账。"""
    with db() as conn:
        nid = om.active_node_id(conn)
        if not om.get_proc(conn, nid, body.proc_id):
            raise HTTPException(404, "进程不存在")
        listen = body.listen or om.get_listen(conn)
        if body.second_listen and body.second_listen != listen:
            raise HTTPException(400, "第二拍不得翻听")
        r1 = om.do_kill(conn, nid, body.proc_id, None, listen)
        r1["拍"] = "第一拍"
        if body.proc2_id is not None:
            other = om.get_proc(conn, nid, body.proc2_id)
            if not other:
                raise HTTPException(404, "第二靶进程不存在")
            r2 = om.do_reclaim(conn, nid, body.proc2_id, body.freed_mb, "成功", None, listen)
        else:
            r2 = om.do_reclaim(conn, nid, None, body.freed_mb, "成功", None, listen)
        r2["拍"] = "第二拍"
        return {"听": listen, "第一拍": r1, "第二拍": r2,
                "未翻听": body.second_listen is None or body.second_listen == listen,
                "听法全局": om.get_listen(conn)}


@router.get("/节点")
def nodes_list():
    with db() as conn:
        rows = conn.execute("SELECT * FROM nodes ORDER BY id").fetchall()
        return {"节点": [row_dict(r) for r in rows], "当前": om.active_node_id(conn)}


@router.post("/节点/切换")
def nodes_switch(body: NodeIn):
    with db() as conn:
        row = conn.execute("SELECT id FROM nodes WHERE id=?", (body.node_id,)).fetchone()
        if not row:
            raise HTTPException(404, "节点不存在")
        conn.execute("UPDATE nodes SET active='否'")
        conn.execute("UPDATE nodes SET active='是' WHERE id=?", (body.node_id,))
        om.add_event(conn, body.node_id, "切节点", str(body.node_id))
        om.refresh_verify(conn, body.node_id)
        return {"当前": body.node_id}

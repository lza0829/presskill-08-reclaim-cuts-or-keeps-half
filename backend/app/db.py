from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from app.config import DB_PATH


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


@contextmanager
def db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS nodes (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          active TEXT NOT NULL DEFAULT '否'
        );
        CREATE TABLE IF NOT EXISTS pressure (
          node_id INTEGER PRIMARY KEY,
          used_mb INTEGER NOT NULL,
          total_mb INTEGER NOT NULL,
          score REAL NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS procs (
          id INTEGER PRIMARY KEY,
          node_id INTEGER NOT NULL,
          name TEXT NOT NULL,
          rss_mb INTEGER NOT NULL,
          oom_score INTEGER NOT NULL,
          alive TEXT NOT NULL DEFAULT '是',
          group_id INTEGER,
          protected TEXT NOT NULL DEFAULT '否',
          started_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS groups (
          id INTEGER PRIMARY KEY,
          node_id INTEGER NOT NULL,
          name TEXT NOT NULL,
          soft_mb INTEGER NOT NULL,
          hard_mb INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS protect (
          id INTEGER PRIMARY KEY,
          node_id INTEGER NOT NULL,
          proc_id INTEGER NOT NULL,
          reason TEXT NOT NULL,
          expires_at TEXT,
          active TEXT NOT NULL DEFAULT '是'
        );
        CREATE TABLE IF NOT EXISTS watermarks (
          node_id INTEGER PRIMARY KEY,
          low_pct REAL NOT NULL,
          high_pct REAL NOT NULL,
          crit_pct REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS rules (
          id INTEGER PRIMARY KEY CHECK (id = 1),
          trigger_score REAL NOT NULL,
          sort_key TEXT NOT NULL,
          allow_kill TEXT NOT NULL DEFAULT '是',
          throttle_only TEXT NOT NULL DEFAULT '否',
          frozen TEXT NOT NULL DEFAULT '否'
        );
        CREATE TABLE IF NOT EXISTS throttle (
          node_id INTEGER PRIMARY KEY,
          mode TEXT NOT NULL,
          cap_mb INTEGER NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS kill_log (
          id INTEGER PRIMARY KEY,
          node_id INTEGER NOT NULL,
          proc_id INTEGER,
          proc_name TEXT NOT NULL,
          result TEXT NOT NULL,
          score_seen REAL NOT NULL,
          tick_id TEXT NOT NULL DEFAULT '',
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS reclaim_log (
          id INTEGER PRIMARY KEY,
          node_id INTEGER NOT NULL,
          freed_mb INTEGER NOT NULL,
          result TEXT NOT NULL,
          tick_id TEXT NOT NULL DEFAULT '',
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS inflight (
          id INTEGER PRIMARY KEY,
          node_id INTEGER NOT NULL,
          kind TEXT NOT NULL,
          target TEXT NOT NULL,
          state TEXT NOT NULL,
          score_at_start REAL NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY,
          node_id INTEGER NOT NULL,
          kind TEXT NOT NULL,
          detail TEXT NOT NULL DEFAULT '',
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS verify_proj (
          id INTEGER PRIMARY KEY,
          node_id INTEGER NOT NULL,
          kind TEXT NOT NULL,
          projection TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS listen_ctl (
          id INTEGER PRIMARY KEY CHECK (id = 1),
          mode TEXT NOT NULL DEFAULT '听急释'
        );
        CREATE TABLE IF NOT EXISTS ticks (
          id INTEGER PRIMARY KEY,
          tick_id TEXT NOT NULL DEFAULT '',
          node_id INTEGER NOT NULL,
          proc_id INTEGER,
          proc_name TEXT NOT NULL DEFAULT '',
          reclaim_proc_id INTEGER,
          reclaim_proc_name TEXT NOT NULL DEFAULT '',
          listen TEXT NOT NULL,
          bag TEXT NOT NULL DEFAULT '配对袋',
          alive_before TEXT NOT NULL DEFAULT '无靶',
          alive_after TEXT NOT NULL DEFAULT '无靶',
          usage_before INTEGER NOT NULL DEFAULT 0,
          usage_after INTEGER NOT NULL DEFAULT 0,
          score_before REAL NOT NULL DEFAULT 0,
          score_after REAL NOT NULL DEFAULT 0,
          kill_attempted TEXT NOT NULL DEFAULT '否',
          kill_state TEXT NOT NULL DEFAULT '未按',
          kill_result TEXT NOT NULL DEFAULT '未按',
          kill_ok TEXT NOT NULL DEFAULT '否',
          reclaim_attempted TEXT NOT NULL DEFAULT '否',
          reclaim_state TEXT NOT NULL DEFAULT '未按',
          reclaim_result TEXT NOT NULL DEFAULT '未按',
          reclaim_ok TEXT NOT NULL DEFAULT '否',
          order_mark TEXT NOT NULL DEFAULT '同拍',
          kill_freed_mb INTEGER NOT NULL DEFAULT 0,
          reclaim_freed_mb INTEGER NOT NULL DEFAULT 0,
          interrupted TEXT NOT NULL DEFAULT '否',
          contradiction TEXT NOT NULL DEFAULT '',
          verdict TEXT NOT NULL DEFAULT '',
          trail TEXT NOT NULL DEFAULT '',
          resolved TEXT NOT NULL DEFAULT '否',
          at TEXT NOT NULL,
          closed_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_ticks_open ON ticks(node_id, proc_id, resolved);
        """
    )
    migrate(conn)
    ensure_ctl(conn)


def ensure_ctl(conn: sqlite3.Connection) -> None:
    conn.execute("INSERT OR IGNORE INTO listen_ctl(id, mode) VALUES (1, '听急释')")


def migrate(conn: sqlite3.Connection) -> None:
    for table in ("kill_log", "reclaim_log"):
        cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        if "tick_id" not in cols:
            conn.execute(
                f"ALTER TABLE {table} ADD COLUMN tick_id TEXT NOT NULL DEFAULT ''"
            )

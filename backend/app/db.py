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
        CREATE TABLE IF NOT EXISTS devices (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          local_ms INTEGER NOT NULL,
          drift_ppm INTEGER NOT NULL DEFAULT 0,
          sync_state TEXT NOT NULL DEFAULT '空闲',
          note TEXT
        );
        CREATE TABLE IF NOT EXISTS sources (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          reachable INTEGER NOT NULL DEFAULT 1,
          offset_ms INTEGER NOT NULL DEFAULT 0,
          weight INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS sync_tickets (
          id INTEGER PRIMARY KEY,
          device_id INTEGER NOT NULL,
          source_id INTEGER NOT NULL,
          mode TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT '在途',
          target_ms INTEGER NOT NULL,
          locked_offset_ms INTEGER,
          opened_at TEXT NOT NULL,
          closed_at TEXT,
          closed_local_ms INTEGER,
          detail TEXT,
          FOREIGN KEY(device_id) REFERENCES devices(id),
          FOREIGN KEY(source_id) REFERENCES sources(id)
        );
        CREATE TABLE IF NOT EXISTS step_runs (
          id INTEGER PRIMARY KEY,
          ticket_id INTEGER NOT NULL,
          before_ms INTEGER NOT NULL,
          after_ms INTEGER NOT NULL,
          at TEXT NOT NULL,
          result TEXT NOT NULL,
          FOREIGN KEY(ticket_id) REFERENCES sync_tickets(id)
        );
        CREATE TABLE IF NOT EXISTS slew_runs (
          id INTEGER PRIMARY KEY,
          ticket_id INTEGER NOT NULL,
          rate_ppm INTEGER NOT NULL,
          remain_ms INTEGER NOT NULL,
          apply_ms INTEGER NOT NULL DEFAULT 0,
          delta_ms INTEGER NOT NULL DEFAULT 0,
          branch TEXT NOT NULL DEFAULT '',
          overshoot INTEGER NOT NULL DEFAULT 0,
          local_after_ms INTEGER,
          at TEXT NOT NULL,
          result TEXT NOT NULL,
          FOREIGN KEY(ticket_id) REFERENCES sync_tickets(id)
        );
        CREATE TABLE IF NOT EXISTS write_stamps (
          id INTEGER PRIMARY KEY,
          device_id INTEGER NOT NULL,
          ticket_id INTEGER,
          stamp_ms INTEGER NOT NULL,
          follow TEXT NOT NULL,
          at TEXT NOT NULL,
          payload TEXT,
          FOREIGN KEY(device_id) REFERENCES devices(id),
          FOREIGN KEY(ticket_id) REFERENCES sync_tickets(id)
        );
        CREATE TABLE IF NOT EXISTS drift_rows (
          id INTEGER PRIMARY KEY,
          device_id INTEGER NOT NULL,
          ticket_id INTEGER,
          status TEXT NOT NULL DEFAULT '待核',
          gap_ms INTEGER NOT NULL,
          at TEXT NOT NULL,
          note TEXT,
          FOREIGN KEY(device_id) REFERENCES devices(id)
        );
        CREATE TABLE IF NOT EXISTS align_bucket (
          id INTEGER PRIMARY KEY,
          kind TEXT NOT NULL,
          ref_id INTEGER NOT NULL,
          projection TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS clock_rules (
          id INTEGER PRIMARY KEY CHECK (id = 1),
          default_mode TEXT NOT NULL DEFAULT '缓变',
          step_threshold_ms INTEGER NOT NULL DEFAULT 5000,
          slew_rate_ppm INTEGER NOT NULL DEFAULT 200,
          stamp_follow TEXT NOT NULL DEFAULT '跟新钟'
        );
        """
    )


# 旧库幂等补列：CREATE TABLE IF NOT EXISTS 不会改已存在的表结构。
_SLEW_COLUMNS = {
    "apply_ms": "INTEGER NOT NULL DEFAULT 0",
    "delta_ms": "INTEGER NOT NULL DEFAULT 0",
    "branch": "TEXT NOT NULL DEFAULT ''",
    "overshoot": "INTEGER NOT NULL DEFAULT 0",
    # 拧后 local 快照：让每条超拧回执自带「remain == target - local」可独立核对，
    # 不随设备后来被别的单拧动而误报。
    "local_after_ms": "INTEGER",
}

_TICKET_COLUMNS = {
    # 收口时 local 快照：收口不清账，收口当下的 remain 必须留在账上可核。
    "closed_local_ms": "INTEGER",
}


def migrate(conn: sqlite3.Connection) -> None:
    existing = {r["name"] for r in conn.execute("PRAGMA table_info(slew_runs)").fetchall()}
    for name, decl in _SLEW_COLUMNS.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE slew_runs ADD COLUMN {name} {decl}")
    tcols = {r["name"] for r in conn.execute("PRAGMA table_info(sync_tickets)").fetchall()}
    for name, decl in _TICKET_COLUMNS.items():
        if name not in tcols:
            conn.execute(f"ALTER TABLE sync_tickets ADD COLUMN {name} {decl}")

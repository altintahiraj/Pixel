"""SQLite store (standard library sqlite3 only). Replaces data/state.json.

data/pixel.db is created on first use (PIXEL_DB overrides the path; tests use a throwaway file).
On creation the 10 real cases from data/tracker.csv and data/evidence.json are loaded and their facts
extracted once (the extractor's answers are stored in `facts`, so the LLM is asked once per message).

Tables
  cases               one row per person (real or synthetic=1)
  evidence            messages: extracted text and metadata only; uploaded files live in data/uploads/
  facts               extracted facts with their exact quotes (receipts)
  milestones          latest computed milestones per case (refreshed after every change)
  target_adjustments  target date changes made by the user, with the required reason
  validations         technical-owner validations recorded by the user, with their source
  actions             proposed follow-ups with stable ids, and the user's decisions
  audit_log           who did what, when, with source ids
  briefs              cached Progress Brief per case, regenerated when the person's evidence changes
Project documents are never stored: only folder references (doc_location facts).
"""
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from app import data

ROOT = Path(__file__).resolve().parent.parent
UPLOADS = ROOT / "data" / "uploads"
USER = "Business Owner"

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
  case_id TEXT PRIMARY KEY, employee TEXT NOT NULL, start_date TEXT, movement TEXT, project TEXT,
  manager TEXT, role TEXT, tracker_status TEXT, last_update TEXT, synthetic INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS cases_synthetic ON cases(synthetic);
CREATE INDEX IF NOT EXISTS cases_project ON cases(project);

CREATE TABLE IF NOT EXISTS evidence (
  evidence_id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
  type TEXT NOT NULL, from_role TEXT, to_role TEXT, date TEXT NOT NULL, subject TEXT, text TEXT NOT NULL,
  file_path TEXT, added_by TEXT, added_at TEXT,
  extracted INTEGER NOT NULL DEFAULT 0, needs_review INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS evidence_case ON evidence(case_id);

CREATE TABLE IF NOT EXISTS facts (
  fact_id TEXT PRIMARY KEY, evidence_id TEXT NOT NULL REFERENCES evidence(evidence_id) ON DELETE CASCADE,
  case_id TEXT NOT NULL, type TEXT NOT NULL, subject TEXT, value TEXT, quote TEXT NOT NULL, date TEXT);
CREATE INDEX IF NOT EXISTS facts_case ON facts(case_id);

CREATE TABLE IF NOT EXISTS milestones (
  case_id TEXT NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE, milestone_id TEXT NOT NULL, name TEXT,
  expected_date TEXT, reached_date TEXT, status TEXT, source_ids TEXT, quote TEXT, self_reported INTEGER,
  as_of TEXT, updated_at TEXT, PRIMARY KEY (case_id, milestone_id));

CREATE TABLE IF NOT EXISTS target_adjustments (
  id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
  new_date TEXT NOT NULL, previous_date TEXT, reason TEXT NOT NULL, at TEXT NOT NULL, by TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS targets_case ON target_adjustments(case_id);

CREATE TABLE IF NOT EXISTS validations (
  id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
  level TEXT NOT NULL, source_id TEXT NOT NULL, note TEXT, at TEXT NOT NULL, by TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS validations_case ON validations(case_id);

CREATE TABLE IF NOT EXISTS actions (
  action_id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
  seq INTEGER NOT NULL, signature TEXT NOT NULL, kind TEXT, action TEXT, owner_role TEXT, owner_name TEXT,
  due_date TEXT, reason TEXT, flag_ids TEXT, draft_text TEXT, edited_text TEXT,
  state TEXT NOT NULL DEFAULT 'proposed', still_needed INTEGER NOT NULL DEFAULT 1,
  decided_at TEXT, decided_by TEXT, created_at TEXT, updated_at TEXT);
CREATE INDEX IF NOT EXISTS actions_case ON actions(case_id);

CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT NOT NULL, at TEXT NOT NULL, actor TEXT NOT NULL,
  event TEXT NOT NULL, detail TEXT, source_ids TEXT);
CREATE INDEX IF NOT EXISTS audit_case ON audit_log(case_id);

CREATE TABLE IF NOT EXISTS briefs (
  case_id TEXT PRIMARY KEY REFERENCES cases(case_id) ON DELETE CASCADE, evidence_sig TEXT NOT NULL,
  payload TEXT NOT NULL, created_at TEXT NOT NULL);
"""

CASE_COLS = ("case_id", "employee", "start_date", "movement", "project", "manager", "role",
             "tracker_status", "last_update", "synthetic")
_ready: set[str] = set()
_lock = threading.Lock()


def path() -> Path:
    return Path(os.getenv("PIXEL_DB") or ROOT / "data" / "pixel.db")


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _connect(p: Path) -> sqlite3.Connection:
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p, check_same_thread=False, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def session():
    """One connection per request; creates the database on first use. Commits on success."""
    p = path()
    with _lock:
        if str(p) not in _ready or not p.exists():
            conn = _connect(p)
            try:
                init(conn)
                conn.commit()
            finally:
                conn.close()
            _ready.add(str(p))
    conn = _connect(p)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    if not conn.execute("SELECT 1 FROM cases WHERE synthetic = 0 LIMIT 1").fetchone():
        load_real_cases(conn)
        from app import pipeline                       # late import: pipeline imports this module
        pipeline.refresh_all(conn)                     # store the first actions (stable ids) and milestones


def load_real_cases(conn: sqlite3.Connection) -> None:
    for case in data.tracker().values():
        add_case(conn, {**case, "role": None}, synthetic=False)
    for ev in data.evidence_all():
        add_evidence(conn, ev)
    extract_pending(conn)


# ---------- writes ----------

def add_case(conn, case: dict, synthetic: bool) -> None:
    row = {**{k: case.get(k) for k in CASE_COLS}, "synthetic": 1 if synthetic else 0}
    conn.execute(f"INSERT INTO cases ({', '.join(CASE_COLS)}) VALUES ({', '.join('?' * len(CASE_COLS))})",
                 [row[k] for k in CASE_COLS])


def add_evidence(conn, ev: dict, facts: list[dict] | None = None, added_by: str | None = None,
                 file_path: str | None = None) -> None:
    """Store one message. With `facts` (synthetic data) they are stored as given and no LLM is asked."""
    conn.execute("INSERT INTO evidence (evidence_id, case_id, type, from_role, to_role, date, subject, text, "
                 "file_path, added_by, added_at, extracted) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 (ev["evidence_id"], ev["case_id"], ev.get("type", "email"), ev.get("from_role"), ev.get("to_role"),
                  ev["date"], ev.get("subject"), ev["text"], file_path, added_by, now() if added_by else None,
                  1 if facts is not None else 0))
    if facts is not None:
        store_facts(conn, ev, facts, needs_review=False)


def store_facts(conn, ev: dict, facts: list[dict], needs_review: bool) -> None:
    conn.executemany("INSERT OR REPLACE INTO facts (fact_id, evidence_id, case_id, type, subject, value, quote, date) "
                     "VALUES (?,?,?,?,?,?,?,?)",
                     [(f["fact_id"], ev["evidence_id"], ev["case_id"], f["type"], f["subject"], f["value"], f["quote"],
                       f.get("date") or ev["date"]) for f in facts])
    conn.execute("UPDATE evidence SET extracted = 1, needs_review = ? WHERE evidence_id = ?",
                 (1 if needs_review else 0, ev["evidence_id"]))


def extract_pending(conn) -> None:
    """Run the Evidence Extractor once for every message that has not been extracted yet."""
    from app.agents import extractor
    for row in conn.execute("SELECT * FROM evidence WHERE extracted = 0 ORDER BY date, rowid").fetchall():
        ev = dict(row)
        report = extractor.extract_with_report(ev)
        store_facts(conn, ev, report["facts"], needs_review=bool(report.get("error")))


def next_evidence_id(conn) -> str:
    rows = conn.execute("SELECT evidence_id FROM evidence WHERE evidence_id GLOB 'EV-[0-9]*'").fetchall()
    n = max((int(r[0][3:]) for r in rows), default=0) + 1
    return f"EV-{n:03d}"


def add_target(conn, case_id: str, new_date: str, previous_date: str | None, reason: str, by: str = USER) -> None:
    conn.execute("INSERT INTO target_adjustments (case_id, new_date, previous_date, reason, at, by) VALUES (?,?,?,?,?,?)",
                 (case_id, new_date, previous_date, reason, now(), by))


def add_validation(conn, case_id: str, level: str, source_id: str, note: str | None, by: str = USER) -> None:
    conn.execute("INSERT INTO validations (case_id, level, source_id, note, at, by) VALUES (?,?,?,?,?,?)",
                 (case_id, level, source_id, note, now(), by))


def audit(conn, case_id: str, actor: str, event: str, detail: str, source_ids=()) -> None:
    conn.execute("INSERT INTO audit_log (case_id, at, actor, event, detail, source_ids) VALUES (?,?,?,?,?,?)",
                 (case_id, now(), actor, event, detail, json.dumps(list(source_ids))))


def audit_for(conn, case_id: str) -> list[dict]:
    rows = conn.execute("SELECT at, actor, event, detail, source_ids FROM audit_log WHERE case_id = ? ORDER BY id",
                        (case_id,)).fetchall()
    return [{**dict(r), "source_ids": json.loads(r["source_ids"] or "[]")} for r in rows]


def save_actions(conn, case_id: str, actions: list[dict]) -> None:
    """Keep proposed actions with stable ids; decisions already taken are never overwritten."""
    t = now()
    for a in actions:
        conn.execute(
            "INSERT INTO actions (action_id, case_id, seq, signature, kind, action, owner_role, owner_name, due_date, "
            "reason, flag_ids, draft_text, state, still_needed, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(action_id) DO UPDATE SET reason = excluded.reason, flag_ids = excluded.flag_ids, "
            "draft_text = excluded.draft_text, owner_name = excluded.owner_name, "
            "still_needed = excluded.still_needed, updated_at = excluded.updated_at",
            (a["action_id"], case_id, a["seq"], a["signature"], a.get("kind"), a["action"], a["owner_role"],
             a.get("owner_name"), a["due_date"], a["reason"], json.dumps(a["flag_ids"]), a.get("generated_draft") or a["draft_text"],
             a["state"], 1 if a.get("still_needed", True) else 0, t, t))


def decide_action(conn, action_id: str, state: str, edited_text: str | None, by: str = USER) -> None:
    conn.execute("UPDATE actions SET state = ?, edited_text = COALESCE(?, edited_text), decided_at = ?, decided_by = ? "
                 "WHERE action_id = ?", (state, edited_text, now(), by, action_id))


def action_case(conn, action_id: str) -> str | None:
    row = conn.execute("SELECT case_id FROM actions WHERE action_id = ?", (action_id,)).fetchone()
    return row[0] if row else None


def save_milestones(conn, case_id: str, milestones: list[dict], as_of: str) -> None:
    t = now()
    conn.executemany(
        "INSERT OR REPLACE INTO milestones (case_id, milestone_id, name, expected_date, reached_date, status, "
        "source_ids, quote, self_reported, as_of, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [(case_id, m["id"], m["name"], m["expected_date"], m["reached_date"], m["status"], json.dumps(m["source_ids"]),
          m["quote"], 1 if m["self_reported"] else 0, as_of, t) for m in milestones])


def get_brief(conn, case_id: str, sig: str) -> dict | None:
    row = conn.execute("SELECT payload FROM briefs WHERE case_id = ? AND evidence_sig = ?", (case_id, sig)).fetchone()
    return json.loads(row[0]) if row else None


def save_brief(conn, case_id: str, sig: str, payload: dict) -> None:
    conn.execute("INSERT OR REPLACE INTO briefs (case_id, evidence_sig, payload, created_at) VALUES (?,?,?,?)",
                 (case_id, sig, json.dumps(payload), now()))


def delete_synthetic(conn) -> int:
    n = conn.execute("SELECT COUNT(*) FROM cases WHERE synthetic = 1").fetchone()[0]
    for table in ("facts", "audit_log"):
        conn.execute(f"DELETE FROM {table} WHERE case_id IN (SELECT case_id FROM cases WHERE synthetic = 1)")
    conn.execute("DELETE FROM cases WHERE synthetic = 1")      # cascades to evidence, actions, ...
    return n


# ---------- reads ----------

def case_ids(conn, synthetic: bool | None = None) -> list[str]:
    sql, args = "SELECT case_id FROM cases", ()
    if synthetic is not None:
        sql, args = sql + " WHERE synthetic = ?", (1 if synthetic else 0,)
    return [r[0] for r in conn.execute(sql + " ORDER BY synthetic, case_id", args)]


def exists(conn, case_id: str) -> bool:
    return conn.execute("SELECT 1 FROM cases WHERE case_id = ?", (case_id,)).fetchone() is not None


def bundles(conn, ids: list[str] | None = None) -> dict[str, dict]:
    """Everything the pipeline needs, for many cases, in one query per table."""
    where, args = "", ()
    if ids is not None:
        if not ids:
            return {}
        where = f" WHERE case_id IN ({', '.join('?' * len(ids))})"
        args = tuple(ids)
    if conn.execute(f"SELECT 1 FROM evidence{where}{' AND' if where else ' WHERE'} extracted = 0 LIMIT 1", args).fetchone():
        extract_pending(conn)
    out = {r["case_id"]: dict(case={k: r[k] for k in CASE_COLS}, evidence=[], facts={}, validations=[],
                              targets=[], actions=[])
           for r in conn.execute(f"SELECT * FROM cases{where}", args)}
    for r in conn.execute(f"SELECT * FROM evidence{where} ORDER BY date, rowid", args):
        e = dict(r)
        out[e["case_id"]]["evidence"].append(e)
    for r in conn.execute(f"SELECT * FROM facts{where} ORDER BY rowid", args):
        out[r["case_id"]]["facts"].setdefault(r["evidence_id"], []).append(
            {k: r[k] for k in ("fact_id", "type", "subject", "value", "quote", "date")} | {"source_id": r["evidence_id"]})
    for r in conn.execute(f"SELECT * FROM validations{where} ORDER BY id", args):
        out[r["case_id"]]["validations"].append(dict(r))
    for r in conn.execute(f"SELECT * FROM target_adjustments{where} ORDER BY id", args):
        out[r["case_id"]]["targets"].append(dict(r))
    for r in conn.execute(f"SELECT * FROM actions{where} ORDER BY seq", args):
        out[r["case_id"]]["actions"].append({**dict(r), "flag_ids": json.loads(r["flag_ids"] or "[]")})
    return out

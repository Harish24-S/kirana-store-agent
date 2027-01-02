"""Shared SQLite access for all Kirana Saathi MCP servers."""
import json
import os
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def db_path() -> Path:
    p = Path(os.getenv("DB_PATH", "data/kirana.db"))
    return p if p.is_absolute() else ROOT / p  # relative paths resolve from project root


def _dict_factory(cursor, row):
    return {col[0]: row[i] for i, col in enumerate(cursor.description)}


def _use_wal(conn: sqlite3.Connection) -> None:
    """WAL: readers and one writer can work at the same time. The mode is stored in the file, so this switches once.
    The switch itself ignores busy_timeout, so wait here if another process is switching or writing."""
    deadline = time.monotonic() + 5
    while True:
        try:
            if conn.execute("PRAGMA journal_mode").fetchone()["journal_mode"] != "wal":
                conn.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.02)


def get_conn() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = _dict_factory
    conn.execute("PRAGMA busy_timeout = 5000")  # wait up to 5 s for another writer instead of "database is locked"
    _use_wal(conn)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS suppliers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    phone TEXT,
    categories TEXT,             -- comma-separated
    spoken_hi TEXT               -- the name people use, in Devanagari: "गुप्ता"
);
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    brand TEXT,
    category TEXT,
    unit TEXT,
    price REAL NOT NULL,
    stock INTEGER NOT NULL DEFAULT 0,
    reorder_level INTEGER NOT NULL DEFAULT 5,
    reorder_qty INTEGER NOT NULL DEFAULT 20,
    supplier_id INTEGER REFERENCES suppliers(id),
    aliases TEXT,                -- comma-separated, Roman script
    aliases_hi TEXT,             -- comma-separated, Devanagari
    spoken_hi TEXT,              -- how the agent says the product in Hindi
    call_name TEXT               -- what people call it, for a short list: "Good Day"
);
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    phone TEXT,
    notes TEXT,
    spoken_hi TEXT,              -- first name in Devanagari, for the Hindi voice
    added_at TEXT,               -- when the name was given at the counter; NULL = there from the start
    added_by TEXT                -- a hash of the browser that gave it; NULL = everybody may see the name
);
CREATE TABLE IF NOT EXISTS bills (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER REFERENCES customers(id),
    status TEXT NOT NULL CHECK (status IN ('draft', 'confirmed')),
    items_json TEXT NOT NULL,
    total REAL NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS purchases (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER REFERENCES customers(id),
    bill_id INTEGER REFERENCES bills(id),
    product_id INTEGER REFERENCES products(id),
    qty INTEGER NOT NULL,
    price REAL NOT NULL,
    purchased_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS bill_effects (       -- what a confirmed bill has already done, so a retry does it once
    bill_id INTEGER NOT NULL REFERENCES bills(id),
    effect TEXT NOT NULL,        -- deduct_stock | record_purchase | draft_reorder_message | create_customer:<name>
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    PRIMARY KEY (bill_id, effect)
);
CREATE TABLE IF NOT EXISTS reorder_drafts (
    id INTEGER PRIMARY KEY,
    supplier_id INTEGER REFERENCES suppliers(id),
    message TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'sent')),
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS missed_demand (      -- a customer asked for an out-of-stock product
    id INTEGER PRIMARY KEY,
    customer_id INTEGER REFERENCES customers(id),
    product_id INTEGER REFERENCES products(id),
    substitute_id INTEGER REFERENCES products(id),  -- what they took instead
    order_ref TEXT,              -- one row per product and order; NULL = seeded, or from the Streamlit app
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS requested_items (    -- a customer asked for a grocery that the shop does not keep
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,          -- lowercase, one spelling per item: "colgate"
    customer_id INTEGER REFERENCES customers(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
"""

TABLES = ["requested_items", "bill_effects", "missed_demand", "reorder_drafts", "purchases", "bills", "customers", "products", "suppliers"]


ADDED_COLUMNS = [  # columns that databases made by older versions lack
    ("reorder_drafts", "status", "TEXT NOT NULL DEFAULT 'draft'"),
    ("products", "aliases_hi", "TEXT"),
    ("products", "spoken_hi", "TEXT"),
    ("products", "call_name", "TEXT"),
    ("customers", "spoken_hi", "TEXT"),
    ("suppliers", "spoken_hi", "TEXT"),
    ("missed_demand", "order_ref", "TEXT"),
    ("customers", "added_at", "TEXT"),
    ("customers", "added_by", "TEXT"),
]


def init_schema(conn: sqlite3.Connection | None = None) -> None:
    own = conn is None
    conn = conn or get_conn()
    conn.executescript(SCHEMA)
    conn.execute("BEGIN IMMEDIATE")  # several servers may start on an old DB at the same time
    for table, col, ddl in ADDED_COLUMNS:
        cols = {r["name"] if isinstance(r, dict) else r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if col not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_miss_per_order ON missed_demand (order_ref, product_id)")
    conn.commit()
    if own:
        conn.close()


def drop_all(conn: sqlite3.Connection) -> None:
    for t in TABLES:  # children first, for foreign keys
        conn.execute(f"DROP TABLE IF EXISTS {t}")
    conn.commit()


def run_effect(bill_id: int | None, effect: str, work: Callable[[sqlite3.Connection], dict],
               succeeded: Callable[[dict], bool] = lambda r: bool(r.get("ok"))) -> dict:
    """Run work(conn) in one write transaction. With a bill_id it happens once per (bill_id, effect): the result is
    stored in bill_effects in that same transaction, and a repeat call returns it with "repeated": true.
    A result that did not succeed is rolled back and not stored, so it can be tried again."""
    conn = get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")  # lock first, so the "already done?" check and the work are atomic
        if bill_id is not None:
            if not conn.execute("SELECT 1 FROM bills WHERE id = ?", (bill_id,)).fetchone():
                return {"ok": False, "error": f"bill_id {bill_id} not found"}
            done = conn.execute("SELECT result_json FROM bill_effects WHERE bill_id = ? AND effect = ?",
                                (bill_id, effect)).fetchone()
            if done:
                return {**json.loads(done["result_json"]), "repeated": True}
        result = work(conn)
        if succeeded(result):
            if bill_id is not None:
                conn.execute("INSERT INTO bill_effects (bill_id, effect, result_json) VALUES (?, ?, ?)",
                             (bill_id, effect, json.dumps(result, ensure_ascii=False)))
            conn.commit()
        return result
    finally:
        conn.close()  # anything not committed is rolled back


def walk_in_customer_id() -> int:
    """Walk-ins share one 'Walk-in' customer row (created on first use) so their bills have a customer_id."""
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM customers WHERE name = 'Walk-in' LIMIT 1").fetchone()
        if row:
            return row["id"]
        return conn.execute("INSERT INTO customers (name, notes) VALUES ('Walk-in', 'walk-in counter customer')").lastrowid

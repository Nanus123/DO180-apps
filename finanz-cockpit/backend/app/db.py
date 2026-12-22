"""SQLite storage. Every user-owned row carries profile_id and is only read through it."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config

# table -> column -> type. Drives both the schema and the generic records API.
RECORD_TABLES: dict[str, dict[str, type]] = {
    "income": {
        "year": int, "kind": str, "employer": str, "gross": float, "net": float,
        "bvg_contrib": float, "bonus": float, "note": str,
    },
    "transactions": {
        "date": str, "description": str, "amount": float, "category": str, "account": str,
    },
    "assets": {
        "kind": str, "name": str, "value": float, "as_of": str, "buyin_potential": float,
        "annual_contribution": float, "note": str,
    },
    "holdings": {
        "isin": str, "symbol": str, "tv_symbol": str, "name": str, "quantity": float,
        "cost_price": float, "currency": str, "asset_class": str, "buy_date": str,
        # From a tax statement: its date and the official value of one unit in CHF.
        "as_of": str, "statement_price": float, "quotation": str, "valor": str,
    },
    "insurances": {
        "kind": str, "provider": str, "premium_year": float, "franchise": float,
        "insured": str, "note": str,
    },
    "deductions": {"year": int, "kind": str, "amount": float, "note": str},
    "watchlist": {"symbol": str, "name": str, "tv_symbol": str, "note": str},
}

_SQL_TYPE = {int: "INTEGER", float: "REAL", str: "TEXT"}

_BASE_SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, pw_hash BLOB NOT NULL, pw_salt BLOB NOT NULL,
  facts TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY, profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
  expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS documents (
  id INTEGER PRIMARY KEY, profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
  filename TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL, doc_type TEXT DEFAULT 'unknown',
  status TEXT NOT NULL, method TEXT DEFAULT '', message TEXT DEFAULT '', text TEXT DEFAULT '',
  extracted TEXT DEFAULT '{}', warnings TEXT DEFAULT '[]', replaced TEXT DEFAULT '[]', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS doc_chunks (
  id INTEGER PRIMARY KEY, document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  profile_id INTEGER NOT NULL, text TEXT NOT NULL, embedding BLOB);
CREATE TABLE IF NOT EXISTS chat_messages (
  id INTEGER PRIMARY KEY, profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
  role TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS category_memory (
  profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
  description TEXT NOT NULL, category TEXT NOT NULL, PRIMARY KEY (profile_id, description));
CREATE TABLE IF NOT EXISTS prices (
  symbol TEXT NOT NULL, date TEXT NOT NULL, open REAL, high REAL, low REAL, close REAL, volume REAL,
  source TEXT NOT NULL, PRIMARY KEY (symbol, date));
CREATE TABLE IF NOT EXISTS quotes (
  symbol TEXT PRIMARY KEY, price REAL, currency TEXT, source TEXT, fetched_at TEXT, extra TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS net_log (
  id INTEGER PRIMARY KEY, at TEXT NOT NULL, host TEXT NOT NULL, url TEXT NOT NULL, status TEXT NOT NULL);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def session():
    conn = connect()
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init() -> None:
    config.ensure_dirs()
    with session() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(_BASE_SCHEMA)
        for table, cols in RECORD_TABLES.items():
            col_sql = ", ".join(f"{name} {_SQL_TYPE[t]}" for name, t in cols.items())
            conn.execute(
                f"CREATE TABLE IF NOT EXISTS {table} (id INTEGER PRIMARY KEY, "
                "profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE, "
                "document_id INTEGER, source TEXT NOT NULL DEFAULT 'manual', "
                f"{col_sql}, created_at TEXT NOT NULL)"
            )
            # Databases created by an earlier version get the newer columns.
            present = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            for name, typ in cols.items():
                if name not in present:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {_SQL_TYPE[typ]}")


def clean_record(table: str, data: dict) -> dict:
    """Keep only known columns and coerce types. Empty values become NULL."""
    spec = RECORD_TABLES[table]
    out = {}
    for key, typ in spec.items():
        if key not in data:
            continue
        value = data[key]
        if value is None or value == "":
            out[key] = None
        elif typ is str:
            out[key] = str(value).strip()[:500]
        else:
            if isinstance(value, str):
                value = value.replace("'", "").replace("’", "").replace(" ", "")
            out[key] = typ(float(value))
    return out


def insert(conn, table: str, profile_id: int, data: dict, source="manual", document_id=None) -> int:
    row = clean_record(table, data)
    row.update(profile_id=profile_id, source=source, document_id=document_id, created_at=now())
    cols = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    return conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(row.values())).lastrowid


def rows(conn, table: str, profile_id: int, order: str = "id") -> list[dict]:
    return [dict(r) for r in conn.execute(f"SELECT * FROM {table} WHERE profile_id = ? ORDER BY {order}", (profile_id,))]


def facts(conn, profile_id: int) -> dict:
    row = conn.execute("SELECT facts FROM profiles WHERE id = ?", (profile_id,)).fetchone()
    return json.loads(row["facts"]) if row else {}


def save_facts(conn, profile_id: int, value: dict) -> None:
    conn.execute("UPDATE profiles SET facts = ? WHERE id = ?", (json.dumps(value), profile_id))

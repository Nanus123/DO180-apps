"""Local profiles with password login. Sessions are random tokens stored hashed."""
import hashlib
import hmac
import secrets
import time

from fastapi import Cookie, HTTPException

from . import db

SESSION_SECONDS = 12 * 3600
COOKIE = "fc_session"
_failures: dict[str, list[float]] = {}


def hash_password(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)


def create_profile(name: str, password: str) -> int:
    name = name.strip()
    if not name or len(password) < 6:
        raise HTTPException(400, "Name required and password needs at least 6 characters.")
    salt = secrets.token_bytes(16)
    with db.session() as conn:
        if conn.execute("SELECT 1 FROM profiles WHERE lower(name) = lower(?)", (name,)).fetchone():
            raise HTTPException(409, "A profile with this name already exists.")
        return conn.execute(
            "INSERT INTO profiles (name, pw_hash, pw_salt, created_at) VALUES (?,?,?,?)",
            (name, hash_password(password, salt), salt, db.now()),
        ).lastrowid


def verify(profile_id: int, password: str) -> bool:
    key = str(profile_id)
    recent = [t for t in _failures.get(key, []) if time.time() - t < 300]
    if len(recent) >= 8:
        raise HTTPException(429, "Too many failed attempts. Wait five minutes.")
    with db.session() as conn:
        row = conn.execute("SELECT pw_hash, pw_salt FROM profiles WHERE id = ?", (profile_id,)).fetchone()
    ok = bool(row) and hmac.compare_digest(row["pw_hash"], hash_password(password, row["pw_salt"]))
    if not ok:
        _failures[key] = recent + [time.time()]
    return ok


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(profile_id: int) -> str:
    token = secrets.token_urlsafe(32)
    with db.session() as conn:
        conn.execute("DELETE FROM sessions WHERE expires < ?", (time.time(),))
        conn.execute("INSERT INTO sessions VALUES (?,?,?)", (_digest(token), profile_id, time.time() + SESSION_SECONDS))
    return token


def end_session(token: str) -> None:
    with db.session() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_digest(token),))


def current_profile(fc_session: str | None = Cookie(default=None)) -> int:
    """FastAPI dependency returning the logged-in profile id."""
    if fc_session:
        with db.session() as conn:
            row = conn.execute(
                "SELECT profile_id FROM sessions WHERE token_hash = ? AND expires > ?",
                (_digest(fc_session), time.time()),
            ).fetchone()
        if row:
            return row["profile_id"]
    raise HTTPException(401, "Please sign in.")

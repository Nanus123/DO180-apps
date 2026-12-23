"""Manual records and uploaded documents."""
import hashlib
import json
import re
import secrets
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import FileResponse

from .. import auth, config, db, models
from ..ingest import archive, pipeline
from ..ingest.categorize import CATEGORIES, Categorizer, normalise
from ..ingest.extract import SUPPORTED
from ..ingest.numbers import parse_date
from ..ingest.parsers import DOC_TYPES

router = APIRouter(prefix="/api")


def _table(name: str) -> str:
    if name not in db.RECORD_TABLES:
        raise HTTPException(404, "Unknown record type.")
    return name


def _prepare(table: str, body: dict) -> dict:
    try:
        row = db.clean_record(table, body)
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, "A number field contains something that is not a number.") from exc
    for key in ("date", "as_of", "buy_date"):
        if row.get(key):
            row[key] = parse_date(row[key])
            if not row[key]:
                raise HTTPException(400, "Use dates like 31.12.2026 or 2026-12-31.")
    if table in ("holdings", "watchlist") and row.get("symbol"):
        row["symbol"] = row["symbol"].upper()
    if table == "insurances" and "kind" in row and not row["kind"]:
        raise HTTPException(400, "Choose the type of insurance.")
    return row


@router.get("/meta")
def meta(pid: int = Depends(auth.current_profile)):
    return {"categories": CATEGORIES, "doc_types": DOC_TYPES,
            "tables": {t: {k: v.__name__ for k, v in cols.items()} for t, cols in db.RECORD_TABLES.items()}}


@router.get("/records/{table}")
def list_records(table: str, pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        order = "date DESC, id DESC" if table == "transactions" else "id DESC"
        return db.rows(conn, _table(table), pid, order)


@router.post("/records/{table}")
def create_record(table: str, body: dict, pid: int = Depends(auth.current_profile)):
    row = _prepare(_table(table), body)
    if table == "insurances" and not row.get("kind"):
        raise HTTPException(400, "Choose the type of insurance.")
    with db.session() as conn:
        if table == "transactions":
            if not row.get("date") or row.get("amount") is None:
                raise HTTPException(400, "Date and amount are required.")
            row["category"] = row.get("category") or Categorizer({}).categorize(
                row.get("description") or "", row["amount"])
        return {"id": db.insert(conn, table, pid, row)}


@router.put("/records/{table}/{record_id}")
def update_record(table: str, record_id: int, body: dict, pid: int = Depends(auth.current_profile)):
    row = _prepare(_table(table), body)
    if not row:
        raise HTTPException(400, "Nothing to change.")
    with db.session() as conn:
        sets = ", ".join(f"{k} = ?" for k in row)
        cursor = conn.execute(f"UPDATE {table} SET {sets} WHERE id = ? AND profile_id = ?",
                              [*row.values(), record_id, pid])
        if not cursor.rowcount:
            raise HTTPException(404, "Not found.")
        if table == "transactions" and row.get("category"):
            _learn(conn, pid, record_id, row["category"])
    return {"ok": True}


def _learn(conn, pid: int, record_id: int, category: str) -> None:
    """Remember the correction and apply it to identical bookings."""
    target = conn.execute("SELECT description FROM transactions WHERE id = ?", (record_id,)).fetchone()
    key = normalise(target["description"] or "")
    if not key:
        return
    conn.execute("INSERT OR REPLACE INTO category_memory VALUES (?,?,?)", (pid, key, category))
    for row in db.rows(conn, "transactions", pid):
        if normalise(row["description"] or "") == key:
            conn.execute("UPDATE transactions SET category = ? WHERE id = ?", (category, row["id"]))


@router.delete("/records/{table}/{record_id}")
def delete_record(table: str, record_id: int, pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        conn.execute(f"DELETE FROM {_table(table)} WHERE id = ? AND profile_id = ?", (record_id, pid))
    return {"ok": True}


# --- documents -------------------------------------------------------------------

def _public(doc) -> dict:
    out = {k: doc[k] for k in ("id", "filename", "doc_type", "status", "method", "message", "created_at")}
    out["warnings"] = json.loads(doc["warnings"] or "[]")
    out["extracted"] = json.loads(doc["extracted"] or "{}")
    return out


def _owned(conn, document_id: int, pid: int):
    doc = conn.execute("SELECT * FROM documents WHERE id = ? AND profile_id = ?", (document_id, pid)).fetchone()
    if not doc:
        raise HTTPException(404, "Document not found.")
    return doc


def _model(pid: int) -> str:
    with db.session() as conn:
        return models.resolve(db.facts(conn, pid))


@router.get("/documents")
def documents(pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        return [_public(d) for d in conn.execute(
            "SELECT * FROM documents WHERE profile_id = ? ORDER BY id DESC", (pid,))]


MAX_FILES_PER_UPLOAD = 300


def _label(parts: tuple[str, ...]) -> str:
    """A readable, harmless file name. Parent folders are kept because banks reuse file names."""
    name = re.sub(r"[^\w.\- ()äöüÄÖÜéèà]", "_", " - ".join(parts[-3:]) or "upload")
    suffix = Path(name).suffix
    return name if len(name) <= 150 else name[:150 - len(suffix)] + suffix


def _store(pid: int, name: str, raw: bytes, model: str) -> dict:
    """Save one document and queue it for reading."""
    digest = hashlib.sha256(raw).hexdigest()
    with db.session() as conn:
        if conn.execute("SELECT 1 FROM documents WHERE profile_id = ? AND sha256 = ?", (pid, digest)).fetchone():
            return {"filename": name, "error": "Already uploaded."}
    folder = config.UPLOAD_DIR / str(pid)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{secrets.token_hex(8)}{Path(name).suffix.lower()}"
    path.write_bytes(raw)
    with db.session() as conn:
        document_id = conn.execute(
            "INSERT INTO documents (profile_id, filename, path, sha256, status, created_at) "
            "VALUES (?,?,?,?, 'queued', ?)", (pid, name, str(path), digest, db.now())).lastrowid
    pipeline.executor.submit(pipeline.process, document_id, model)
    return {"filename": name, "id": document_id}


def _store_archive(pid: int, name: str, handle, model: str) -> list[dict]:
    results, skipped = [], []
    try:
        for parts, content, problem in archive.walk(handle, config.MAX_UPLOAD_BYTES):
            label = _label(parts)
            if content is None:
                skipped.append(f"{label} ({problem})")
            elif Path(label).suffix.lower() not in SUPPORTED:
                skipped.append(f"{label} (file type not supported)")
            else:
                results.append(_store(pid, label, content, model))
    except archive.ArchiveError as exc:
        results.append({"filename": name, "error": str(exc)})
    if skipped:
        more = f" and {len(skipped) - 8} more" if len(skipped) > 8 else ""
        results.append({"filename": name, "error": f"{len(skipped)} not read: {', '.join(skipped[:8])}{more}."})
    if not results:
        results.append({"filename": name, "error": "The ZIP contains no files."})
    return results


@router.post("/documents")
def upload(files: list[UploadFile], pid: int = Depends(auth.current_profile)):
    results = []
    model = _model(pid)
    for file in files[:MAX_FILES_PER_UPLOAD]:
        name = _label((Path(file.filename or "upload").name,))
        suffix = Path(name).suffix.lower()
        if suffix == ".zip":
            results += _store_archive(pid, name, file.file, model)
            continue
        if suffix not in SUPPORTED:
            results.append({"filename": name, "error": f"File type {suffix or '?'} is not supported."})
            continue
        raw = file.file.read(config.MAX_UPLOAD_BYTES + 1)
        if len(raw) > config.MAX_UPLOAD_BYTES:
            results.append({"filename": name, "error": "File is too large."})
            continue
        results.append(_store(pid, name, raw, model))
    if len(files) > MAX_FILES_PER_UPLOAD:
        results.append({"filename": "upload", "error": f"Only the first {MAX_FILES_PER_UPLOAD} files were taken."})
    return results


@router.get("/documents/{document_id}")
def document(document_id: int, pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        doc = _owned(conn, document_id, pid)
    return {**_public(doc), "text": doc["text"][:30000]}


@router.get("/documents/{document_id}/file")
def document_file(document_id: int, pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        doc = _owned(conn, document_id, pid)
    # Always download: an uploaded file must never be rendered inside the app's origin.
    return FileResponse(doc["path"], filename=doc["filename"], media_type="application/octet-stream")


@router.post("/documents/{document_id}/apply")
def apply_document(document_id: int, body: dict, pid: int = Depends(auth.current_profile)):
    data = {t: body[t] for t in db.RECORD_TABLES if isinstance(body.get(t), list)}
    with db.session() as conn:
        _owned(conn, document_id, pid)
    summary = pipeline.apply(document_id, data)
    with db.session() as conn:
        conn.execute("UPDATE documents SET status = 'applied', message = ?, extracted = ?, warnings = '[]' "
                     "WHERE id = ?", (summary, json.dumps(data), document_id))
    return {"message": summary}


@router.post("/documents/{document_id}/undo")
def undo_document(document_id: int, pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        _owned(conn, document_id, pid)
    pipeline.undo(document_id)
    with db.session() as conn:
        conn.execute("UPDATE documents SET status = 'review', message = 'Removed from dashboards' WHERE id = ?",
                     (document_id,))
    return {"ok": True}


@router.post("/documents/{document_id}/reprocess")
def reprocess(document_id: int, pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        _owned(conn, document_id, pid)
        conn.execute("UPDATE documents SET status = 'queued', message = '' WHERE id = ?", (document_id,))
    pipeline.undo(document_id)
    pipeline.executor.submit(pipeline.process, document_id, _model(pid))
    return {"ok": True}


@router.delete("/documents/{document_id}")
def delete_document(document_id: int, keep_data: bool = False, pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        doc = _owned(conn, document_id, pid)
    if not keep_data:
        pipeline.undo(document_id)
    with db.session() as conn:
        conn.execute("DELETE FROM documents WHERE id = ?", (document_id,))
    Path(doc["path"]).unlink(missing_ok=True)
    return {"ok": True}

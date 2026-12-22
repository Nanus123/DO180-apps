"""Read the files inside a ZIP, including ZIPs within it, without trusting anything about them.

Nothing is extracted to disk here: names are only used as labels, and every read is bounded."""
import io
import zipfile
from collections.abc import Iterator
from pathlib import PurePosixPath

MAX_DEPTH = 4
MAX_FILES = 500
MAX_TOTAL_BYTES = 1024 * 1024 * 1024
_IGNORED = {"thumbs.db", "desktop.ini", ".ds_store"}


class ArchiveError(ValueError):
    pass


def _name(info: zipfile.ZipInfo) -> str:
    """Windows often stores umlauts without saying which encoding it used."""
    if info.flag_bits & 0x800:
        return info.filename
    raw = info.filename.encode("cp437", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp850")


def walk(handle, max_file_bytes: int, budget: dict | None = None, depth: int = 0,
         prefix: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], bytes | None, str]]:
    """Yield (path parts, content, problem). Content is None when there is a problem."""
    budget = budget if budget is not None else {"files": 0, "bytes": 0}
    try:
        archive = zipfile.ZipFile(handle)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ArchiveError("This is not a readable ZIP file.") from exc
    with archive:
        for info in archive.infolist():
            parts = tuple(p for p in PurePosixPath(_name(info).replace("\\", "/")).parts if p not in ("/", "..", "."))
            if info.is_dir() or not parts:
                continue
            if "__MACOSX" in parts or parts[-1].lower() in _IGNORED or parts[-1].startswith(("._", "~$")):
                continue
            path = prefix + parts
            budget["files"] += 1
            if budget["files"] > MAX_FILES:
                raise ArchiveError(f"More than {MAX_FILES} files; upload the folder in smaller parts.")
            if info.flag_bits & 0x1:
                yield path, None, "password protected"
                continue
            nested = parts[-1].lower().endswith(".zip")
            limit = max_file_bytes * (5 if nested else 1)
            try:
                with archive.open(info) as entry:
                    content = entry.read(limit + 1)   # the size in the header is not trusted
            except (zipfile.BadZipFile, NotImplementedError, OSError, RuntimeError, EOFError):
                yield path, None, "could not be unpacked"
                continue
            if len(content) > limit:
                yield path, None, "too large"
                continue
            budget["bytes"] += len(content)
            if budget["bytes"] > MAX_TOTAL_BYTES:
                raise ArchiveError("The ZIP unpacks to more than 1 GB; upload it in smaller parts.")
            if not nested:
                yield path, content, ""
            elif depth + 1 >= MAX_DEPTH:
                yield path, None, "ZIP nested too deeply"
            else:
                try:
                    yield from walk(io.BytesIO(content), max_file_bytes, budget, depth + 1, path)
                except ArchiveError as exc:
                    if budget["files"] > MAX_FILES or budget["bytes"] > MAX_TOTAL_BYTES:
                        raise
                    yield path, None, str(exc)

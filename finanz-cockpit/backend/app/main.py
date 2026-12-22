"""FastAPI application: API plus the built web interface, served from one local port."""
import logging
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse

from . import config, db
from .routers import account, advisor, analysis, data

logging.basicConfig(level=logging.INFO)

# The browser may only load and contact this app. This also stops text written by the
# model (or injected through a document) from fetching external images or URLs.
CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
       "font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; "
       "form-action 'self'; frame-ancestors 'none'")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init()
    with db.session() as conn:
        # Work interrupted by a restart can be retried by the user.
        conn.execute("UPDATE documents SET status = 'failed', message = 'Interrupted by a restart' "
                     "WHERE status IN ('queued', 'processing')")
    yield


app = FastAPI(title="Finanz Cockpit", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def _hostname(value: str) -> str:
    if value.startswith("["):
        return value.split("]")[0] + "]"
    return value.split(":")[0]


@app.middleware("http")
async def guard(request: Request, call_next):
    host = request.headers.get("host", "")
    if _hostname(host) not in config.ALLOWED_HOSTS:
        return JSONResponse({"detail": "Host not allowed."}, status_code=400)
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD", "OPTIONS") and origin and urlsplit(origin).netloc != host:
        return JSONResponse({"detail": "Cross-site request refused."}, status_code=403)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


for router in (account.router, data.router, analysis.router, advisor.router):
    app.include_router(router)


@app.get("/{path:path}")
def web(path: str):
    if path.startswith("api/"):
        return JSONResponse({"detail": "Not found."}, status_code=404)
    target = (config.STATIC_DIR / path).resolve()
    if path and target.is_file() and target.is_relative_to(config.STATIC_DIR):
        return FileResponse(target)
    index = config.STATIC_DIR / "index.html"
    if index.is_file():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return JSONResponse({"detail": "Web interface not built."}, status_code=404)

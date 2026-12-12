import re
import traceback

from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import BASE_DIR, STATIC_DIR
from .database import init_db
from .routers import auth, bank, catalogue, finance, locations, payments, pos, profile, public, razorpay, reports, stock, users
from .seed import seed

init_db()
seed()

app = FastAPI(
    title="ISKCON Book Inventory & Distribution Management",
    version="0.1.0",
    description="Centralized book inventory, multi-level distribution, barcode POS billing, and audit for ISKCON.",
)

# Report JSON and the single-page app script compress by 60-80%, which matters
# most on a slow mobile connection.
app.add_middleware(GZipMiddleware, minimum_size=1000)


@app.middleware("http")
async def static_cache_control(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.endswith(".html"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    elif path.endswith((".css", ".js")):
        # index.html fingerprints these with the file's modified time, so a
        # versioned URL can be cached for good and a deploy changes the URL.
        if request.query_params.get("v"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "no-cache"
    return response


ASSET_VERSION_RE = re.compile(r"(app\.js|style\.css)\?v=\d+")


@app.get("/", response_class=HTMLResponse)
def index_page():
    """Serve the app shell with asset URLs stamped from the files on disk.

    The stamp changes whenever app.js or style.css is edited, so the browser
    can cache them forever and still always run the deployed version.
    """
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")

    def stamp(match):
        name = match.group(1)
        version = int((STATIC_DIR / name).stat().st_mtime)
        return f"{name}?v={version}"

    return HTMLResponse(
        ASSET_VERSION_RE.sub(stamp, html),
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    try:
        with open(BASE_DIR / "server-errors.log", "a", encoding="utf-8") as f:
            f.write(traceback.format_exc() + "\n")
    except Exception:
        pass
    return JSONResponse(status_code=500, content={"detail": str(exc)})

for r in (auth.router, users.router, catalogue.router, locations.router, stock.router, pos.router, reports.router, payments.router, bank.router, razorpay.router, public.router, finance.router, profile.router):
    app.include_router(r)

app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")

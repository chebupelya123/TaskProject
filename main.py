from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi import Response

from app import db
from app.api import router as api_router
from app.seed import seed

load_dotenv()

STATIC_DIR = Path(__file__).parent / "app/static"
STATIC_DIR.mkdir(exist_ok=True)

@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db(os.getenv("DATABASE_URL", "sqlite:///shop.db"))
    with db.session_scope() as session:
        seed(session)
    yield

app = FastAPI(title="От ларька до торговой сети", lifespan=lifespan)
app.include_router(api_router)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    svg = STATIC_DIR / "favicon.svg"
    if svg.exists():
        return FileResponse(svg, media_type="image/svg+xml")
    return Response(status_code=204)


@app.get("/")
def index():
    idx = STATIC_DIR / "index.html"
    if idx.exists():
        return FileResponse(idx)
    return {"ok": True, "hint": "UI"}

@app.get("/health")
def health():
    return {"ok": True}
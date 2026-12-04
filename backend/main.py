import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from database import engine
from import_history import get_history_path, scan_and_import
from models import Base
from rate_limit import RateLimitHeadersMiddleware
from runs import router as runs_router
from stats import router as stats_router


async def _watch_runs_loop(interval: float = 3.0) -> None:
    """Periodically scan for new .run files in a worker thread."""
    Base.metadata.create_all(bind=engine)
    history_path = get_history_path()

    while True:
        try:
            await asyncio.to_thread(scan_and_import, history_path)
        except Exception as exc:
            # Keep the background loop alive if a transient error occurs
            print(f"Background run watch error: {exc}")
        await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(app: FastAPI):
    watch_enabled = os.getenv("AUTO_IMPORT_WATCH", "1").strip().lower() in ("1", "true", "yes")
    interval = float(os.getenv("AUTO_IMPORT_INTERVAL", "3.0"))

    watch_task = None
    if watch_enabled:
        watch_task = asyncio.create_task(_watch_runs_loop(interval=interval))

    try:
        yield
    finally:
        if watch_task is not None:
            watch_task.cancel()
            try:
                await watch_task
            except asyncio.CancelledError:
                pass


app = FastAPI(title="Scry The Spire", lifespan=lifespan)

app.add_middleware(RateLimitHeadersMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(runs_router, prefix="/api")
app.include_router(stats_router, prefix="/api")


@app.get("/api/health")
def health():
    return {"status": "ok", "message": "Backend is running"}
"""Run from the repository root with uvicorn backend.lottery_api:app."""
import asyncio
import logging
import os
import secrets
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

import httpx
import yaml
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, StrictInt

from .lottery import Lottery, RuleError, TZ

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "https://kf182698.github.io/9GP-Golf-team/"
log = logging.getLogger("lottery")


def official_file(filename):
    # Only the team's published site can supply the roster and results.
    try:
        response = httpx.get(SOURCE + filename, params={"t": int(datetime.now().timestamp())},
                             timeout=8)
        response.raise_for_status()
        if filename == "rules.yaml":
            return [p["name"] for p in yaml.safe_load(response.content)["players"]]
        scores = response.json()
        if not isinstance(scores, list) or not scores:
            raise ValueError()
        return scores
    except (httpx.HTTPError, ValueError, yaml.YAMLError, TypeError, KeyError) as exc:
        raise RuleError("無法讀取球隊正式資料，稍後再試") from exc


def sync():
    current = pool.state()
    if current["status"] in ("open", "locked"):
        scores = official_file("golf_scores.json")
        day = current["day"]
        # The configured cutoff should precede tee-off. Close defensively
        # if official scores appear before a mistakenly late deadline.
        if current["status"] == "open":
            if not any(row["賽事日期"] == day for row in scores):
                return
            pool.finish(day, "close")
        pool.settle(day, scores)


async def watch(app):
    while True:
        try:
            await asyncio.to_thread(sync)
            app.state.warning = None
        except Exception as exc:
            log.exception("Score sync failed")
            app.state.warning = str(exc) if isinstance(exc, RuleError) else "同步失敗，請檢查服務"
        await asyncio.sleep(20)


@asynccontextmanager
async def lifespan(app):
    global pool, key
    key = os.environ.get("LOTTERY_ADMIN_KEY", "")
    if len(key) < 32 or not key.isascii() or any(c.isspace() for c in key):
        raise RuntimeError("Set LOTTERY_ADMIN_KEY to a random ASCII key of at least 32 characters")
    path = Path(os.environ["LOTTERY_DB"]).resolve()
    if ROOT in path.parents:
        raise RuntimeError("Keep LOTTERY_DB outside the website directory")
    pool = Lottery(path)
    app.state.warning = None
    task = asyncio.create_task(watch(app))
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(CORSMiddleware, allow_origins=["https://kf182698.github.io"],
                   allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type"])


@app.middleware("http")
async def no_cache(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(RuleError)
async def rejected(request: Request, exc: RuleError):
    return JSONResponse({"detail": str(exc)}, status_code=409)


def require_admin(authorization: str = Header(default="")):
    if not secrets.compare_digest(authorization.encode(), ("Bearer " + key).encode()):
        raise HTTPException(401, "管理密鑰錯誤")


class Event(BaseModel):
    day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class OpenRound(Event):
    cutoff: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class CheckIn(Event):
    member: str = Field(min_length=1, max_length=80)


class Pick(Event):
    code: str = Field(min_length=1, max_length=20)
    number: StrictInt


def view(admin=False):
    state = pool.state(admin)
    if state["status"] in ("open", "locked"):
        state["warning"] = app.state.warning
    return state


@app.get("/lottery")
def public_state():
    return view()


@app.post("/lottery/pick")
def choose(data: Pick):
    pool.pick(data.day, data.code.strip().upper(), data.number)
    return view()


@app.get("/lottery/admin", dependencies=[Depends(require_admin)])
def admin_state():
    return view(True)


@app.post("/lottery/admin/start", dependencies=[Depends(require_admin)])
def start(data: OpenRound):
    try:
        cutoff = datetime.fromisoformat(data.day + "T" + data.cutoff).replace(tzinfo=TZ)
    except ValueError:
        raise RuleError("日期或時間錯誤") from None
    pool.start(data.day, cutoff, official_file("rules.yaml"), official_file("golf_scores.json"))
    return view(True)


@app.post("/lottery/admin/checkin", dependencies=[Depends(require_admin)])
def check_in(data: CheckIn):
    pool.check_in(data.day, data.member)
    return view(True)


@app.post("/lottery/admin/{action}", dependencies=[Depends(require_admin)])
def finish(action: str, data: Event):
    pool.finish(data.day, action)
    return view(True)


# Local testing only. Never expose arbitrary files from the checkout.
@app.get("/{filename}")
def preview(filename: str):
    if filename not in {"index.html", "lottery.html", "lottery.js", "lottery.css",
                        "lottery-config.js", "lottery-green.svg", "golf_scores.json", "logo.png"}:
        raise HTTPException(404)
    return FileResponse(ROOT / filename)

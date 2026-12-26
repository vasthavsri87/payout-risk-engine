import os
import secrets
from contextlib import ExitStack, asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from pydantic import BaseModel, ConfigDict, Field
from redis import Redis, RedisError
from sqlalchemy import select

from .engine import Engine, read_payout
from .investigator import build
from .storage import Account, Entry, Payout, Store


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Transfer(Input):
    account: str = Field(pattern=r"^T[0-9]{3}$")
    cents: int = Field(gt=0, le=2500000)
    destination: Literal["saved", "new"] = "saved"
    device: bool = False


class Claim(Input):
    reason: Literal["duplicate", "unauthorized", "missing"]


class Decision(Input):
    action: Literal["approve", "reject", "refund", "dismiss"]
    note: str = Field(min_length=4, max_length=180)


def seed(engine, demo):
    with engine.store.tx() as s:
        if s.scalar(select(Account.id).limit(1)):
            return
        for i, (name, age) in enumerate(
            [
                ("Mira Shah", 156),
                ("Theo Chen", 9),
                ("Leah Park", 240),
                ("Arjun Rao", 321),
                ("Iris Bell", 85),
                ("Lucas Silva", 18),
                ("Noah Singh", 60),
                ("Eva King", 2),
            ]
        ):
            s.add(
                Account(
                    id=f"T{101 + i}",
                    name=name,
                    age=age,
                    verified=i != 7,
                    opening=3000000,
                    available=3000000,
                )
            )
    if demo:
        for i, (account, amount, new, device, action) in enumerate(
            [
                (104, 875, False, False, ""),
                (103, 1250, False, False, ""),
                (106, 3420, True, True, "reject"),
                (101, 680, False, False, ""),
                (105, 1850, False, False, "missing"),
                (107, 420, False, False, ""),
                (104, 6200, False, False, ""),
                (103, 960, False, False, ""),
                (102, 8450, True, True, ""),
            ]
        ):
            result = engine.submit(
                Transfer(
                    account=f"T{account}",
                    cents=amount * 100,
                    destination="new" if new else "saved",
                    device=device,
                ),
                f"example-{i}",
            )
            if action == "reject":
                engine.investigate(
                    result["id"],
                    {"action": "reject", "note": "Ownership could not be verified"},
                )
            elif action:
                engine.dispute(result["id"], action)


def create_app(
    directory="data", pg=None, redis_url=None, demo=True, token="demo-review"
):
    @asynccontextmanager
    async def lifespan(app):
        with ExitStack() as stack:
            if pg:
                if not redis_url:
                    raise RuntimeError("Set REDIS_URL with DATABASE_URL")
                url = pg.replace("postgresql://", "postgresql+psycopg://", 1)
                saver = stack.enter_context(PostgresSaver.from_conn_string(pg))
                saver.setup()
                cache = Redis.from_url(
                    redis_url, decode_responses=True, socket_timeout=2
                )
                stack.callback(cache.close)
                cache.ping()
            else:
                root = Path(directory)
                root.mkdir(parents=True, exist_ok=True)
                url = f"sqlite:///{root / 'ledger.sqlite'}"
                saver = stack.enter_context(
                    SqliteSaver.from_conn_string(str(root / "graph.sqlite"))
                )
                cache = None
            store = Store(url)
            stack.callback(store.engine.dispose)
            engine = Engine(store, build(saver), cache)
            seed(engine, demo)
            engine.recover()
            app.state.engine = engine
            yield

    api = FastAPI(title="Payout Risk & Disputes", lifespan=lifespan)

    @api.exception_handler(RedisError)
    async def offline(request: Request, exc: RedisError):
        return JSONResponse(
            {"detail": "Redis unavailable. Retry the same request key."}, 503
        )

    @api.get("/api/state")
    def state():
        with api.state.engine.store.tx() as s:
            accounts = list(s.scalars(select(Account).order_by(Account.id)))
            payouts = [
                read_payout(p)
                for p in s.scalars(select(Payout).order_by(Payout.created.desc()))
            ]
            events = list(s.scalars(select(Entry).order_by(Entry.id)))
            return {
                "accounts": accounts,
                "payouts": payouts,
                "events": events,
                "mode": "PostgreSQL + Redis" if pg else "SQLite",
                "demo_token": token == "demo-review",
            }

    @api.post("/api/payouts")
    def create(
        body: Transfer,
        idempotency_key: Annotated[str, Header(pattern=r"^[A-Za-z0-9_-]{8,80}$")],
    ):
        return api.state.engine.submit(body, idempotency_key)

    @api.post("/api/payouts/{pid}/disputes")
    def dispute(pid: str, body: Claim):
        return api.state.engine.dispute(pid, body.reason)

    @api.post("/api/payouts/{pid}/decision")
    def decide(pid: str, body: Decision, x_reviewer_token: str = Header(default="")):
        if not token or not secrets.compare_digest(
            x_reviewer_token.encode(), token.encode()
        ):
            raise HTTPException(403, "Invalid reviewer token")
        return api.state.engine.investigate(pid, body.model_dump())

    api.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True))
    return api


app = create_app(
    pg=os.getenv("DATABASE_URL"),
    redis_url=os.getenv("REDIS_URL"),
    token=os.getenv("REVIEWER_TOKEN", "demo-review"),
    demo=os.getenv("SEED_DEMO", "1") == "1",
)

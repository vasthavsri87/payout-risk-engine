from time import time
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import func, select

from .investigator import advance
from .risk import assess
from .storage import Account, Entry, Payout

PENDING = ("review", "dispute")
ACTIONS = {"review": ("approve", "reject"), "dispute": ("refund", "dismiss")}


def journal(s, a, p, kind, note, available=0, held=0, paid=0):
    a.available += available
    a.held += held
    a.paid += paid
    s.add(
        Entry(
            payout=p.id,
            kind=kind,
            at=time(),
            note=note,
            available_delta=available,
            held_delta=held,
            paid_delta=paid,
        )
    )


def read_payout(p):
    return {
        field: getattr(p, field)
        for field in (
            "id",
            "account",
            "cents",
            "destination",
            "device",
            "created",
            "status",
            "risk",
            "evidence",
            "reason",
            "reviewed",
        )
    }


class Engine:
    def __init__(self, store, graph, cache):
        self.store, self.graph, self.cache = store, graph, cache

    def submit(self, req, key):
        # The account lock serializes both available balance and the velocity window.
        with self.store.tx() as s:
            a = s.get(Account, req.account, with_for_update=True)
            if not a:
                raise HTTPException(404, "Unknown account")
            cache_key = f"payout:{a.id}:{key}"
            cached = self.cache.get(cache_key) if self.cache else None
            p = s.get(Payout, cached) if cached else None
            if not p or p.account != a.id or p.key != key:
                p = s.scalar(select(Payout).filter_by(account=a.id, key=key))
            if p:
                if (p.cents, p.destination, p.device) != (
                    req.cents,
                    req.destination,
                    req.device,
                ):
                    raise HTTPException(409, "Key already used for a different payout")
            else:
                if not a.verified:
                    raise HTTPException(403, "Identity verification required")
                if a.available < req.cents:
                    raise HTTPException(409, "Insufficient available funds")
                now = time()
                prior = s.scalar(
                    select(func.count())
                    .select_from(Payout)
                    .where(Payout.account == a.id, Payout.created > now - 60)
                )
                if self.cache:
                    window = f"velocity:{a.id}"
                    with self.cache.pipeline() as pipe:
                        pipe.zremrangebyscore(window, "-inf", now - 60)
                        pipe.zadd(window, {key: now}, nx=True)
                        pipe.expire(window, 65)
                        pipe.zcard(window)
                        prior = max(prior, pipe.execute()[-1] - 1)
                risk = assess(
                    req.cents, prior, a.age, req.destination == "new", req.device
                )
                hold = bool(risk["signals"])
                p = Payout(
                    id=uuid4().hex,
                    account=a.id,
                    key=key,
                    cents=req.cents,
                    destination=req.destination,
                    device=req.device,
                    created=now,
                    status="review" if hold else "paid",
                    risk=risk,
                )
                s.add(p)
                s.flush()
                journal(s, a, p, "reserve", "Funds reserved", -p.cents, p.cents)
                if not hold:
                    journal(
                        s, a, p, "settle", "Automatic clearance", 0, -p.cents, p.cents
                    )
        if self.cache:
            self.cache.set(cache_key, p.id, ex=86400)
        if p.status in PENDING:
            return self.investigate(p.id)
        return read_payout(p)

    def dispute(self, pid, reason):
        with self.store.tx() as s:
            p = s.get(Payout, pid, with_for_update=True)
            if not p:
                raise HTTPException(404, "Unknown payout")
            if p.status != "paid" or p.reason:
                raise HTTPException(
                    409, "Only one dispute per paid payout is permitted"
                )
            p.status = "dispute"
            p.reason = reason
            p.evidence = {}
            journal(
                s, s.get(Account, p.account, with_for_update=True), p, "dispute", reason
            )
        return self.investigate(pid)

    def investigate(self, pid, verdict=None):
        with self.store.tx() as s:
            p = s.get(Payout, pid, with_for_update=True)
            if not p:
                raise HTTPException(404, "Unknown payout")
            if p.status not in PENDING or (
                verdict and verdict["action"] not in ACTIONS[p.status]
            ):
                if verdict:
                    raise HTTPException(409, "This action is no longer available")
                return read_payout(p)
            a = s.get(Account, p.account, with_for_update=True)
            facts = {
                "mode": p.status,
                "reason": p.reason,
                "cents": p.cents,
                "age": a.age,
                "device": p.device,
                "destination": p.destination,
                "prior": p.risk["features"]["prior_60s"],
                "similar": s.scalar(
                    select(func.count())
                    .select_from(Payout)
                    .where(
                        Payout.account == a.id,
                        Payout.cents == p.cents,
                        Payout.created < p.created,
                        Payout.created >= p.created - 86400,
                    )
                ),
                "entries": list(
                    s.scalars(select(Entry.kind).where(Entry.payout == pid))
                ),
            }
            # Only write money movements here, never inside a replayable LangGraph node.
            state = advance(self.graph, f"{pid}-{p.status}", facts, verdict)
            p.evidence = state["evidence"]
            decision = state.get("decision")
            if decision:
                action = decision["action"]
                if action not in ACTIONS[p.status]:
                    raise RuntimeError("Invalid checkpoint decision")
                n = p.cents
                kind, p.status, deltas = {
                    "approve": ("settle", "paid", (0, -n, n)),
                    "reject": ("release", "rejected", (n, -n, 0)),
                    "refund": ("refund", "refunded", (n, 0, -n)),
                    "dismiss": ("dismiss", "paid", (0, 0, 0)),
                }[action]
                journal(s, a, p, kind, decision["note"], *deltas)
                p.reviewed = True
            return read_payout(p)

    def recover(self):
        with self.store.tx() as s:
            ids = list(s.scalars(select(Payout.id).where(Payout.status.in_(PENDING))))
        for pid in ids:
            self.investigate(pid)

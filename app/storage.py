from contextlib import contextmanager, nullcontext
from threading import RLock

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    create_engine,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column


class Base(DeclarativeBase):
    pass


class Account(Base):
    __tablename__ = "accounts"
    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    age: Mapped[int]
    verified: Mapped[bool]
    opening: Mapped[int]
    available: Mapped[int]
    held: Mapped[int] = mapped_column(default=0)
    paid: Mapped[int] = mapped_column(default=0)
    __table_args__ = (
        CheckConstraint(
            "available >= 0 AND held >= 0 AND paid >= 0 AND opening = available + held + paid"
        ),
    )


class Payout(Base):
    __tablename__ = "payouts"
    id: Mapped[str] = mapped_column(primary_key=True)
    account: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    key: Mapped[str]
    cents: Mapped[int]
    destination: Mapped[str]
    device: Mapped[bool]
    created: Mapped[float] = mapped_column(Float)
    status: Mapped[str]
    risk: Mapped[dict] = mapped_column(JSON)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    reason: Mapped[str] = mapped_column(default="")
    reviewed: Mapped[bool] = mapped_column(default=False)
    __table_args__ = (UniqueConstraint("account", "key"), CheckConstraint("cents > 0"))


class Entry(Base):
    __tablename__ = "entries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    payout: Mapped[str] = mapped_column(ForeignKey("payouts.id"))
    kind: Mapped[str] = mapped_column(String)
    at: Mapped[float]
    note: Mapped[str]
    available_delta: Mapped[int]
    held_delta: Mapped[int]
    paid_delta: Mapped[int]
    __table_args__ = (
        UniqueConstraint("payout", "kind"),
        CheckConstraint("available_delta + held_delta + paid_delta = 0"),
    )


class Store:
    def __init__(self, url):
        self.local = url.startswith("sqlite")
        self.lock = RLock()
        self.engine = create_engine(url, pool_pre_ping=True)
        Base.metadata.create_all(self.engine)

    @contextmanager
    def tx(self):
        # Local SQLite demo uses one process. PostgreSQL uses row locks.
        with (
            self.lock if self.local else nullcontext(),
            Session(self.engine, expire_on_commit=False) as s,
            s.begin(),
        ):
            if self.local:
                s.execute(text("BEGIN IMMEDIATE"))
            yield s

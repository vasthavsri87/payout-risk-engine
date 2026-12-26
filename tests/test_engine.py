import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

TOKEN = {"X-Reviewer-Token": "demo-review"}


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path, demo=False)) as c:
        yield c


def post(c, key="test-001", **changes):
    return c.post(
        "/api/payouts",
        headers={"Idempotency-Key": key},
        json={"account": "T101", "cents": 10000, **changes},
    )


def decide(c, p, action):
    return c.post(
        f"/api/payouts/{p['id']}/decision",
        headers=TOKEN,
        json={"action": action, "note": "Reviewed case evidence"},
    )


def account(c):
    return c.get("/api/state").json()["accounts"][0]


def test_automatic_settlement(client):
    p = post(client).json()
    assert p["status"] == "paid"
    assert account(client)["paid"] == 10000
    assert decide(client, p, "approve").status_code == 409


@pytest.mark.parametrize("amount", [0, -1, 1.25, True, "1200", 2500001])
def test_reject_invalid_amount(client, amount):
    assert post(client, cents=amount).status_code == 422
    assert not client.get("/api/state").json()["events"]


def test_account_limits(client):
    assert post(client, account="T108").status_code == 403
    assert post(client, account="T999").status_code == 404
    post(client, cents=2400000)
    assert post(client, "test-002", cents=700000).status_code == 409


def retries(c):
    key = uuid4().hex
    with ThreadPoolExecutor(4) as pool:
        replies = list(pool.map(lambda _: post(c, key).json(), range(4)))
    assert len({p["id"] for p in replies}) == 1
    assert post(c, key, cents=1234).status_code == 409
    assert account(c)["paid"] == 10000
    for i in range(3):
        p = post(c, uuid4().hex).json()
        assert p["risk"]["features"]["prior_60s"] == i + 1
    assert p["status"] == "review"
    return p


def test_retries_and_velocity(client):
    retries(client)


def test_reject_releases_hold(client):
    p = post(client, device=True).json()
    assert p["status"] == "review" and "identity" in p["evidence"]
    assert account(client)["held"] == 10000
    assert (
        client.post(
            f"/api/payouts/{p['id']}/decision",
            json={"action": "approve", "note": "test"},
        ).status_code
        == 403
    )
    assert decide(client, p, "reject").json()["status"] == "rejected"
    assert account(client)["available"] == 3000000
    assert decide(client, p, "approve").status_code == 409


def test_checkpoint_survives_restart(tmp_path):
    with TestClient(create_app(tmp_path, demo=False)) as c:
        p = post(c, cents=501000).json()
    with TestClient(create_app(tmp_path, demo=False)) as c:
        assert decide(c, p, "approve").json()["status"] == "paid"
        assert account(c)["held"] == 0


@pytest.mark.parametrize("action", ["refund", "dismiss"])
def test_dispute(client, action):
    p = post(client).json()
    path = f"/api/payouts/{p['id']}/disputes"
    q = client.post(path, json={"reason": "duplicate"}).json()
    assert q["status"] == "dispute" and "claim" in q["evidence"]
    assert decide(client, p, "approve").status_code == 409
    assert decide(client, p, action).status_code == 200
    assert account(client)["paid"] == (0 if action == "refund" else 10000)
    assert client.post(path, json={"reason": "missing"}).status_code == 409
    assert decide(client, p, action).status_code == 409


def test_crash_after_checkpoint(client, monkeypatch):
    from app import engine

    p = post(client, cents=700000).json()
    with monkeypatch.context() as m:

        def crash(*args):
            raise RuntimeError("interrupted commit")

        m.setattr(engine, "journal", crash)
        with pytest.raises(RuntimeError):
            decide(client, p, "reject")
    assert account(client)["held"] == 700000
    client.app.state.engine.recover()
    client.app.state.engine.recover()
    assert account(client)["available"] == 3000000


@pytest.mark.skipif(
    not os.getenv("TEST_PG"), reason="requires disposable PostgreSQL + Redis"
)
def test_postgres_redis(tmp_path):
    import psycopg

    url = os.environ["TEST_PG"]
    name = "test_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("CREATE DATABASE " + name)
    try:
        args = {
            "pg": url.rsplit("/", 1)[0] + "/" + name,
            "redis_url": os.environ["TEST_REDIS"],
            "demo": False,
        }
        with TestClient(create_app(**args)) as c:
            p = retries(c)
            assert c.app.state.engine.cache.zcard("velocity:T101") >= 4
        with TestClient(create_app(**args)) as c:
            with ThreadPoolExecutor(2) as pool:
                responses = list(
                    pool.map(
                        lambda a: decide(c, p, a).status_code, ["approve", "reject"]
                    )
                )
            assert sorted(responses) == [200, 409]
            a = account(c)
            assert a["held"] == 0 and a["paid"] + a["available"] == a["opening"]
    finally:
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute("DROP DATABASE " + name)


def test_model_can_escalate_independently(client, monkeypatch):
    from app import risk

    class Stub:
        def inplace_predict(self, x):
            return [0.88]

    monkeypatch.setattr(risk, "train", lambda: (Stub(), None, None))
    p = post(client).json()
    assert p["risk"]["signals"] == ["Model score at least 55"]
    assert p["status"] == "review"


def test_paid_after_review_can_be_disputed(client):
    p = post(client, cents=500000).json()
    assert decide(client, p, "approve").status_code == 200
    d = client.post(
        f"/api/payouts/{p['id']}/disputes", json={"reason": "unauthorized"}
    ).json()
    assert {"identity", "ledger", "activity", "claim"} == set(d["evidence"])
    assert decide(client, p, "refund").status_code == 200
    a = account(client)
    assert a["available"] == a["opening"] and a["held"] == a["paid"] == 0


def test_velocity_expires(client, monkeypatch):
    from app import engine

    now = engine.time()
    monkeypatch.setattr(engine, "time", lambda: now)
    post(client)
    now += 61
    assert post(client, "test-002").json()["risk"]["features"]["prior_60s"] == 0

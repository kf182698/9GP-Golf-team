"""Offline tests for the event ledger, including concurrent reservations."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pytest

from backend.lottery import Lottery, RuleError, TZ, official_total


@pytest.fixture
def game(tmp_path):
    now = datetime(2027, 1, 3, 7, 0, tzinfo=TZ)
    ledger = Lottery(tmp_path / "ledger.sqlite3", lambda: now)
    ledger.start("2027-01-03", now + timedelta(hours=1), ["王小明", "陳小美"], [])
    return ledger


DAY = "2027-01-03"


def scores(total=200):
    return [
        {"賽事日期": DAY, "球員姓名": "王小明", "總桿數": 98, "名次": 1},
        {"賽事日期": DAY, "球員姓名": "陳小美", "總桿數": None, "名次": "請假"},
        {"賽事日期": DAY, "球員姓名": "林一", "總桿數": total - 98, "名次": "來賓"},
        {"賽事日期": "2026-12-01", "球員姓名": "林一", "總桿數": 90, "名次": 2},
    ]


def next_round(game):
    now = game.clock() + timedelta(days=30)
    game.clock = lambda: now
    day = now.date().isoformat()
    game.start(day, now + timedelta(hours=1), ["王小明", "陳小美"], [])
    return day


def test_race_for_07(game):
    def try_seven(member):
        try:
            game.assign(DAY, member, 7)
        except RuleError:
            return member

    with ThreadPoolExecutor(2) as workers:
        outcomes = list(workers.map(try_seven, ["王小明", "陳小美"]))
    assert outcomes.count(None) == 1
    other = next(member for member in outcomes if member)
    game.assign(DAY, other, 0)
    game.assign(DAY, other, 0)
    with pytest.raises(RuleError):
        game.assign(DAY, other, 99)
    assert [e["number"] for e in game.state(True)["entries"]] == [0, 7]
    assert game.state()["jackpot"] == 200
    assert {"entries", "roster", "numbers"}.isdisjoint(game.state())


def test_correct_owner_without_second_fee(game):
    game.assign(DAY, "王小明", 7)
    game.assign(DAY, "陳小美", 7, previous="王小明")
    assert game.state(True)["entries"] == [{"member": "陳小美", "number": 7}]
    assert game.state()["fees"] == 100
    with pytest.raises(RuleError):
        game.assign(DAY, "王小明", 7, previous="王小明")
    game.assign(DAY, "王小明", 8)
    with pytest.raises(RuleError):
        game.assign(DAY, "王小明", 7, previous="陳小美")
    game.finish(DAY, "close")
    with pytest.raises(RuleError):
        game.assign(DAY, "王小明", 8)
    assert game.state()["fees"] == 200


def test_checks_and_deadline(game):
    with pytest.raises(RuleError):
        game.assign(DAY, "非會員", 5)
    for n in (False, 1.0, -1, 100, "09"):
        with pytest.raises(RuleError):
            game.assign(DAY, "王小明", n)
    game.settle(DAY, scores())
    assert game.state()["status"] == "open"
    cutoff = game.clock() + timedelta(hours=1)
    game.clock = lambda: cutoff
    with pytest.raises(RuleError):
        game.assign(DAY, "王小明", 1)
    with pytest.raises(RuleError):
        game.assign(DAY, "陳小美", 42)
    game.settle(DAY, [])
    assert game.state()["status"] == "locked"
    with pytest.raises(RuleError):
        next_round(game)


def test_rollover_then_exact_hit_then_reset(game):
    game.assign(DAY, "王小明", 99)
    game.finish(DAY, "close")
    game.settle(DAY, scores(207))
    game.settle(DAY, scores(199))  # a correction must not redraw
    assert game.state()["winning"] == 7
    assert game.state()["status"] == "rollover"
    assert game.state()["players"] == 2
    second = next_round(game)
    assert game.state()["jackpot"] == 100
    assert game.state(True)["entries"] == []
    with pytest.raises(RuleError):
        game.assign(DAY, "王小明", 99)
    game.assign(second, "王小明", 0)
    game.finish(second, "close")
    game.settle(second, [{**r, "賽事日期":second} for r in scores()[:3]])
    assert game.state()["winning"] == 0
    assert game.state()["winner"] == "王○明"
    assert game.state(True)["winner"] == "王小明"
    assert game.state()["pot"] == 200
    assert game.state()["jackpot"] == 0
    with pytest.raises(RuleError, match="頒獎"):
        next_round(game)
    game.finish(second, "payout")
    with pytest.raises(RuleError):
        game.finish(second, "payout")
    next_round(game)
    assert game.state()["carry"] == 0


def test_cancellation_preserves_prior_funds(game):
    game.assign(DAY, "陳小美", 42)
    game.finish(DAY, "close")
    game.settle(DAY, scores())
    day = next_round(game)
    game.assign(day, "王小明", 3)
    game.finish(day, "void")
    assert game.state()["jackpot"] == 100
    next_round(game)
    assert game.state()["carry"] == 100


def test_no_incomplete_draws(game):
    game.finish(DAY, "close")
    for rows in (scores()[:1], scores() * 2, scores(98)):
        with pytest.raises(RuleError):
            game.settle(DAY, rows)
    assert game.state()["status"] == "locked"
    assert official_total(scores(), DAY, ["王小明", "陳小美"]) == (200, 2)


def test_no_late_start(tmp_path):
    now = datetime(2027, 1, 3, 7, 0, tzinfo=TZ)
    game = Lottery(tmp_path / "test.sqlite3", lambda: now)
    with pytest.raises(RuleError):
        game.start(DAY, now + timedelta(hours=1), ["王小明"], scores())
    with pytest.raises(RuleError):
        game.start(DAY, now - timedelta(minutes=1), ["王小明"], [])
    assert game.state()["status"] == "idle"


def test_registration_requires_admin(game, monkeypatch):
    # The score publishing workflow only installs scoring dependencies.
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient
    from backend import lottery_api as api

    monkeypatch.setattr(api, "pool", game, raising=False)
    monkeypatch.setattr(api, "key", "example-secret", raising=False)
    monkeypatch.setattr(api.app.state, "warning", None, raising=False)
    client = TestClient(api.app)
    data = {"day": DAY, "member": "王小明", "number": 7}
    headers = {"Authorization": "Bearer example-secret"}
    assert client.post("/lottery/pick", json=data).status_code == 404
    assert client.post("/lottery/admin/assign", json=data).status_code == 401
    assert client.get("/lottery/admin").status_code == 401
    assert client.post("/lottery/admin/assign", json=data, headers=headers).status_code == 200
    private = client.get("/lottery/admin", headers=headers).json()
    assert private["entries"] == [{"member": "王小明", "number": 7}]
    public = client.get("/lottery").json()
    assert {"roster", "entries", "numbers"}.isdisjoint(public)
    assert public["fees"] == 100

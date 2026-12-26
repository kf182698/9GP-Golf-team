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
    codes = [game.check_in(DAY, member) for member in ["王小明", "陳小美"]]

    def try_seven(code):
        try:
            game.pick(DAY, code, 7)
        except RuleError:
            return code

    with ThreadPoolExecutor(2) as workers:
        outcomes = list(workers.map(try_seven, codes))
    assert outcomes.count(None) == 1
    loser = next(code for code in outcomes if code)
    game.pick(DAY, loser, 0)
    game.pick(DAY, loser, 0)
    with pytest.raises(RuleError):
        game.pick(DAY, loser, 99)
    assert game.state()["numbers"] == [0, 7]
    assert game.state()["jackpot"] == 200
    assert "entries" not in game.state()
    assert "roster" not in game.state()


def test_checks_and_deadline(game):
    with pytest.raises(RuleError):
        game.check_in(DAY, "非會員")
    code = game.check_in(DAY, "王小明")
    with pytest.raises(RuleError):
        game.check_in(DAY, "王小明")
    with pytest.raises(RuleError):
        game.pick(DAY, "invalid", 55)
    for n in (False, 1.0, -1, 100, "09"):
        with pytest.raises(RuleError):
            game.pick(DAY, code, n)
    game.settle(DAY, scores())
    assert game.state()["status"] == "open"
    cutoff = game.clock() + timedelta(hours=1)
    game.clock = lambda: cutoff
    with pytest.raises(RuleError):
        game.pick(DAY, code, 1)
    with pytest.raises(RuleError):
        game.check_in(DAY, "陳小美")
    game.settle(DAY, [])
    assert game.state()["status"] == "locked"
    with pytest.raises(RuleError):
        next_round(game)


def test_rollover_then_exact_hit_then_reset(game):
    code = game.check_in(DAY, "王小明")
    game.pick(DAY, code, 99)
    game.finish(DAY, "close")
    game.settle(DAY, scores(207))
    game.settle(DAY, scores(199))  # a correction must not redraw
    assert game.state()["winning"] == 7
    assert game.state()["status"] == "rollover"
    assert game.state()["players"] == 2
    second = next_round(game)
    assert game.state()["jackpot"] == 100
    assert game.state()["numbers"] == []
    with pytest.raises(RuleError):
        game.pick(second, code, 99)
    game.pick(second, game.check_in(second, "王小明"), 0)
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
    game.check_in(DAY, "陳小美")
    game.finish(DAY, "close")
    game.settle(DAY, scores())
    day = next_round(game)
    game.check_in(day, "王小明")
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

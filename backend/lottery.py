"""One pool, one round per Taipei date. All amounts are whole NT dollars."""
import json
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from zoneinfo import ZoneInfo

FEE = 100
TZ = ZoneInfo("Asia/Taipei")


class RuleError(ValueError):
    pass


def official_total(rows, day, roster):
    """publish.py writes a row for every member (including absences) and guest."""
    records = [r for r in rows if r["賽事日期"] == day]
    if not records:
        return None
    seen = set()
    scores = []
    for row in records:
        name = row["球員姓名"]
        if not name or name in seen:
            raise RuleError("正式成績姓名空白或重複，請檢查")
        seen.add(name)
        gross = row["總桿數"]
        if row["名次"] == "請假" and gross is None:
            continue
        if row["名次"] == "請假" or type(gross) is not int or gross <= 0:
            raise RuleError("正式總桿不完整，請檢查")
        scores.append(gross)
    if not scores or not seen.issuperset(roster):
        raise RuleError("正式成績缺少會員或出賽紀錄")
    return sum(scores), len(scores)


class Lottery:
    def __init__(self, path, clock=lambda: datetime.now(TZ)):
        self.path = path
        self.clock = clock
        with self.transaction() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS rounds (
                    day TEXT PRIMARY KEY, cutoff TEXT NOT NULL, roster TEXT NOT NULL,
                    carry INTEGER NOT NULL, closed TEXT, total INTEGER, players INTEGER,
                    drawn TEXT, paid_out TEXT, voided TEXT
                );
                CREATE TABLE IF NOT EXISTS entries (
                    day TEXT REFERENCES rounds(day), member TEXT NOT NULL,
                    code TEXT NOT NULL UNIQUE, received TEXT NOT NULL,
                    number INTEGER CHECK(number BETWEEN 0 AND 99), chosen TEXT,
                    PRIMARY KEY(day, member), UNIQUE(day, number)
                );
            """)

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def _latest(self, db):
        row = db.execute("SELECT * FROM rounds ORDER BY day DESC LIMIT 1").fetchone()
        if not row:
            return None
        r = dict(row)
        if not r["closed"] and self.clock().isoformat() >= r["cutoff"]:
            r["closed"] = r["cutoff"]
            db.execute("UPDATE rounds SET closed=? WHERE day=?", (r["closed"], r["day"]))
        return r

    def state(self, admin=False):
        with self.transaction() as db:
            r = self._latest(db)
            today = self.clock().date().isoformat()
            if not r:
                return dict(status="idle", today=today, jackpot=0, numbers=[])
            entries = db.execute("SELECT * FROM entries WHERE day=? ORDER BY number",
                                 (r["day"],)).fetchall()
            picks = {e["number"]: e["member"] for e in entries if e["number"] is not None}
            pot = r["carry"] + FEE * len(entries)
            status = "locked" if r["closed"] else "open"
            winner = None
            winning = None
            jackpot = pot
            if r["voided"]:
                status = "void"
                jackpot = r["carry"]
            elif r["drawn"]:
                winning = r["total"] % 100
                winner = picks.get(winning)
                status = "won" if winner else "rollover"
                if winner:
                    jackpot = 0
            result = dict(day=r["day"], today=today, status=status, cutoff=r["cutoff"],
                          numbers=list(picks), carry=r["carry"], fees=FEE * len(entries),
                          jackpot=jackpot, pot=pot, total=r["total"], players=r["players"],
                          winning=winning, paid_out=bool(r["paid_out"]))
            if winner:
                result["winner"] = winner if admin else winner[:1] + "○" + winner[2:]
            if admin:
                result["roster"] = json.loads(r["roster"])
                result["entries"] = [dict(e) for e in entries]
            return result

    def start(self, day, cutoff, roster, scores):
        with self.transaction() as db:
            previous = self._latest(db)
            now = self.clock()
            if day != now.date().isoformat() or not now < cutoff or cutoff.date() != now.date():
                raise RuleError("只能開放今天的場次，截止時間需晚於現在")
            if not roster or len(set(roster)) != len(roster) or len(roster) > 100:
                raise RuleError("名冊空白、重複或超過 100 人")
            if any(row["賽事日期"] == day for row in scores):
                raise RuleError("當日成績已發布，無法開放選號")
            carry = 0
            if previous:
                if previous["day"] >= day or not (previous["drawn"] or previous["voided"]):
                    raise RuleError("本日已有場次，或上期尚未結算")
                carry = previous["carry"]
                if previous["drawn"]:
                    count, winners = db.execute(
                        "SELECT COUNT(*), COUNT(CASE WHEN number=? THEN 1 END) FROM entries WHERE day=?",
                        (previous["total"] % 100, previous["day"])).fetchone()
                    if winners and not previous["paid_out"]:
                        raise RuleError("請先確認上期已頒獎")
                    carry = 0 if winners else carry + FEE * count
            db.execute("INSERT INTO rounds(day, cutoff, roster, carry) VALUES(?,?,?,?)",
                       (day, cutoff.isoformat(), json.dumps(roster), carry))

    def _open(self, db, day):
        r = self._latest(db)
        if not r or r["day"] != day or r["closed"]:
            raise RuleError("此場次未開放選號")
        return r

    def check_in(self, day, member):
        with self.transaction() as db:
            r = self._open(db, day)
            if member not in json.loads(r["roster"]):
                raise RuleError("不在本場會員名冊內")
            code = "".join(secrets.choice("23456789ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(10))
            try:
                db.execute("INSERT INTO entries(day,member,code,received) VALUES(?,?,?,?)",
                           (day, member, code, self.clock().isoformat()))
            except sqlite3.IntegrityError:
                raise RuleError("已收款，請勿重複收費") from None
            return code

    def pick(self, day, code, number):
        if type(number) is not int or not 0 <= number <= 99:
            raise RuleError("請選擇 00 至 99")
        with self.transaction() as db:
            self._open(db, day)
            entry = db.execute("SELECT number FROM entries WHERE day=? AND code=?",
                               (day, code)).fetchone()
            if not entry:
                raise RuleError("報到碼無效，請向幹部確認")
            if entry["number"] is not None:
                if entry["number"] == number:
                    return  # safe retry after network loss
                raise RuleError(f"此報到碼已選 {entry['number']:02d}，不能更改")
            try:
                db.execute("UPDATE entries SET number=?, chosen=? WHERE day=? AND code=?",
                           (number, self.clock().isoformat(), day, code))
            except sqlite3.IntegrityError:
                raise RuleError("已有人搶先選取，請重新選號") from None

    def finish(self, day, action):
        with self.transaction() as db:
            r = self._latest(db)
            if not r or r["day"] != day or r["voided"] or r["paid_out"]:
                raise RuleError("場次狀態已變更")
            now = self.clock().isoformat()
            if action == "close" and not r["closed"]:
                db.execute("UPDATE rounds SET closed=? WHERE day=?", (now, day))
            elif action == "void" and not r["drawn"]:
                db.execute("UPDATE rounds SET voided=?, closed=? WHERE day=?", (now, now, day))
            elif action == "payout" and r["drawn"] and db.execute(
                    "SELECT 1 FROM entries WHERE day=? AND number=?", (day, r["total"] % 100)).fetchone():
                db.execute("UPDATE rounds SET paid_out=? WHERE day=?", (now, day))
            else:
                raise RuleError("場次狀態已變更，請重新查看")

    def settle(self, day, scores):
        with self.transaction() as db:
            r = self._latest(db)
            if not r or r["day"] != day or not r["closed"] or r["drawn"] or r["voided"]:
                return
            result = official_total(scores, day, json.loads(r["roster"]))
            if result:
                db.execute("UPDATE rounds SET total=?, players=?, drawn=? WHERE day=?",
                           (*result, self.clock().isoformat(), day))

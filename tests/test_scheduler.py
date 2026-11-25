import asyncio
import json
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from quizbot import scheduler as sched
from quizbot.scheduler import EVERY_DAY, WEEKDAYS, Scheduled, Scheduler, next_occurrence, parse_days, parse_when

PARIS = ZoneInfo("Europe/Paris")
NOW = datetime(2026, 11, 25, 14, 0, tzinfo=PARIS)


@pytest.mark.parametrize(
    "tokens, expected, used",
    [
        (["18:30"], datetime(2026, 11, 25, 18, 30, tzinfo=PARIS), 1),
        (["18h30"], datetime(2026, 11, 25, 18, 30, tzinfo=PARIS), 1),
        (["18h"], datetime(2026, 11, 25, 18, 0, tzinfo=PARIS), 1),
        (["9:05", "movies"], datetime(2026, 11, 26, 9, 5, tzinfo=PARIS), 1),  # past today -> tomorrow
        (["25/12", "18:30"], datetime(2026, 12, 25, 18, 30, tzinfo=PARIS), 2),
        (["01/02", "10h"], datetime(2027, 2, 1, 10, 0, tzinfo=PARIS), 2),  # past this year -> next year
        (["25/12/2027", "18:30"], datetime(2027, 12, 25, 18, 30, tzinfo=PARIS), 2),
        (["2026-12-25", "18:30", "random"], datetime(2026, 12, 25, 18, 30, tzinfo=PARIS), 2),
    ],
)
def test_parse_when(tokens, expected, used):
    assert parse_when(tokens, NOW) == (expected, used, used == 2)  # 2 tokens = a date was given


@pytest.mark.parametrize(
    "tokens", [[], ["movies"], ["18"], ["25:00"], ["18:75"], ["31/02", "18:00"], ["2026-13-01", "10:00"], ["25/12"]]
)
def test_parse_when_rejects(tokens):
    assert parse_when(tokens, NOW) is None


def _entry(at, **kw):
    return Scheduled(**{"id": "abc123", "channel": "C1", "user": "U1", "at": at, "theme": "movies",
                        "count": None, "lang": "fr", **kw})


class Recorder:
    def __init__(self):
        self.calls = []

    def hook(self, kind):
        async def f(entry):
            self.calls.append((kind, entry.id))
        return f


def _scheduler(path, rec, now):
    return Scheduler(path, launch=rec.hook("launch"), remind=rec.hook("remind"), now=now)


async def test_fires_reminder_then_game_and_persists(tmp_path, monkeypatch):
    monkeypatch.setattr(sched, "REMINDER_LEAD", timedelta(seconds=0.1))
    monkeypatch.setattr(sched, "REMINDER_MIN", timedelta(seconds=0.05))
    path = tmp_path / "s.json"
    rec = Recorder()
    s = _scheduler(path, rec, lambda: datetime.now(UTC))
    s.add(_entry(datetime.now(UTC) + timedelta(seconds=0.2)))
    assert json.loads(path.read_text())[0]["id"] == "abc123"
    await asyncio.sleep(0.15)
    assert rec.calls == [("remind", "abc123")]
    assert json.loads(path.read_text())[0]["reminded"] is True
    await asyncio.sleep(0.15)
    assert rec.calls == [("remind", "abc123"), ("launch", "abc123")]
    assert s.entries == {}
    assert json.loads(path.read_text()) == []


async def test_no_reminder_when_too_close(tmp_path):
    rec = Recorder()
    s = _scheduler(tmp_path / "s.json", rec, lambda: datetime.now(UTC))
    s.add(_entry(datetime.now(UTC) + timedelta(seconds=0.05)))  # well under REMINDER_MIN
    await asyncio.sleep(0.15)
    assert rec.calls == [("launch", "abc123")]


async def test_cancel_only_in_own_channel(tmp_path):
    rec = Recorder()
    s = _scheduler(tmp_path / "s.json", rec, lambda: datetime.now(UTC))
    s.add(_entry(datetime.now(UTC) + timedelta(seconds=0.1)))
    assert s.cancel("abc123", "Cother") is None
    assert s.cancel("abc123", "C1").id == "abc123"
    await asyncio.sleep(0.2)
    assert rec.calls == []
    assert s.for_channel("C1") == []


async def test_load_drops_missed_and_keeps_reminded_flag(tmp_path):
    now = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
    path = tmp_path / "s.json"
    entries = [
        _entry(now - timedelta(hours=1), id="old"),
        _entry(now + timedelta(hours=1), id="later", reminded=True),
    ]
    path.write_text(json.dumps([e.to_json() for e in entries]))
    s = _scheduler(path, Recorder(), lambda: now)
    s.load()
    try:
        assert list(s.entries) == ["later"]
        assert s.entries["later"].reminded is True
        assert s.entries["later"].at == now + timedelta(hours=1)
        assert [d["id"] for d in json.loads(path.read_text())] == ["later"]
    finally:
        for t in s._tasks.values():
            t.cancel()


async def test_load_survives_corrupt_file(tmp_path):
    path = tmp_path / "s.json"
    path.write_text("{not json")
    s = _scheduler(path, Recorder(), lambda: datetime.now(UTC))
    s.load()
    assert s.entries == {}


@pytest.mark.parametrize(
    "token, days",
    [
        ("semaine", WEEKDAYS), ("weekdays", WEEKDAYS), ("tous-les-jours", EVERY_DAY), ("daily", EVERY_DAY),
        ("week-end", (5, 6)), ("lun,mer,ven", (0, 2, 4)), ("Mon,Wed,Fri", (0, 2, 4)), ("lun-jeu", (0, 1, 2, 3)),
        ("ven", (4,)), ("sam-lun", (0, 5, 6)), ("une-fois", ()), ("once", ()),
    ],
)
def test_parse_days(token, days):
    assert parse_days(token) == days


@pytest.mark.parametrize("token", ["fr", "en", "15", "movies", "lun,xyz", "lun-mar-mer", ""])
def test_parse_days_rejects(token):
    assert parse_days(token) is None


def test_next_occurrence_skips_weekend_and_keeps_local_time_across_dst():
    from datetime import time

    friday = datetime(2026, 10, 23, 17, 0, tzinfo=PARIS)  # after 16:00 on a Friday
    nxt = next_occurrence(WEEKDAYS, time(16, 0), PARIS, friday)
    assert nxt == datetime(2026, 10, 26, 16, 0, tzinfo=PARIS)  # Monday, after the DST switch
    assert nxt.utcoffset() == timedelta(hours=1)
    assert next_occurrence(WEEKDAYS, time(16, 0), PARIS, friday.replace(hour=15)).day == 23  # same day


def test_entry_next_and_json_roundtrip():
    e = _entry(datetime(2026, 11, 27, 16, 0, tzinfo=PARIS), days=WEEKDAYS, tz="Europe/Paris", reminded=True)
    nxt = e.next(e.at)
    assert nxt.at == datetime(2026, 11, 30, 16, 0, tzinfo=PARIS) and nxt.reminded is False
    assert Scheduled.from_json(json.loads(json.dumps(e.to_json()))) == e
    assert _entry(e.at).next(e.at) is None  # one-off


async def test_recurring_entry_is_rearmed_after_firing(tmp_path):
    rec = Recorder()
    s = _scheduler(tmp_path / "s.json", rec, lambda: datetime.now(UTC))
    s.add(_entry(datetime.now(UTC) + timedelta(seconds=0.05), days=EVERY_DAY, tz="UTC"))
    await asyncio.sleep(0.15)
    try:
        assert rec.calls == [("launch", "abc123")]
        nxt = s.entries["abc123"]
        assert timedelta(hours=23) < nxt.at - datetime.now(UTC) < timedelta(days=1)
        assert json.loads((tmp_path / "s.json").read_text())[0]["days"] == list(EVERY_DAY)
    finally:
        s.cancel("abc123", "C1")


async def test_load_moves_missed_recurring_entry_forward(tmp_path):
    now = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)  # a Wednesday
    path = tmp_path / "s.json"
    missed = _entry(now - timedelta(days=3), days=WEEKDAYS, tz="UTC")  # last Sunday, missed while down
    path.write_text(json.dumps([missed.to_json()]))
    s = _scheduler(path, Recorder(), lambda: now)
    s.load()
    try:
        assert s.entries["abc123"].at == datetime(2026, 11, 26, 12, 0, tzinfo=UTC)
    finally:
        for t in s._tasks.values():
            t.cancel()

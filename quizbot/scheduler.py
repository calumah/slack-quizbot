"""Scheduled games: `/quiz schedule <when> <theme> [n] [lang]`.

Entries are persisted to a JSON file so they survive a restart, and each one is fired by its own
asyncio task, which first posts reminders (`REMINDER_LEADS`: 10 minutes, then 1 minute before the start). The game configuration
is validated when scheduling, but the questions are only drawn when the game starts (quiz files may
change in between). A recurring entry (set of weekdays) is re-armed for its next day after each start.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)

MAX_PER_CHANNEL = 20
# A game missed while the bot was down still starts if it is at most this late; older ones are dropped.
MISSED_GRACE = timedelta(minutes=15)
# Wake up at least this often while waiting, so wall-clock jumps (suspend, NTP) are caught up.
MAX_SLEEP = 60.0
# The channel is pinged this long before a scheduled game, longest first. A reminder whose time has
# already passed (game scheduled less than 10 minutes ahead, bot restarted) is skipped, unless it is
# at most REMINDER_GRACE late.
REMINDER_LEADS = (timedelta(minutes=10), timedelta(minutes=1))
REMINDER_GRACE = timedelta(seconds=30)

_TIME = re.compile(r"^(\d{1,2})(?:[:h](\d{2})?)?$", re.IGNORECASE)  # 18:30, 18h30, 18h
_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")  # 2026-12-25
_DMY_DATE = re.compile(r"^(\d{1,2})/(\d{1,2})(?:/(\d{4}))?$")  # 25/12 or 25/12/2026

# Recurrence: a set of weekdays (0 = Monday). `None` means a one-off game.
WEEKDAYS: tuple[int, ...] = (0, 1, 2, 3, 4)
EVERY_DAY: tuple[int, ...] = (0, 1, 2, 3, 4, 5, 6)
ONCE_WORDS = {"once", "une-fois", "unefois", "1x"}
_RECURRENCE_WORDS = {
    **dict.fromkeys(("weekdays", "semaine", "jours-ouvres", "jours-ouvrés", "ouvres", "ouvrés"), WEEKDAYS),
    **dict.fromkeys(("daily", "everyday", "every-day", "quotidien", "tous-les-jours", "chaque-jour"), EVERY_DAY),
    **dict.fromkeys(("weekend", "week-end"), (5, 6)),
}
_DAY_NAMES = {
    0: ("mon", "monday", "lun", "lundi"),
    1: ("tue", "tuesday", "mar", "mardi"),
    2: ("wed", "wednesday", "mer", "mercredi"),
    3: ("thu", "thursday", "jeu", "jeudi"),
    4: ("fri", "friday", "ven", "vendredi"),
    5: ("sat", "saturday", "sam", "samedi"),
    6: ("sun", "sunday", "dim", "dimanche"),
}
_DAY = {name: day for day, names in _DAY_NAMES.items() for name in names}


def _parse_time(token: str) -> time | None:
    m = _TIME.match(token)
    if not m or (":" not in token and "h" not in token.lower()):
        return None  # a bare number is a question count, not a time
    hour, minute = int(m.group(1)), int(m.group(2) or 0)
    if hour > 23 or minute > 59:
        return None
    return time(hour, minute)


def parse_days(token: str) -> tuple[int, ...] | None:
    """A recurrence: `weekdays`/`semaine`, `daily`/`tous-les-jours`, `weekend`, a day list or range in
    English or French (`lun,mer,ven`, `mon-thu`, `ven`). Returns sorted weekdays, `()` for an explicit
    one-off (`once`/`une-fois`), or None if `token` is not a recurrence."""
    key = token.lower()
    if key in ONCE_WORDS:
        return ()
    if key in _RECURRENCE_WORDS:
        return _RECURRENCE_WORDS[key]
    days: set[int] = set()
    for part in key.split(","):
        bounds = part.split("-")
        if len(bounds) > 2 or not all(b in _DAY for b in bounds):
            return None
        first, last = _DAY[bounds[0]], _DAY[bounds[-1]]
        day = first
        days.add(day)
        while day != last:  # ranges may wrap around the week: `sam-lun`
            day = (day + 1) % 7
            days.add(day)
    return tuple(sorted(days))


def next_occurrence(days: tuple[int, ...], at: time, tz: ZoneInfo, after: datetime) -> datetime:
    """First datetime strictly after `after` falling on one of `days` at local time `at` in `tz`."""
    start = after.astimezone(tz).date()
    for offset in range(8):
        day = start + timedelta(days=offset)
        when = datetime.combine(day, at, tz)
        if day.weekday() in days and when > after:
            return when
    raise ValueError("no matching day")  # unreachable with a non-empty `days`


def parse_when(tokens: list[str], now: datetime) -> tuple[datetime, int, bool] | None:
    """Parses a start time at the head of `tokens`, in `now`'s time zone.

    Accepted: `18:30` / `18h30` / `18h` (today, or tomorrow if already past), `25/12 18:30`,
    `25/12/2026 18:30` (without a year: this year, or next year if already past), `2026-12-25 18:30`.
    Returns (aware datetime, number of tokens consumed, whether a date was given), or None if the
    head is not a valid time.
    """
    if not tokens:
        return None
    tz = now.tzinfo
    if (t := _parse_time(tokens[0])) is not None:
        when = datetime.combine(now.date(), t, tz)
        if when <= now:
            when = datetime.combine(now.date() + timedelta(days=1), t, tz)
        return when, 1, False
    if len(tokens) < 2 or (t := _parse_time(tokens[1])) is None:
        return None
    try:
        if m := _ISO_DATE.match(tokens[0]):
            return datetime.combine(date(int(m[1]), int(m[2]), int(m[3])), t, tz), 2, True
        if m := _DMY_DATE.match(tokens[0]):
            day, month = int(m[1]), int(m[2])
            if m[3]:
                return datetime.combine(date(int(m[3]), month, day), t, tz), 2, True
            when = datetime.combine(date(now.year, month, day), t, tz)
            if when <= now:
                when = datetime.combine(date(now.year + 1, month, day), t, tz)
            return when, 2, True
    except ValueError:  # 31/02 and the like
        return None
    return None


@dataclass(frozen=True)
class Scheduled:
    id: str
    channel: str
    user: str  # who scheduled it: shown as the game starter
    at: datetime  # aware
    theme: str  # theme id/title or the random keyword, as typed
    count: int | None
    lang: str  # game language, resolved when scheduling
    reminded: int = 0  # reminders of REMINDER_LEADS already handled (persisted so a restart doesn't ping twice)
    days: tuple[int, ...] | None = None  # recurring on these weekdays (0 = Monday); None = one-off
    tz: str = "UTC"  # time zone of the recurrence: the local start time is kept across DST changes

    def to_json(self) -> dict:
        return {**asdict(self), "at": self.at.isoformat(), "days": list(self.days) if self.days else None}

    @classmethod
    def from_json(cls, data: dict) -> Scheduled:
        days = data.get("days")
        return cls(**{
            **data,
            "at": datetime.fromisoformat(data["at"]),
            "days": tuple(days) if days else None,
            "reminded": int(data.get("reminded", 0)),  # older files stored a bool: True = first reminder done
        })

    def next(self, after: datetime) -> Scheduled | None:
        """The following occurrence of a recurring entry (strictly after `after`), or None."""
        if not self.days:
            return None
        tz = ZoneInfo(self.tz)
        local = self.at.astimezone(tz).time()
        return replace(self, at=next_occurrence(self.days, local, tz, after), reminded=0)


class Scheduler:
    def __init__(
        self,
        path: Path | None,
        launch: Callable[[Scheduled], Awaitable[None]],
        remind: Callable[[Scheduled, timedelta], Awaitable[None]],  # entry, time left before the start
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.path = path
        self.launch = launch
        self.remind = remind
        self.now = now
        self.entries: dict[str, Scheduled] = {}
        self._tasks: dict[str, asyncio.Task] = {}

    # persistence

    def load(self) -> None:
        """Reads the file and arms every entry. Must be called from a running event loop."""
        if self.path is None or not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            entries = [Scheduled.from_json(d) for d in raw]
        except (OSError, ValueError, TypeError, KeyError) as e:
            log.error("Could not read scheduled games from %s: %s", self.path, e)
            return
        now = self.now()
        for entry in entries:
            if entry.at < now - MISSED_GRACE:
                log.warning("Scheduled game %s missed at %s", entry.id, entry.at.isoformat())
                entry = entry.next(now)
                if entry is None:
                    continue
            self.entries[entry.id] = entry
            self._arm(entry)
        self._save()

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            data = [e.to_json() for e in sorted(self.entries.values(), key=lambda e: e.at)]
            tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
        except OSError as e:
            log.error("Could not save scheduled games to %s: %s", self.path, e)

    # operations

    def new_id(self) -> str:
        while (sid := secrets.token_hex(3)) in self.entries:
            pass
        return sid

    def add(self, entry: Scheduled) -> None:
        self.entries[entry.id] = entry
        self._save()
        self._arm(entry)

    def cancel(self, sid: str, channel: str) -> Scheduled | None:
        """Removes entry `sid` if it belongs to `channel`."""
        entry = self.entries.get(sid)
        if entry is None or entry.channel != channel:
            return None
        del self.entries[sid]
        if task := self._tasks.pop(sid, None):
            task.cancel()
        self._save()
        return entry

    def for_channel(self, channel: str) -> list[Scheduled]:
        return sorted((e for e in self.entries.values() if e.channel == channel), key=lambda e: e.at)

    # firing

    def _arm(self, entry: Scheduled) -> None:
        self._tasks[entry.id] = asyncio.create_task(self._wait_and_fire(entry))

    async def _sleep_until(self, when: datetime) -> None:
        while (delay := (when - self.now()).total_seconds()) > 0:
            await asyncio.sleep(min(delay, MAX_SLEEP))

    async def _wait_and_fire(self, entry: Scheduled) -> None:
        for i in range(entry.reminded, len(REMINDER_LEADS)):
            lead = REMINDER_LEADS[i]
            send = entry.at - self.now() >= lead - REMINDER_GRACE
            if send:
                await self._sleep_until(entry.at - lead)
            if entry.id not in self.entries:
                return  # cancelled meanwhile
            entry = replace(entry, reminded=i + 1)
            self.entries[entry.id] = entry
            self._save()
            if send:
                try:
                    await self.remind(entry, lead)
                except Exception:
                    log.exception("Reminder for scheduled game %s failed", entry.id)
        await self._sleep_until(entry.at)
        self._tasks.pop(entry.id, None)
        if self.entries.pop(entry.id, None) is None:
            return  # cancelled meanwhile
        # Re-arm a recurring entry before launching, so a failed start doesn't end the series.
        if (following := entry.next(entry.at)) is not None:
            self.entries[following.id] = following
            self._arm(following)
        self._save()
        log.info("Firing scheduled game %s in %s", entry.id, entry.channel)
        try:
            await self.launch(entry)
        except Exception:
            log.exception("Scheduled game %s failed to start", entry.id)


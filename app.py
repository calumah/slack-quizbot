"""QuizBot: live Slack quizzes with secret button voting (Socket Mode)."""

from __future__ import annotations

import asyncio
import logging
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler
from slack_bolt.async_app import AsyncApp

from quizbot import i18n, render
from quizbot.game import Game, VoteResult
from quizbot.i18n import DEFAULT_CHANNEL_LANG, codes_hint, normalize_lang
from quizbot.quizzes import (
    QUESTIONS_MAX,
    QUESTIONS_MIN,
    Quiz,
    QuizError,
    build_quiz,
    clamp_count,
    parse_dirs,
    scan,
)
from quizbot.runner import Runner
from quizbot.scheduler import (
    EVERY_DAY,
    MAX_PER_CHANNEL,
    WEEKDAYS,
    Scheduled,
    Scheduler,
    next_occurrence,
    parse_days,
    parse_when,
)

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("quizbot")

_HERE = Path(__file__).parent
# One or more quiz folders, separated by `:` (`;` on Windows). Same (theme, lang) across folders = merged.
QUIZ_DIRS = parse_dirs(
    os.environ.get("QUIZ_DIR") or os.pathsep.join(str(_HERE / name) for name in ("quizzes", "quizbot-database/quizzes", "quizzes-openquizzdb"))
)
SCHEDULE_FILE = Path(os.environ.get("SCHEDULE_FILE", Path(__file__).parent / "data" / "schedules.json"))
# Time zone in which `/quiz schedule` times are typed.
QUIZ_TZ = ZoneInfo(os.environ.get("QUIZ_TZ", "Europe/Paris"))

for _var in ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN"):
    if not os.environ.get(_var):
        raise SystemExit(f"Missing environment variable: {_var} (see .env.example)")

app = AsyncApp(token=os.environ["SLACK_BOT_TOKEN"])

# At most one game per channel.
runners: dict[str, Runner] = {}
# Strong references to the tasks, so the GC doesn't collect them.
tasks: set[asyncio.Task] = set()
# Bot language chosen per channel via `/quiz lang` (in memory: reset on restart).
channel_lang: dict[str, str] = {}


def _done(runner: Runner) -> None:
    if runners.get(runner.channel) is runner:
        del runners[runner.channel]


def _parse_game_args(args: list[str]) -> tuple[int | None, str | None]:
    """Optional question count and language, in any order: the first bare integer and the first
    recognized language code."""
    count: int | None = None
    lang_arg: str | None = None
    for a in args:
        if count is None and a.isdigit():
            count = int(a)
        elif lang_arg is None and normalize_lang(a):
            lang_arg = normalize_lang(a)
    return count, lang_arg


def _game_lang(lang_arg: str | None, channel: str) -> str:
    """Game language (bot messages and questions): explicit argument > channel language."""
    return lang_arg or _channel_lang(channel)


def _build(name: str, game_lang: str, count: int | None) -> Quiz:
    return build_quiz(scan(QUIZ_DIRS), name, game_lang, count, i18n.t(game_lang, "cmd.random_title"))


def _start_game(client, channel: str, user: str, quiz: Quiz, game_lang: str) -> Runner:
    runner = Runner(client, Game(quiz=quiz, channel=channel, lang=game_lang), starter=user, on_done=_done)
    runners[channel] = runner
    task = asyncio.create_task(runner.run())
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    log.info("Quiz '%s' started by %s in %s (game %s, lang %s)", quiz.name, user, channel, runner.game.id, game_lang)
    return runner


def _slack_date(when: datetime) -> str:
    """A date Slack renders in each viewer's own time zone and language."""
    fallback = when.astimezone(QUIZ_TZ).strftime("%Y-%m-%d %H:%M %Z")
    return f"<!date^{int(when.timestamp())}^{{date_short_pretty}} {{time}}|{fallback}>"


def _recurrence(lang: str, days: tuple[int, ...] | None) -> str:
    """` · 🔁 du lundi au vendredi`, or an empty string for a one-off game."""
    if not days:
        return ""
    if days == WEEKDAYS:
        label = i18n.t(lang, "recur.weekdays")
    elif days == EVERY_DAY:
        label = i18n.t(lang, "recur.daily")
    elif days == (5, 6):
        label = i18n.t(lang, "recur.weekend")
    else:
        label = ", ".join(i18n.t(lang, f"day.{d}") for d in days)
    return i18n.t(lang, "recur.suffix", days=label)


async def _tell(client, entry: Scheduled, text: str) -> None:
    try:
        await client.chat_postEphemeral(channel=entry.channel, user=entry.user, text=text)
    except Exception:  # noqa: BLE001 — best effort: the scheduler may have left the channel
        log.warning("Could not notify %s about scheduled game %s: %s", entry.user, entry.id, text)


async def _remind_scheduled(entry: Scheduled, lead: timedelta, client=None) -> None:
    client = client or app.client
    try:
        title = _build(entry.theme, entry.lang, entry.count).title
    except QuizError:
        title = entry.theme  # the error itself is reported at start time
    minutes = round(lead.total_seconds() / 60)
    key = "schedule.reminder_one" if minutes <= 1 else "schedule.reminder"
    text = i18n.t(entry.lang, key, title=title, minutes=minutes, user=entry.user)
    try:
        await client.conversations_join(channel=entry.channel)
    except Exception:  # noqa: BLE001 — private channels can't be joined, the bot must be invited
        pass
    await client.chat_postMessage(channel=entry.channel, text=text)


async def _fire_scheduled(entry: Scheduled, client=None) -> None:
    client = client or app.client
    if entry.channel in runners:
        await _tell(client, entry, i18n.t(entry.lang, "schedule.skipped_busy", id=entry.id))
        return
    try:
        quiz = _build(entry.theme, entry.lang, entry.count)
    except QuizError as e:
        await _tell(client, entry, i18n.t(entry.lang, "schedule.failed", id=entry.id, err=e))
        return
    _start_game(client, entry.channel, entry.user, quiz, entry.lang)


scheduler = Scheduler(SCHEDULE_FILE, launch=_fire_scheduled, remind=_remind_scheduled)


def _channel_lang(channel: str) -> str:
    """Channel language (command replies, default game language): `/quiz lang` setting > French."""
    return channel_lang.get(channel, DEFAULT_CHANNEL_LANG)


@app.command("/quiz")
async def quiz_command(ack, command, client):
    args = (command.get("text") or "").split()
    sub = args[0].lower() if args else "help"
    channel = command["channel_id"]
    user = command["user_id"]
    lang = _channel_lang(channel)

    if sub == "list":
        catalog = scan(QUIZ_DIRS)
        if not catalog.themes and not catalog.errors:
            await ack(i18n.t(lang, "cmd.no_quiz_found", dir=", ".join(map(str, QUIZ_DIRS))))
            return
        def fmt_counts(counts: dict[str, int]) -> str:
            return " / ".join(i18n.t(lang, "cmd.list_count", code=code, n=n) for code, n in counts.items())

        themes = catalog.visible()  # the example theme stays playable by name, but isn't listed
        lines = []
        for theme in themes.values():
            lines.append(
                i18n.t(lang, "cmd.list_item", name=theme.id, title=theme.title(lang), counts=fmt_counts(theme.counts()))
            )
        for path, err in catalog.errors:
            lines.append(i18n.t(lang, "cmd.list_item_invalid", name=path, err=err))
        if themes:
            lines.append(
                "\n" + i18n.t(lang, "cmd.list_total", themes=len(themes), counts=fmt_counts(catalog.counts()))
            )
        footer = i18n.t(lang, "cmd.list_footer", min=QUESTIONS_MIN, max=QUESTIONS_MAX)
        await ack(i18n.t(lang, "cmd.list_header") + "\n" + "\n".join(lines) + footer)
        return

    if sub == "lang":
        if len(args) < 2:
            current = lang
            await ack(
                i18n.t(current, "cmd.lang_current", code=current, name=i18n.LANG_NAMES[current], codes=codes_hint())
            )
            return
        code = normalize_lang(args[1])
        if code is None:
            await ack(i18n.t(lang, "cmd.lang_unknown", code=args[1], codes=codes_hint()))
            return
        channel_lang[channel] = code
        await ack(i18n.t(code, "cmd.lang_set", code=code, name=i18n.LANG_NAMES[code]))
        log.info("Channel %s bot language set to %s by %s", channel, code, user)
        return

    if sub == "start":
        if len(args) < 2:
            await ack(i18n.t(lang, "cmd.start_usage"))
            return
        if channel in runners:
            await ack(i18n.t(lang, "cmd.already_running"))
            return

        count, lang_arg = _parse_game_args(args[2:])
        game_lang = _game_lang(lang_arg, channel)
        try:
            quiz = _build(args[1], game_lang, count)
        except QuizError as e:
            await ack(i18n.t(lang, "cmd.quiz_error", err=e))
            return
        await ack()
        _start_game(client, channel, user, quiz, game_lang)
        return

    if sub == "schedule":
        if len(args) < 2 or args[1].lower() == "list":
            entries = scheduler.for_channel(channel)
            if not entries:
                await ack(i18n.t(lang, "cmd.schedule_list_empty"))
                return
            lines = [
                i18n.t(
                    lang, "cmd.schedule_list_item", id=e.id, when=_slack_date(e.at), theme=e.theme,
                    n=clamp_count(e.count), code=e.lang, user=e.user, recurrence=_recurrence(lang, e.days),
                )
                for e in entries
            ]
            await ack(i18n.t(lang, "cmd.schedule_list_header") + "\n" + "\n".join(lines))
            return
        # Arguments in any order: the time (maybe with a date) wherever it is, then the theme is the first
        # remaining word that isn't a question count, a language or a recurrence.
        opts = args[1:]
        now = datetime.now(QUIZ_TZ)
        found = next(
            ((i, parsed) for i in range(len(opts)) if (parsed := parse_when(opts[i:], now)) is not None), None
        )
        if found is None:
            await ack(i18n.t(lang, "cmd.schedule_bad_time", when=" ".join(opts)))
            return
        i, (when, used, dated) = found
        rest = opts[:i] + opts[i + used :]
        theme = next((a for a in rest if not a.isdigit() and not normalize_lang(a) and parse_days(a) is None), None)
        if theme is None:
            await ack(i18n.t(lang, "cmd.schedule_usage", tz=QUIZ_TZ.key))
            return
        rest.remove(theme)
        if when <= datetime.now(QUIZ_TZ):
            await ack(i18n.t(lang, "cmd.schedule_past", when=_slack_date(when)))
            return
        if len(scheduler.for_channel(channel)) >= MAX_PER_CHANNEL:
            await ack(i18n.t(lang, "cmd.schedule_too_many", max=MAX_PER_CHANNEL))
            return
        count, lang_arg = _parse_game_args(rest)
        # Recurrence: explicit days, or `once`; by default a bare time repeats on weekdays and a date is a one-off.
        days = next((d for a in rest if (d := parse_days(a)) is not None), None)
        if days is None:
            days = () if dated else WEEKDAYS
        if days:  # first matching day on or after the given date/time
            when = next_occurrence(days, when.time(), QUIZ_TZ, when - timedelta(seconds=1))
        game_lang = _game_lang(lang_arg, channel)
        try:
            quiz = _build(theme, game_lang, count)  # validates the configuration now
        except QuizError as e:
            await ack(i18n.t(lang, "cmd.quiz_error", err=e))
            return
        entry = Scheduled(
            id=scheduler.new_id(), channel=channel, user=user, at=when, theme=theme, count=count, lang=game_lang,
            days=days or None, tz=QUIZ_TZ.key,
        )
        scheduler.add(entry)
        await ack(
            i18n.t(
                lang, "cmd.schedule_done", id=entry.id, when=_slack_date(when), title=quiz.title,
                n=clamp_count(count), code=game_lang,
                recurrence=_recurrence(lang, entry.days),
            )
        )
        log.info("Game %s scheduled by %s in %s at %s", entry.id, user, channel, when.isoformat())
        return

    if sub == "unschedule":
        if len(args) < 2:
            await ack(i18n.t(lang, "cmd.unschedule_usage"))
            return
        entry = scheduler.cancel(args[1].lower(), channel)
        if entry is None:
            await ack(i18n.t(lang, "cmd.unschedule_unknown", id=args[1]))
            return
        await ack(
            i18n.t(
                lang, "cmd.unschedule_done", id=entry.id, when=_slack_date(entry.at),
                recurrence=_recurrence(lang, entry.days),
            )
        )
        log.info("Scheduled game %s cancelled by %s", entry.id, user)
        return

    if sub == "stop":
        runner = runners.get(channel)
        if runner is None:
            await ack(i18n.t(lang, "cmd.no_running"))
            return
        runner.stop()
        await ack(i18n.t(lang, "cmd.stopped"))
        log.info("Game %s stopped by %s", runner.game.id, user)
        return

    await ack(i18n.t(lang, "cmd.help", codes=codes_hint()))


@app.action(re.compile(r"^vote_\d+$"))
async def vote_action(ack, body, action, client):
    await ack()
    user = body["user"]["id"]
    channel = body["channel"]["id"]
    try:
        game_id, q_index, choice = action["value"].split(":")
        q_index, choice = int(q_index), int(choice)
    except (KeyError, ValueError):
        return

    runner = runners.get(channel)
    if runner is None or runner.game.id != game_id:
        text = i18n.t(_channel_lang(channel), "vote.no_game")
    else:
        game = runner.game
        res = game.vote(user, q_index, choice, runner.clock())
        if res is VoteResult.OK:
            text = render.vote_ack(game.question, choice, game.lang)
        elif res is VoteResult.INVALID:
            return
        else:
            text = i18n.t(game.lang, "vote.too_late")

    await client.chat_postEphemeral(channel=channel, user=user, text=text)


@app.action("multi_open")
async def multi_open_action(ack, body, action, client):
    """Opens the checkbox modal of a multiple-answer question, pre-ticked with the player's selection."""
    await ack()
    user = body["user"]["id"]
    channel = body["channel"]["id"]
    try:
        game_id, q_index = action["value"].split(":")
        q_index = int(q_index)
    except (KeyError, ValueError):
        return
    runner = runners.get(channel)
    if runner is None or runner.game.id != game_id:
        await client.chat_postEphemeral(channel=channel, user=user, text=i18n.t(_channel_lang(channel), "vote.no_game"))
        return
    game = runner.game
    if q_index != game.current or not game.is_open or game.remaining(runner.clock()) <= 0:
        await client.chat_postEphemeral(channel=channel, user=user, text=i18n.t(game.lang, "vote.too_late"))
        return
    view = render.multi_modal(
        game.question, q_index, game.n_questions, game.id, channel, game.selection(user), game.lang
    )
    await client.views_open(trigger_id=body["trigger_id"], view=view)


@app.view(render.MULTI_CALLBACK)
async def multi_submit(ack, body, view):
    """Records the ticked choices; refuses (error shown in the modal) once the question is closed."""
    user = body["user"]["id"]
    try:
        channel, game_id, q_index = view["private_metadata"].split(":")
        q_index = int(q_index)
        picked = view["state"]["values"][render.MULTI_BLOCK][render.MULTI_ACTION]["selected_options"] or []
        selection = frozenset(int(o["value"]) for o in picked)
    except (KeyError, ValueError):
        await ack()
        return
    runner = runners.get(channel)
    if runner is None or runner.game.id != game_id:
        error = i18n.t(_channel_lang(channel), "vote.no_game")
    else:
        res = runner.game.set_selection(user, q_index, selection, runner.clock())
        if res is VoteResult.OK:
            await ack()
            return
        error = i18n.t(runner.game.lang, "vote.too_late")
    await ack(response_action="errors", errors={render.MULTI_BLOCK: error})


async def main() -> None:
    log.info("Quizzes loaded from %s", ", ".join(map(str, QUIZ_DIRS)))
    scheduler.load()
    log.info("%d scheduled game(s) loaded from %s", len(scheduler.entries), SCHEDULE_FILE)
    handler = AsyncSocketModeHandler(app, os.environ["SLACK_APP_TOKEN"])
    await handler.start_async()


if __name__ == "__main__":
    asyncio.run(main())

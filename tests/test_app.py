"""Slack handlers called directly, without any network."""

import asyncio
import os
import tempfile
from datetime import datetime, timedelta

os.environ.setdefault("SLACK_BOT_TOKEN", "xoxb-test")
os.environ.setdefault("SLACK_APP_TOKEN", "xapp-test")
os.environ["SCHEDULE_FILE"] = os.path.join(tempfile.mkdtemp(), "schedules.json")
# Fixed test quizzes (movies: 15 en / 12 fr, general: 10 fr): the real quizzes/ content is local and unversioned.
os.environ["QUIZ_DIR"] = os.path.join(os.path.dirname(__file__), "fixtures", "quizzes")

import app  # noqa: E402
from quizbot.game import Game  # noqa: E402
from quizbot.quizzes import parse_quiz  # noqa: E402
from quizbot.scheduler import Scheduled  # noqa: E402


class Client:
    def __init__(self):
        self.eph = []

    async def chat_postEphemeral(self, **kw):
        self.eph.append(kw)

    async def views_open(self, **kw):
        self.views = getattr(self, "views", []) + [kw]


class FullClient:
    """Enough async no-ops for a Runner to run end to end without a network."""

    def __init__(self):
        self.posted = []

    async def conversations_join(self, **kw):
        return {"ok": True}

    async def chat_postMessage(self, **kw):
        self.posted.append(kw)
        return {"ts": "1"}

    async def chat_update(self, **kw):
        return {"ok": True}

    async def chat_postEphemeral(self, **kw):
        return {"ok": True}


class Ack:
    def __init__(self):
        self.args = None

    async def __call__(self, *a, **kw):
        self.args = a


def _body(user="U1"):
    return {"user": {"id": user}, "channel": {"id": "C1"}}


class FakeRunner:
    def __init__(self, game, now):
        self.game = game
        self.channel = game.channel
        self.clock = lambda: now["t"]


async def test_vote_is_private_and_late_vote_refused():
    quiz = parse_quiz({"questions": [{"question": "Capital?", "choices": ["Sydney", "Canberra"], "answer": 1}]}, "t")
    game = Game(quiz=quiz, channel="C1")
    now = {"t": 0.0}
    game.open_question(0, 0.0)
    app.runners["C1"] = FakeRunner(game, now)
    try:
        client = Client()
        await app.vote_action(Ack(), _body(), {"value": f"{game.id}:0:1"}, client)
        assert client.eph[-1]["user"] == "U1"
        assert "B — Canberra" in client.eph[-1]["text"]
        assert game.selection("U1") == {1}

        now["t"] = 999
        await app.vote_action(Ack(), _body("U2"), {"value": f"{game.id}:0:1"}, client)
        assert "Too late" in client.eph[-1]["text"]  # game language (en here)

        await app.vote_action(Ack(), _body(), {"value": "oldgame:0:1"}, client)
        assert "terminé" in client.eph[-1]["text"]  # channel default: French
    finally:
        app.runners.clear()


async def test_command_list_and_errors():
    cmd = {"channel_id": "C1", "user_id": "U1"}
    ack = Ack()
    try:
        await app.quiz_command(ack, {**cmd, "text": "list"}, None)
        assert "`movies`" in ack.args[0]
        assert "en: *15*" in ack.args[0]
        assert "*Total* :" in ack.args[0]  # replies default to French
        await app.quiz_command(ack, {**cmd, "text": "start nope"}, None)
        assert "not found" in ack.args[0]
        await app.quiz_command(ack, {**cmd, "text": "stop"}, None)
        assert "Aucun quiz" in ack.args[0]
        await app.quiz_command(ack, {**cmd, "text": ""}, None)
        assert "/quiz start" in ack.args[0]
    finally:
        app.channel_lang.pop("C1", None)


async def test_lang_command_sets_channel_language():
    cmd = {"channel_id": "Clang", "user_id": "U1"}
    ack = Ack()
    try:
        # Unknown code is rejected and nothing is stored.
        await app.quiz_command(ack, {**cmd, "text": "lang zz"}, None)
        assert "Langue inconnue" in ack.args[0]
        assert "Clang" not in app.channel_lang

        # Setting French switches the channel, and later replies come back in French.
        await app.quiz_command(ack, {**cmd, "text": "lang fr"}, None)
        assert app.channel_lang["Clang"] == "fr"
        await app.quiz_command(ack, {**cmd, "text": "stop"}, None)
        assert "Aucun quiz" in ack.args[0]  # French now
    finally:
        app.channel_lang.pop("Clang", None)


async def test_start_language_argument_overrides_default():
    cmd = {"channel_id": "Cstart", "user_id": "U1"}
    ack = Ack()
    client = FullClient()
    try:
        app.channel_lang["Cstart"] = "fr"  # channel preference...
        await app.quiz_command(ack, {**cmd, "text": "start movies en"}, client)
        runner = app.runners["Cstart"]
        assert runner.game.lang == "en"  # ...overridden by the explicit argument
        assert runner.game.quiz.title == "Movies"
        assert len(runner.game.quiz.questions) == 10  # random draw, 10 by default
        runner.stop()
        await asyncio.gather(*list(app.tasks))  # let the background game finish cleanly
    finally:
        app.runners.clear()
        app.channel_lang.pop("Cstart", None)


async def test_start_random_theme_count_and_language():
    cmd = {"channel_id": "Crand", "user_id": "U1"}
    ack = Ack()
    client = FullClient()
    try:
        # Count and language in either order; both are picked up.
        await app.quiz_command(ack, {**cmd, "text": "start random 7 fr"}, client)
        runner = app.runners["Crand"]
        assert runner.game.quiz.name == "random"
        assert len(runner.game.quiz.questions) == 7
        assert runner.game.lang == "fr"
        assert runner.game.quiz.title == "Quiz aléatoire"  # localized title
        runner.stop()
        await asyncio.gather(*list(app.tasks))
    finally:
        app.runners.clear()


async def test_start_random_theme_defaults_to_ten():
    cmd = {"channel_id": "Crand2", "user_id": "U1"}
    ack = Ack()
    client = FullClient()
    try:
        await app.quiz_command(ack, {**cmd, "text": "start random"}, client)
        runner = app.runners["Crand2"]
        assert len(runner.game.quiz.questions) == 10
        runner.stop()
        await asyncio.gather(*list(app.tasks))
    finally:
        app.runners.clear()


async def test_start_theme_with_count_and_french_title():
    cmd = {"channel_id": "Ctheme", "user_id": "U1"}
    ack = Ack()
    client = FullClient()
    try:
        await app.quiz_command(ack, {**cmd, "text": "start cinéma fr 6"}, client)
        runner = app.runners["Ctheme"]
        assert runner.game.quiz.name == "movies"
        assert runner.game.quiz.title == "Cinéma"
        assert len(runner.game.quiz.questions) == 6
        runner.stop()
        await asyncio.gather(*list(app.tasks))
    finally:
        app.runners.clear()


async def test_start_defaults_to_french_questions():
    try:
        await app.quiz_command(Ack(), {"channel_id": "Cdefault", "user_id": "U1", "text": "start movies"}, FullClient())
        runner = app.runners["Cdefault"]
        assert runner.game.lang == "fr"
        runner.stop()
        await asyncio.gather(*list(app.tasks))
    finally:
        app.runners.clear()


def _clear_schedules():
    for sid in list(app.scheduler.entries):
        app.scheduler.cancel(sid, app.scheduler.entries[sid].channel)


async def test_schedule_list_and_unschedule():
    cmd = {"channel_id": "Csched", "user_id": "U1"}
    ack = Ack()
    app.channel_lang["Csched"] = app.channel_lang["Cother"] = "en"
    try:
        await app.quiz_command(ack, {**cmd, "text": "schedule"}, None)
        assert "No quiz scheduled" in ack.args[0]

        await app.quiz_command(ack, {**cmd, "text": "schedule 2099-01-01 18h30 cinéma 15 en"}, None)
        assert "scheduled for" in ack.args[0] and "*Movies*" in ack.args[0]
        (entry,) = app.scheduler.for_channel("Csched")
        assert (entry.theme, entry.count, entry.lang, entry.user) == ("cinéma", 15, "en", "U1")
        assert entry.at.hour == 18 and entry.at.minute == 30
        assert app.SCHEDULE_FILE.exists()

        await app.quiz_command(ack, {**cmd, "text": "schedule"}, None)
        assert f"`{entry.id}`" in ack.args[0] and "<!date^" in ack.args[0]

        await app.quiz_command(ack, {**cmd, "text": "unschedule nope"}, None)
        assert "No scheduled quiz" in ack.args[0]
        await app.quiz_command(ack, {"channel_id": "Cother", "user_id": "U1", "text": f"unschedule {entry.id}"}, None)
        assert "No scheduled quiz" in ack.args[0]  # ids are per channel
        await app.quiz_command(ack, {**cmd, "text": f"unschedule {entry.id}"}, None)
        assert "cancelled" in ack.args[0]
        assert app.scheduler.for_channel("Csched") == []
    finally:
        _clear_schedules()
        app.channel_lang.pop("Csched", None)
        app.channel_lang.pop("Cother", None)


async def test_schedule_defaults_to_french_and_validates():
    cmd = {"channel_id": "Csched2", "user_id": "U1"}
    ack = Ack()
    try:
        await app.quiz_command(ack, {**cmd, "text": "schedule demain movies"}, None)
        assert "Aucune heure valide" in ack.args[0]
        await app.quiz_command(ack, {**cmd, "text": "schedule 18:30"}, None)
        assert "Usage" in ack.args[0]
        await app.quiz_command(ack, {**cmd, "text": "schedule 2000-01-01 10:00 movies"}, None)
        assert "déjà passée" in ack.args[0]
        await app.quiz_command(ack, {**cmd, "text": "schedule 18:30 nope"}, None)
        assert "not found" in ack.args[0]
        assert app.scheduler.for_channel("Csched2") == []

        await app.quiz_command(ack, {**cmd, "text": "schedule 2099-01-01 10:00 random"}, None)
        (dated,) = app.scheduler.for_channel("Csched2")
        assert dated.lang == "fr" and dated.days is None  # a date is a one-off
    finally:
        _clear_schedules()


async def test_schedule_recurrence():
    cmd = {"channel_id": "Crec", "user_id": "U1"}
    ack = Ack()
    try:
        await app.quiz_command(ack, {**cmd, "text": "schedule 16h random"}, None)
        assert "du lundi au vendredi" in ack.args[0]
        (e,) = app.scheduler.for_channel("Crec")
        assert e.days == (0, 1, 2, 3, 4) and e.tz == app.QUIZ_TZ.key
        local = e.at.astimezone(app.QUIZ_TZ)
        assert (local.hour, local.minute) == (16, 0) and local.weekday() < 5
        _clear_schedules()

        await app.quiz_command(ack, {**cmd, "text": "schedule 9:15 movies lun,ven 6"}, None)
        (e,) = app.scheduler.for_channel("Crec")
        assert e.days == (0, 4) and e.count == 6 and e.at.astimezone(app.QUIZ_TZ).weekday() in (0, 4)
        assert "lun, ven" in ack.args[0]
        _clear_schedules()

        # Any order: theme first, time last (the reported bug), with a date too.
        for text in ("schedule random 10h05", "schedule random 10:05 fr", "schedule 8 movies lun 7:45 en"):
            await app.quiz_command(ack, {**cmd, "text": text}, None)
            assert "📅" in ack.args[0] or "scheduled" in ack.args[0], text
        e1, e2, e3 = sorted(app.scheduler.for_channel("Crec"), key=lambda e: e.theme + str(e.at))
        assert (e3.theme, e3.count, e3.lang, e3.days) == ("random", None, "fr", (0, 1, 2, 3, 4))
        movies = next(e for e in (e1, e2, e3) if e.theme == "movies")
        assert (movies.count, movies.lang, movies.days) == (8, "en", (0,))
        assert movies.at.astimezone(app.QUIZ_TZ).strftime("%H:%M %a") == "07:45 Mon"
        await app.quiz_command(ack, {**cmd, "text": "schedule random 25/12 18:30"}, None)
        assert any(e.days is None for e in app.scheduler.for_channel("Crec"))
        _clear_schedules()

        await app.quiz_command(ack, {**cmd, "text": "schedule 16h movies une-fois"}, None)
        assert app.scheduler.for_channel("Crec")[0].days is None

        await app.quiz_command(ack, {**cmd, "text": "schedule"}, None)
        assert "🔁" not in ack.args[0]
    finally:
        _clear_schedules()


def _sched_entry(channel, theme="movies"):
    return Scheduled(id="s1", channel=channel, user="U1", at=datetime.now() + timedelta(minutes=5),
                     theme=theme, count=5, lang="fr")


async def test_reminders_ping_channel():
    client = FullClient()
    await app._remind_scheduled(_sched_entry("Crem"), timedelta(minutes=10), client)
    await app._remind_scheduled(_sched_entry("Crem"), timedelta(minutes=1), client)
    first, last = client.posted
    assert first["channel"] == "Crem"
    assert "<!here>" in first["text"] and "Cinéma" in first["text"] and "10 minutes" in first["text"]
    assert "<!here>" in last["text"] and "1 minute," in last["text"]


async def test_fire_scheduled_starts_game_or_reports():
    class Recording(FullClient):
        def __init__(self):
            super().__init__()
            self.eph = []

        async def chat_postEphemeral(self, **kw):
            self.eph.append(kw)

    client = Recording()
    try:
        await app._fire_scheduled(_sched_entry("Cfire", theme="nope"), client)
        assert "could not be started" not in client.eph[-1]["text"]  # French message
        assert "n'a pas pu être lancé" in client.eph[-1]["text"]
        assert "Cfire" not in app.runners

        await app._fire_scheduled(_sched_entry("Cfire"), client)
        runner = app.runners["Cfire"]
        assert (runner.game.lang, runner.starter, len(runner.game.quiz.questions)) == ("fr", "U1", 5)

        await app._fire_scheduled(_sched_entry("Cfire"), client)  # busy channel
        assert "déjà en cours" in client.eph[-1]["text"]
        runner.stop()
        await asyncio.gather(*list(app.tasks))
    finally:
        app.runners.clear()


async def test_multiple_answer_modal_open_and_submit():
    quiz = parse_quiz({"questions": [{"question": "Even?", "choices": ["3", "4", "7", "10"], "answer": [1, 3]}]}, "t")
    game = Game(quiz=quiz, channel="C1")
    now = {"t": 0.0}
    game.open_question(0, 0.0)
    app.runners["C1"] = FakeRunner(game, now)
    try:
        client = Client()
        await app.multi_open_action(Ack(), {**_body(), "trigger_id": "T1"}, {"value": f"{game.id}:0"}, client)
        (opened,) = client.views
        assert opened["trigger_id"] == "T1" and opened["view"]["private_metadata"] == f"C1:{game.id}:0"
        assert client.eph == []  # no message in the channel

        def submission(values):
            options = [{"value": str(v)} for v in values]
            state = {"values": {"selection": {"choices": {"selected_options": options}}}}
            return {"private_metadata": f"C1:{game.id}:0", "state": state}

        ack = Ack()
        await app.multi_submit(ack, _body(), submission([1, 3]))
        assert ack.args == () and game.selection("U1") == {1, 3}

        await app.multi_open_action(Ack(), {**_body(), "trigger_id": "T2"}, {"value": f"{game.id}:0"}, client)
        initial = client.views[-1]["view"]["blocks"][1]["element"]["initial_options"]
        assert [o["value"] for o in initial] == ["1", "3"]  # reopening shows the current selection

        await app.multi_submit(Ack(), _body(), submission([]))
        assert game.selection("U1") == frozenset() and game.n_voters == 0  # untick all = no vote

        now["t"] = 999
        late = AckKw()
        await app.multi_submit(late, _body(), submission([1]))
        assert late.kw["response_action"] == "errors" and "Too late" in late.kw["errors"]["selection"]
        await app.multi_open_action(Ack(), {**_body(), "trigger_id": "T3"}, {"value": f"{game.id}:0"}, client)
        assert "Too late" in client.eph[-1]["text"] and len(client.views) == 2
    finally:
        app.runners.pop("C1", None)


class AckKw:
    def __init__(self):
        self.kw = None

    async def __call__(self, *a, **kw):
        self.kw = kw

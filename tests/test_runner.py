"""Full game with a fake Slack client and a simulated clock."""

import pytest

from quizbot.game import Game
from quizbot.quizzes import parse_quiz
from quizbot.runner import Runner

QUIZ = parse_quiz(
    {
        "time_per_question": 10,
        "questions": [
            {"question": "Q1", "choices": ["a", "b"], "answer": 1},
            {"question": "Q2", "choices": ["a", "b"], "answer": 0},
        ],
    },
    "t",
)


class FakeClient:
    def __init__(self):
        self.calls = []
        self.n = 0

    async def conversations_join(self, **kw):
        self.calls.append(("join", kw))

    async def chat_postMessage(self, **kw):
        self.n += 1
        self.calls.append(("post", kw))
        return {"ts": f"ts{self.n}"}

    async def chat_update(self, **kw):
        self.calls.append(("update", kw))

    async def chat_postEphemeral(self, **kw):
        self.calls.append(("ephemeral", kw))

    async def files_upload_v2(self, **kw):
        self.calls.append(("upload", kw))
        return {"file": {"id": "F123"}}


def make_runner(hooks=None, quiz=QUIZ):
    """`hooks`: {simulated time: callable(runner)} run during the sleeps."""
    clock = {"t": 0.0}
    done = []
    client = FakeClient()
    r = Runner(client, Game(quiz=quiz, channel="C1"), "U0", done.append, clock=lambda: clock["t"])
    hooks = dict(hooks or {})

    async def fake_sleep(seconds):
        target = clock["t"] + seconds
        for at in sorted(k for k in hooks if clock["t"] <= k < target):
            clock["t"] = at
            hooks.pop(at)(r)
            if r.stopped:
                return True
        clock["t"] = target
        return r.stopped

    r._sleep = fake_sleep
    return r, client, done


def _all_text(blocks):
    return repr(blocks)


async def test_full_game_secret_then_reveal():
    def votes(r):
        r.game.vote("U1", 0, 1, r.clock())
        r.game.vote("U2", 0, 0, r.clock())

    # intro = 5 s, Q1 open from t=5 to t=15
    r, client, done = make_runner({6: votes})
    await r.run()

    kinds = [k for k, _ in client.calls]
    assert kinds[0] == "join"
    posts = [kw for k, kw in client.calls if k == "post"]
    assert len(posts) == 4  # intro, Q1, Q2, leaderboard
    assert "Final leaderboard" in _all_text(posts[-1]["blocks"])
    assert "<@U1>" in _all_text(posts[-1]["blocks"])

    q1_updates = [kw for k, kw in client.calls if k == "update" and kw["ts"] == "ts2"]
    *live, final = q1_updates
    # During the question: voter count only, never the names or the per-choice tallies.
    for u in live:
        txt = _all_text(u["blocks"])
        assert "<@U1>" not in txt and "▓" not in txt
        assert any(b["type"] == "actions" for b in u["blocks"])
    assert "2 vote(s)" in _all_text(live[-1]["blocks"])
    # Reveal: buttons removed, winner shown.
    assert not any(b["type"] == "actions" for b in final["blocks"])
    assert "<@U1> (+" in _all_text(final["blocks"])
    assert "<@U2>" not in _all_text(final["blocks"])
    assert done == [r]
    assert r.n_played == 2


async def test_stop_mid_question_gives_partial_leaderboard():
    r, client, done = make_runner({7: lambda r: r.stop()})
    await r.run()
    posts = [kw for k, kw in client.calls if k == "post"]
    assert len(posts) == 3  # intro, Q1, partial leaderboard
    assert "partial leaderboard" in _all_text(posts[-1]["blocks"])
    assert r.n_played == 1
    assert done == [r]


async def test_slack_error_warns_starter():
    from slack_sdk.errors import SlackApiError

    r, client, done = make_runner()

    async def boom(**kw):
        raise SlackApiError("x", {"ok": False, "error": "not_in_channel"})

    client.chat_postMessage = boom
    await r.run()
    eph = [kw for k, kw in client.calls if k == "ephemeral"]
    assert eph and "/invite" in eph[0]["text"]
    assert done == [r]


# --- Images -----------------------------------------------------------------

from quizbot import runner as runner_mod  # noqa: E402

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c63f8ffff3f0005fe02fea7d6a4c50000000049454e44ae426082"
)


@pytest.fixture
def image_quiz(tmp_path):
    runner_mod._upload_cache.clear()
    (tmp_path / "secret-answer.png").write_bytes(PNG)
    return parse_quiz(
        {
            "time_per_question": 10,
            "questions": [
                {"question": "Q1", "choices": ["a", "b"], "answer": 0, "image": "secret-answer.png"},
                {"question": "Q2", "choices": ["a", "b"], "answer": 0, "image": "https://x.test/i.png"},
            ],
        },
        "t",
        base_dir=tmp_path,
    )


def _image_blocks(blocks):
    return [b for b in blocks if b["type"] == "image"]


async def test_images_local_uploaded_and_url_passed(image_quiz):
    r, client, _ = make_runner(quiz=image_quiz)
    await r.run()
    uploads = [kw for k, kw in client.calls if k == "upload"]
    assert len(uploads) == 1
    assert "channel" not in uploads[0] and "channels" not in uploads[0]  # never posted to a channel
    assert "secret" not in uploads[0]["filename"]  # the original name doesn't leak
    posts = [kw for k, kw in client.calls if k == "post"]
    assert _image_blocks(posts[1]["blocks"])[0]["slack_file"] == {"id": "F123"}
    assert _image_blocks(posts[2]["blocks"])[0]["image_url"] == "https://x.test/i.png"
    # the image stays on the reveal
    final_q1 = [kw for k, kw in client.calls if k == "update" and kw["ts"] == "ts2"][-1]
    assert _image_blocks(final_q1["blocks"])

    # second game: the image is cached, no new upload
    r2, client2, _ = make_runner(quiz=image_quiz)
    await r2.run()
    assert not [1 for k, _ in client2.calls if k == "upload"]


async def test_image_retry_then_fallback_without_image(image_quiz):
    from slack_sdk.errors import SlackApiError

    r, client, _ = make_runner(quiz=image_quiz)
    real_post = client.chat_postMessage

    async def post(**kw):
        if _image_blocks(kw["blocks"]) and "slack_file" in _image_blocks(kw["blocks"])[0]:
            client.calls.append(("refused", kw))
            raise SlackApiError("x", {"ok": False, "error": "invalid_blocks"})
        return await real_post(**kw)

    client.chat_postMessage = post
    await r.run()
    assert len([1 for k, _ in client.calls if k == "refused"]) == runner_mod.IMAGE_RETRIES
    posts = [kw for k, kw in client.calls if k == "post"]
    assert len(posts) == 4  # intro, Q1 without image, Q2, leaderboard
    assert not _image_blocks(posts[1]["blocks"])


async def test_upload_failure_warns_starter(image_quiz):
    from slack_sdk.errors import SlackApiError

    r, client, _ = make_runner(quiz=image_quiz)

    async def fail(**kw):
        raise SlackApiError("x", {"ok": False, "error": "missing_scope"})

    client.files_upload_v2 = fail
    await r.run()
    eph = [kw for k, kw in client.calls if k == "ephemeral"]
    assert eph and "files:write" in eph[0]["text"]
    posts = [kw for k, kw in client.calls if k == "post"]
    assert not _image_blocks(posts[1]["blocks"])

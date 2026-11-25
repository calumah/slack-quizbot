"""Game loop: posts questions, updates the timer, reveals answers, moves on."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable

from slack_sdk.errors import SlackApiError
from slack_sdk.web.async_client import AsyncWebClient

from . import render
from .game import Game
from .i18n import t

log = logging.getLogger(__name__)

INTRO_DELAY = 5  # seconds before the first question
REVEAL_DELAY = 6  # seconds between the reveal and the next question
TICK = 3  # message refresh interval during a question
IMAGE_RETRIES = 3  # a freshly uploaded file may not be ready yet on Slack's side
IMAGE_RETRY_DELAY = 2

# Local images already uploaded: (path, mtime) -> Slack file id.
# Avoids re-uploading them for every game as long as the file hasn't changed.
_upload_cache: dict[tuple[str, float], str] = {}


class Runner:
    def __init__(
        self,
        client: AsyncWebClient,
        game: Game,
        starter: str,
        on_done: Callable[[Runner], None],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.client = client
        self.game = game
        self.starter = starter
        self.on_done = on_done
        self.clock = clock
        self._stop = asyncio.Event()
        self.n_played = 0
        self.images: dict[int, dict] = {}  # question index -> Block Kit image source

    @property
    def channel(self) -> str:
        return self.game.channel

    @property
    def lang(self) -> str:
        return self.game.lang

    def stop(self) -> None:
        self._stop.set()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    async def _sleep(self, seconds: float) -> bool:
        """Sleeps for `seconds`. Returns True if the game was stopped in the meantime."""
        try:
            await asyncio.wait_for(self._stop.wait(), timeout=max(0.0, seconds))
        except TimeoutError:
            return False
        return True

    async def _update(self, ts: str, text: str, blocks: list[dict]) -> None:
        try:
            await self.client.chat_update(channel=self.channel, ts=ts, text=text, blocks=blocks)
        except SlackApiError as e:
            log.warning("chat.update failed (%s)", e.response.get("error"))

    async def _tell_starter(self, text: str) -> None:
        try:
            await self.client.chat_postEphemeral(channel=self.channel, user=self.starter, text=text)
        except SlackApiError:
            log.warning("Could not notify %s: %s", self.starter, text)

    async def _join(self) -> None:
        try:
            await self.client.conversations_join(channel=self.channel)
        except SlackApiError as e:
            # Private channels and DMs can't be joined: the bot must be invited instead.
            log.info("conversations.join skipped (%s)", e.response.get("error"))

    async def _prepare_images(self) -> None:
        """Resolves each question's image: direct URL, or upload of the local file to Slack."""
        failed = []
        for i, q in enumerate(self.game.quiz.questions):
            if q.image_url:
                self.images[i] = {"image_url": q.image_url}
            elif q.image_path:
                key = (str(q.image_path), q.image_path.stat().st_mtime)
                file_id = _upload_cache.get(key)
                if file_id is None:
                    try:
                        # No channel: the file stays private to the bot and isn't posted anywhere.
                        # Neutral name: the original filename could give away the answer.
                        resp = await self.client.files_upload_v2(
                            file=str(q.image_path), filename=f"question{q.image_path.suffix.lower()}", title="Question"
                        )
                        file_id = resp["file"]["id"]
                        _upload_cache[key] = file_id
                    except SlackApiError as e:
                        log.warning("Upload of %s failed (%s)", q.image_path, e.response.get("error"))
                        failed.append(q.image_path.name)
                        continue
                self.images[i] = {"slack_file": {"id": file_id}}
        if failed:
            await self._tell_starter(
                t(self.lang, "runner.images_failed", names=", ".join(f"`{f}`" for f in failed))
            )

    async def _post_question(self, index: int) -> str:
        """Posts the question. If Slack rejects the image, retries then drops it as a last resort."""
        g = self.game
        q = g.quiz.questions[index]
        remaining = q.time
        attempts = IMAGE_RETRIES if "slack_file" in self.images.get(index, {}) else 1
        for attempt in range(attempts + 1):
            image = self.images.get(index) if attempt < attempts else None
            text, blocks = render.question(q, index, g.n_questions, g.id, remaining, 0, image, self.lang)
            try:
                resp = await self.client.chat_postMessage(channel=self.channel, text=text, blocks=blocks)
                return resp["ts"]
            except SlackApiError as e:
                if image is None or e.response.get("error") not in ("invalid_blocks", "invalid_arguments"):
                    raise
                log.warning("Image rejected for question %d (attempt %d): %s", index + 1, attempt + 1, e)
                if attempt == attempts - 1:
                    self.images.pop(index, None)  # last attempt: post without the image
                else:
                    await self._sleep(IMAGE_RETRY_DELAY)
        raise AssertionError("unreachable")

    async def run(self) -> None:
        try:
            await self._run()
        except SlackApiError as e:
            err = e.response.get("error")
            log.error("Game %s interrupted: %s", self.game.id, err)
            if err in ("not_in_channel", "channel_not_found"):
                await self._tell_starter(t(self.lang, "runner.cannot_post"))
            else:
                await self._tell_starter(t(self.lang, "runner.error_slack", err=err))
        except Exception:
            log.exception("Game %s crashed", self.game.id)
            await self._tell_starter(t(self.lang, "runner.error_unexpected"))
        finally:
            self.on_done(self)

    async def _run(self) -> None:
        g = self.game
        await self._join()
        await self._prepare_images()
        text, blocks = render.intro(g.quiz, self.starter, INTRO_DELAY, self.lang)
        await self.client.chat_postMessage(channel=self.channel, text=text, blocks=blocks)
        if await self._sleep(INTRO_DELAY):
            await self._post_leaderboard()
            return

        for i in range(g.n_questions):
            await self._play_question(i)
            self.n_played += 1
            if self.stopped:
                break
            if i < g.n_questions - 1 and await self._sleep(REVEAL_DELAY):
                break

        await self._post_leaderboard()

    async def _play_question(self, index: int) -> None:
        g = self.game
        # The timer only starts once the question is visible (the post may be retried).
        ts = await self._post_question(index)
        q = g.open_question(index, self.clock())
        image = self.images.get(index)

        while (remaining := g.remaining(self.clock())) > 0:
            if await self._sleep(min(TICK, remaining)):
                break
            remaining = g.remaining(self.clock())
            if remaining > 0:
                text, blocks = render.question(q, index, g.n_questions, g.id, remaining, g.n_voters, image, self.lang)
                await self._update(ts, text, blocks)

        result = g.close_question()
        text, blocks = render.reveal(result, g.n_questions, image, self.lang)
        await self._update(ts, text, blocks)

    async def _post_leaderboard(self) -> None:
        g = self.game
        text, blocks = render.leaderboard(g.quiz, g.leaderboard(), self.n_played, self.stopped, self.lang)
        await self.client.chat_postMessage(channel=self.channel, text=text, blocks=blocks)

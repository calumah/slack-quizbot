"""Building Block Kit messages. Pure functions.

Each function receives `lang` (an already-resolved language code) and translates the
chrome via `i18n.t`. The quiz content (questions, choices, explanations, sources) is not translated.
"""

from __future__ import annotations

from urllib.parse import quote

from .game import PlayerScore, QuestionResult
from .i18n import DEFAULT_LANG, t
from .quizzes import DIFFICULTY_MULTIPLIERS, LETTERS, Question, Quiz

MEDALS = ["🥇", "🥈", "🥉"]
DIFFICULTY_ICONS = {"easy": "🟢", "medium": "🟡", "hard": "🔴"}
BAR_WIDTH = 12


def _esc(text: str) -> str:
    """Escape Slack mrkdwn special characters."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _link(url: str, label: str) -> str:
    """Slack mrkdwn link. Non-ASCII and `|<>` are percent-encoded so the link can't break."""
    safe_url = quote(url, safe=":/?#[]@!$&'()*+,;=%~")
    return f"<{safe_url}|{_esc(label)}>"


def _header(text: str) -> dict:
    return {"type": "header", "text": {"type": "plain_text", "text": text[:150], "emoji": True}}


def _section(text: str) -> dict:
    return {"type": "section", "text": {"type": "mrkdwn", "text": text[:3000]}}


def _context(text: str) -> dict:
    return {"type": "context", "elements": [{"type": "mrkdwn", "text": text[:3000]}]}


def _image(source: dict | None, q: Question) -> list[dict]:
    """`source`: {"image_url": ...} or {"slack_file": {"id": ...}}, or None if there is no image."""
    if not source:
        return []
    alt = (q.image_alt or "Question image")[:2000]
    return [{"type": "image", **source, "alt_text": alt}]


def _countdown(remaining: float, total: int) -> str:
    secs = max(0, round(remaining))
    filled = round(BAR_WIDTH * min(1.0, remaining / total)) if total else 0
    return f"⏱️ `{'█' * filled}{'░' * (BAR_WIDTH - filled)}` *{secs}s*"


def _difficulty(q: Question, lang: str) -> str:
    """`🔴 Hard ×1.5` badge; `⚪ Undetermined` when the question has no difficulty (scored as medium)."""
    if not q.difficulty:
        return f"⚪ {t(lang, 'difficulty.unset')}"
    mult = f"{DIFFICULTY_MULTIPLIERS[q.difficulty]:g}"
    if lang == "fr":
        mult = mult.replace(".", ",")
    return f"{DIFFICULTY_ICONS[q.difficulty]} {t(lang, f'difficulty.{q.difficulty}')} ×{mult}"


def _title(lang: str, q_index: int, n_questions: int) -> str:
    return t(lang, "question.title", n=q_index + 1, total=n_questions)


def _flame(streak: int) -> str:
    """🔥 suffix for an ongoing streak (from 2 upward). Language-neutral."""
    return f" 🔥{streak}" if streak >= 2 else ""


# --- Messages ---------------------------------------------------------------


def intro(quiz: Quiz, starter: str, delay: int, lang: str = DEFAULT_LANG) -> tuple[str, list[dict]]:
    text = t(lang, "intro.fallback", title=quiz.title)
    blocks = [
        _header(f"🎲 {quiz.title}"),
        _section(t(lang, "intro.body", starter=starter, n=len(quiz.questions))),
        _context(t(lang, "intro.starting", delay=delay)),
    ]
    return text, blocks


def question(
    q: Question,
    q_index: int,
    n_questions: int,
    game_id: str,
    remaining: float,
    n_voters: int,
    image: dict | None = None,
    lang: str = DEFAULT_LANG,
) -> tuple[str, list[dict]]:
    text = f"{_title(lang, q_index, n_questions)} : {q.text}"
    choices = "\n".join(f"*{LETTERS[i]}* — {_esc(c)}" for i, c in enumerate(q.choices))
    voters = t(lang, "question.votes", n=n_voters)
    blocks = [
        _header(_title(lang, q_index, n_questions)),
        *_image(image, q),
        _section(f"*{_esc(q.text)}*\n\n{choices}" + (f"\n\n_{t(lang, 'question.multiple')}_" if q.multiple else "")),
        {
            "type": "actions",
            "block_id": f"vote:{game_id}:{q_index}",
            "elements": _vote_buttons(q, game_id, q_index, lang),
        },
        _context("   ·   ".join(filter(None, [_countdown(remaining, q.time), voters, _difficulty(q, lang)]))),
    ]
    return text, blocks


def reveal(
    result: QuestionResult, n_questions: int, image: dict | None = None, lang: str = DEFAULT_LANG
) -> tuple[str, list[dict]]:
    q = result.question
    good = ", ".join(LETTERS[i] for i in sorted(q.answers))
    text = t(lang, "reveal.fallback", n=result.index + 1, total=n_questions, good=good)
    max_count = max(result.counts) if any(result.counts) else 1

    lines = []
    for i, c in enumerate(q.choices):
        n = result.counts[i]
        bar = "▓" * round(BAR_WIDTH * n / max_count) if n else ""
        bar = bar.ljust(BAR_WIDTH, "░")
        label = f"*{LETTERS[i]}* — {_esc(c)}"
        if i in q.answers:
            lines.append(f"✅ {label}\n`{bar}` *{n}*")
        else:
            lines.append(f"▫️ ~{label}~\n`{bar}` {n}")

    blocks = [
        _header(t(lang, "reveal.header_done", n=result.index + 1, total=n_questions)),
        *_image(image, q),
        _section(f"*{_esc(q.text)}*"),
        _section("\n".join(lines)),
    ]
    notes = []
    if q.explanation:
        notes.append(f"💡 {_esc(q.explanation)}")
    if q.source:
        notes.append(f"📖 {_link(q.source, t(lang, 'reveal.source'))}")
    if notes:
        blocks.append(_context("   ".join(notes)))

    if result.n_voters == 0:
        verdict = t(lang, "reveal.nobody_voted")
    elif not result.winners:
        verdict = t(lang, "reveal.nobody_found", n=result.n_voters)
    else:
        names = ", ".join(f"<@{u}> (+{p}){_flame(st)}" for u, p, st in result.winners[:15])
        more = t(lang, "reveal.more", x=len(result.winners) - 15) if len(result.winners) > 15 else ""
        verdict = t(lang, "reveal.winners", k=len(result.winners), n=result.n_voters, names=names, more=more)
    blocks.append(_section(verdict))
    return text, blocks


def leaderboard(
    quiz: Quiz,
    ranking: list[tuple[str, PlayerScore]],
    n_played: int,
    stopped: bool = False,
    lang: str = DEFAULT_LANG,
) -> tuple[str, list[dict]]:
    text = t(lang, "leaderboard.fallback", title=quiz.title)
    title = t(lang, "leaderboard.title_stopped") if stopped else t(lang, "leaderboard.title_final")
    blocks: list[dict] = [_header(title), _context(t(lang, "leaderboard.subtitle", title=quiz.title, n=n_played))]
    if not ranking:
        blocks.append(_section(t(lang, "leaderboard.empty")))
        return text, blocks

    lines = []
    rank = 0
    prev: tuple[int, int] | None = None
    for pos, (user, s) in enumerate(ranking):
        key = (s.points, s.correct)
        if key != prev:
            rank = pos
            prev = key
        badge = MEDALS[rank] if rank < len(MEDALS) else f"`{rank + 1}.`"
        flame = f" · 🔥{s.best_streak}" if s.best_streak >= 2 else ""
        lines.append(f"{badge} <@{user}> — *{s.points} pts* ({s.correct}/{n_played}){flame}")
    # A section is capped at 3000 characters: split into blocks of 25 lines.
    for i in range(0, min(len(lines), 100), 25):
        blocks.append(_section("\n".join(lines[i : i + 25])))
    return text, blocks


def vote_ack(q: Question, choice: int, lang: str = DEFAULT_LANG) -> str:
    """Private confirmation of a vote on a single-answer question."""
    return t(lang, "vote.ack", letter=LETTERS[choice], choice=_esc(q.choices[choice]))


def _vote_buttons(q: Question, game_id: str, q_index: int, lang: str) -> list[dict]:
    """One button per choice; a single "pick my answers" button (opening a modal) for a multiple-answer question,
    so ticking several choices doesn't post a private message on every click."""
    if q.multiple:
        return [{
            "type": "button",
            "action_id": "multi_open",
            "style": "primary",
            "text": {"type": "plain_text", "text": t(lang, "multi.button")},
            "value": f"{game_id}:{q_index}",
        }]
    return [
        {
            "type": "button",
            "action_id": f"vote_{i}",
            "text": {"type": "plain_text", "text": LETTERS[i]},
            "value": f"{game_id}:{q_index}:{i}",
        }
        for i in range(len(q.choices))
    ]


MULTI_CALLBACK = "multi_vote"
MULTI_BLOCK, MULTI_ACTION = "selection", "choices"


def multi_modal(
    q: Question, q_index: int, n_questions: int, game_id: str, channel: str, selection: frozenset[int], lang: str
) -> dict:
    """Modal with one checkbox per choice, pre-ticked with the player's current selection."""
    options = [
        {"text": {"type": "mrkdwn", "text": f"*{LETTERS[i]}* — {_esc(c)}"[:150]}, "value": str(i)}
        for i, c in enumerate(q.choices)
    ]
    checkboxes: dict = {"type": "checkboxes", "action_id": MULTI_ACTION, "options": options}
    if selection:
        checkboxes["initial_options"] = [options[i] for i in sorted(selection)]
    return {
        "type": "modal",
        "callback_id": MULTI_CALLBACK,
        "private_metadata": f"{channel}:{game_id}:{q_index}",
        "title": {"type": "plain_text", "text": _title(lang, q_index, n_questions)[:24]},
        "submit": {"type": "plain_text", "text": t(lang, "multi.submit")},
        "close": {"type": "plain_text", "text": t(lang, "multi.close")},
        "blocks": [
            _section(f"*{_esc(q.text)}*"),
            {
                "type": "input",
                "block_id": MULTI_BLOCK,
                "optional": True,  # submitting with nothing ticked withdraws the vote
                "label": {"type": "plain_text", "text": t(lang, "multi.label")},
                "element": checkboxes,
            },
            _context(t(lang, "multi.hint")),
        ],
    }

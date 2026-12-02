"""Quiz game state. Pure logic, with no dependency on Slack."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import Enum

from .i18n import DEFAULT_LANG
from .quizzes import DIFFICULTY_MULTIPLIERS, Question, Quiz

MAX_POINTS = 1000
STREAK_BONUS = 100  # points earned per streak tier (from the 2nd correct answer in a row)
STREAK_BONUS_CAP = 5  # beyond this, the bonus stops growing


def streak_bonus(streak: int) -> int:
    """Bonus for `streak` consecutive correct answers. 0 or 1 -> no bonus."""
    if streak < 2:
        return 0
    return min(streak - 1, STREAK_BONUS_CAP) * STREAK_BONUS


class VoteResult(Enum):
    OK = "ok"
    CLOSED = "closed"  # time is up for this question
    STALE = "stale"  # vote on a question that is not the current one
    INVALID = "invalid"  # nonexistent choice


@dataclass
class PlayerScore:
    points: int = 0
    correct: int = 0
    streak: int = 0  # current run of consecutive correct answers
    best_streak: int = 0  # best streak reached during the game


@dataclass(frozen=True)
class QuestionResult:
    index: int
    question: Question
    counts: tuple[int, ...]  # number of players who selected each choice
    winners: tuple[tuple[str, int, int], ...]  # (user, points earned, streak), fastest to slowest
    n_voters: int


def points_for(remaining: float, total: float, difficulty: str | None = None) -> int:
    """Correct answer: from 500 (at the last second) to 1000 points (instant), times the
    difficulty multiplier (easy x0.75, medium x1, hard x1.5; unset = medium)."""
    multiplier = DIFFICULTY_MULTIPLIERS.get(difficulty or "medium", 1.0)
    ratio = min(max(remaining / total, 0.0), 1.0) if total > 0 else 1.0
    return round(MAX_POINTS * (0.5 + 0.5 * ratio) * multiplier)


@dataclass
class Game:
    quiz: Quiz
    channel: str
    lang: str = DEFAULT_LANG
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    current: int = -1
    opened_at: float = 0.0
    closes_at: float = 0.0
    is_open: bool = False
    # user -> (selected choices, time of their last change). One choice for a single-answer question;
    # a multiple-answer question toggles each clicked choice in or out of the selection.
    votes: dict[str, tuple[frozenset[int], float]] = field(default_factory=dict)
    scores: dict[str, PlayerScore] = field(default_factory=dict)

    @property
    def question(self) -> Question:
        return self.quiz.questions[self.current]

    @property
    def n_questions(self) -> int:
        return len(self.quiz.questions)

    def open_question(self, index: int, now: float) -> Question:
        if not 0 <= index < self.n_questions:
            raise IndexError(index)
        self.current = index
        self.opened_at = now
        self.closes_at = now + self.quiz.questions[index].time
        self.votes = {}
        self.is_open = True
        return self.question

    def remaining(self, now: float) -> float:
        return max(0.0, self.closes_at - now) if self.is_open else 0.0

    def vote(self, user: str, q_index: int, choice: int, now: float) -> VoteResult:
        if q_index != self.current:
            return VoteResult.STALE
        if not self.is_open or now >= self.closes_at:
            return VoteResult.CLOSED
        if not 0 <= choice < len(self.question.choices):
            return VoteResult.INVALID
        # The latest change is what counts, including its timestamp (speed points).
        if self.question.multiple:
            selection = self.selection(user) ^ {choice}
        else:
            selection = frozenset({choice})
        if selection:
            self.votes[user] = (selection, now)
        else:
            self.votes.pop(user, None)  # everything unticked: no vote
        return VoteResult.OK

    def set_selection(self, user: str, q_index: int, selection: frozenset[int], now: float) -> VoteResult:
        """Replaces `user`'s whole selection (multiple-answer questions, submitted from a modal)."""
        if q_index != self.current:
            return VoteResult.STALE
        if not self.is_open or now >= self.closes_at:
            return VoteResult.CLOSED
        if not all(0 <= c < len(self.question.choices) for c in selection):
            return VoteResult.INVALID
        if selection:
            self.votes[user] = (frozenset(selection), now)
        else:
            self.votes.pop(user, None)
        return VoteResult.OK

    def selection(self, user: str) -> frozenset[int]:
        """The choices `user` currently selects for the open question (empty if none)."""
        return self.votes.get(user, (frozenset(), 0.0))[0]

    @property
    def n_voters(self) -> int:
        return len(self.votes)

    def close_question(self) -> QuestionResult:
        q = self.question
        self.is_open = False
        counts = [0] * len(q.choices)
        total = q.time
        correct_users: set[str] = set()
        for user, (selection, _t) in self.votes.items():
            for choice in selection:
                counts[choice] += 1
            self.scores.setdefault(user, PlayerScore())
            if selection == q.answers:  # all the right answers, and only them
                correct_users.add(user)

        # Streaks are updated before points are awarded, so the bonus accounts for the
        # correct answer that was just validated. "Use it or lose it": anyone who did not
        # get it right (wrong answer OR no vote) has their streak reset to 0.
        for user, s in self.scores.items():
            if user in correct_users:
                s.streak += 1
                s.best_streak = max(s.best_streak, s.streak)
            else:
                s.streak = 0

        winners: list[tuple[str, int, float, int]] = []
        for user, (_selection, t) in self.votes.items():
            if user in correct_users:
                s = self.scores[user]
                awarded = points_for(self.closes_at - t, total, q.difficulty) + streak_bonus(s.streak)
                s.points += awarded
                s.correct += 1
                winners.append((user, awarded, t, s.streak))
        winners.sort(key=lambda w: w[2])
        return QuestionResult(
            index=self.current,
            question=q,
            counts=tuple(counts),
            winners=tuple((u, p, st) for u, p, _, st in winners),
            n_voters=len(self.votes),
        )

    def leaderboard(self) -> list[tuple[str, PlayerScore]]:
        return sorted(self.scores.items(), key=lambda kv: (-kv[1].points, -kv[1].correct, kv[0]))

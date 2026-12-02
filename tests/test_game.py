import pytest

from quizbot.game import Game, VoteResult, points_for, streak_bonus
from quizbot.quizzes import parse_quiz

QUIZ = parse_quiz(
    {
        "time_per_question": 10,
        "questions": [
            {"question": "Q1", "choices": ["a", "b", "c"], "answer": 1},
            {"question": "Q2", "choices": ["a", "b"], "answer": [0, 1]},
        ],
    },
    "t",
)


@pytest.fixture
def game():
    g = Game(quiz=QUIZ, channel="C1")
    g.open_question(0, now=100.0)
    return g


def test_points_range():
    assert points_for(10, 10) == 1000
    assert points_for(0, 10) == 500
    assert points_for(5, 10) == 750
    assert points_for(-3, 10) == 500


def test_vote_and_change_mind(game):
    assert game.vote("U1", 0, 0, 101) is VoteResult.OK
    assert game.vote("U1", 0, 1, 105) is VoteResult.OK  # changes their mind
    assert game.n_voters == 1
    res = game.close_question()
    assert res.counts == (0, 1, 0)
    # the latest vote's timestamp is what counts: 5 s left out of 10, streak of 1 (no bonus)
    assert res.winners == (("U1", 750, 1),)
    assert game.scores["U1"].points == 750


def test_late_and_stale_votes(game):
    assert game.vote("U1", 0, 1, 110) is VoteResult.CLOSED  # time is up
    assert game.vote("U1", 1, 1, 101) is VoteResult.STALE  # wrong question
    assert game.vote("U1", 0, 7, 101) is VoteResult.INVALID
    game.close_question()
    assert game.vote("U2", 0, 1, 101) is VoteResult.CLOSED  # question closed
    game.open_question(1, now=200)
    assert game.vote("U2", 0, 1, 201) is VoteResult.STALE  # old question


def test_wrong_answer_registers_player_with_zero(game):
    game.vote("U1", 0, 2, 101)
    res = game.close_question()
    assert res.winners == ()
    assert res.n_voters == 1
    assert game.scores["U1"].points == 0


def test_winners_sorted_by_speed_and_multi_answers(game):
    game.close_question()
    game.open_question(1, now=200)
    game.vote("slow", 1, 0, 202)
    game.vote("slow", 1, 1, 208)  # both right answers, the second one late
    game.vote("fast", 1, 1, 200.5)
    game.vote("fast", 1, 0, 201)
    game.vote("half", 1, 0, 200.1)  # only one of the two right answers: wrong
    res = game.close_question()
    assert [u for u, _p, _s in res.winners] == ["fast", "slow"]
    assert res.counts == (3, 2)


def test_leaderboard_and_ties(game):
    game.vote("A", 0, 1, 100)
    game.vote("B", 0, 1, 100)
    game.vote("C", 0, 0, 100)
    game.close_question()
    board = game.leaderboard()
    assert [u for u, _ in board] == ["A", "B", "C"]
    assert board[0][1].points == board[1][1].points == 1000
    assert board[2][1].correct == 0


def test_votes_reset_between_questions(game):
    game.vote("U1", 0, 1, 101)
    game.close_question()
    game.open_question(1, now=200)
    assert game.n_voters == 0


# --- Streaks ----------------------------------------------------------------

STREAK_QUIZ = parse_quiz(
    {
        "time_per_question": 10,
        "questions": [
            {"question": "Q1", "choices": ["a", "b"], "answer": 0},
            {"question": "Q2", "choices": ["a", "b"], "answer": 0},
            {"question": "Q3", "choices": ["a", "b"], "answer": 0},
        ],
    },
    "s",
)


def test_streak_bonus_values():
    assert streak_bonus(0) == 0
    assert streak_bonus(1) == 0  # a single correct answer is not yet a streak
    assert streak_bonus(2) == 100
    assert streak_bonus(3) == 200
    assert streak_bonus(99) == 500  # capped


def _answer(g, index, now, choice=0, user="U"):
    g.open_question(index, now=now)
    g.vote(user, index, choice, now)  # instant answer -> 1000 base points
    return g.close_question()


def test_streak_builds_and_awards_bonus():
    g = Game(quiz=STREAK_QUIZ, channel="C")
    r0 = _answer(g, 0, 100)
    assert g.scores["U"].streak == 1
    assert r0.winners == (("U", 1000, 1),)  # no bonus on the first correct answer

    r1 = _answer(g, 1, 200)
    assert g.scores["U"].streak == 2
    assert r1.winners == (("U", 1100, 2),)  # 1000 + 100 streak bonus

    r2 = _answer(g, 2, 300)
    assert g.scores["U"].streak == 3
    assert g.scores["U"].best_streak == 3
    assert r2.winners == (("U", 1200, 3),)  # 1000 + 200
    assert g.scores["U"].points == 3300


def test_streak_resets_on_wrong_answer():
    g = Game(quiz=STREAK_QUIZ, channel="C")
    _answer(g, 0, 100)
    assert g.scores["U"].streak == 1
    _answer(g, 1, 200, choice=1)  # wrong answer
    assert g.scores["U"].streak == 0
    assert g.scores["U"].best_streak == 1


def test_streak_resets_when_player_skips_a_question():
    g = Game(quiz=STREAK_QUIZ, channel="C")
    _answer(g, 0, 100)
    assert g.scores["U"].streak == 1
    g.open_question(1, now=200)  # U does not vote this round
    g.close_question()
    assert g.scores["U"].streak == 0


def test_points_scale_with_difficulty():
    assert points_for(10, 10) == points_for(10, 10, "medium") == 1000
    assert points_for(10, 10, "easy") == 750
    assert points_for(10, 10, "hard") == 1500
    assert points_for(0, 10, "hard") == 750
    assert points_for(0, 10, "easy") == 375


def test_hard_question_awards_more_points():
    quiz = parse_quiz(
        {"questions": [{"question": "Q", "choices": ["a", "b"], "answer": 0, "difficulty": "hard"}]}, "t"
    )
    game = Game(quiz=quiz, channel="C")
    game.open_question(0, 0.0)
    game.vote("U1", 0, 0, 0.0)  # instant answer
    result = game.close_question()
    assert result.winners[0][1] == 1500


def test_multiple_answers_toggle_and_need_the_exact_set():
    g = Game(quiz=parse_quiz({"questions": [
        {"question": "Even?", "choices": ["3", "4", "7", "10"], "answer": [1, 3], "time": 10},
    ]}, "t"), channel="C1")
    g.open_question(0, now=0.0)
    g.vote("exact", 0, 1, 1.0)
    g.vote("exact", 0, 3, 2.0)  # 4 and 10
    g.vote("partial", 0, 1, 1.0)  # only 4
    g.vote("extra", 0, 1, 1.0)
    g.vote("extra", 0, 3, 1.0)
    g.vote("extra", 0, 0, 1.0)  # 4, 10 and 3
    g.vote("changed", 0, 0, 1.0)
    g.vote("changed", 0, 1, 1.0)
    g.vote("changed", 0, 3, 1.0)
    g.vote("changed", 0, 0, 3.0)  # untick 3 -> 4 and 10, last change at t=3
    g.vote("gone", 0, 2, 1.0)
    g.vote("gone", 0, 2, 2.0)  # untick everything: no vote
    assert g.selection("changed") == {1, 3}
    assert g.selection("gone") == frozenset()
    assert g.n_voters == 4
    result = g.close_question()
    assert result.counts == (1, 4, 0, 3)
    assert [w[0] for w in result.winners] == ["exact", "changed"]  # sorted by time of the last change
    assert g.scores["partial"].points == 0 and g.scores["extra"].points == 0
    assert g.scores["exact"].points == points_for(8.0, 10) and g.scores["changed"].points == points_for(7.0, 10)


def test_single_answer_click_replaces_the_vote(game):
    game.vote("U1", 0, 0, 101)
    game.vote("U1", 0, 1, 102)
    assert game.selection("U1") == {1}

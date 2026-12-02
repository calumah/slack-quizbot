import json

from quizbot import render
from quizbot.game import QuestionResult
from quizbot.quizzes import parse_quiz


def _reveal(lang="en", **extra):
    q = {"question": "Q?", "choices": ["a", "b"], "answer": 0, **extra}
    question = parse_quiz({"questions": [q]}, "t").questions[0]
    _, blocks = render.reveal(QuestionResult(0, question, (1, 0), (), 1), 1, lang=lang)
    return json.dumps(blocks, ensure_ascii=False)


def test_reveal_shows_source_link_localized_and_encoded():
    out = _reveal(lang="fr", explanation="Because.", source="https://fr.wikipedia.org/wiki/Transcendance_(film)")
    assert "💡 Because." in out
    assert "<https://fr.wikipedia.org/wiki/Transcendance_(film)|En savoir plus>" in out
    out = _reveal(source="https://fr.wikipedia.org/wiki/Côte_d'Ivoire")
    assert "<https://fr.wikipedia.org/wiki/C%C3%B4te_d'Ivoire|Learn more>" in out


def test_reveal_without_explanation_or_source():
    out = _reveal()
    assert "💡" not in out and "📖" not in out
    assert "📖" in _reveal(source="https://example.com")  # source alone is enough


def _question_blocks(lang="en", **extra):
    q = {"question": "Q?", "choices": ["a", "b"], "answer": 0, **extra}
    question = parse_quiz({"questions": [q]}, "t").questions[0]
    _, blocks = render.question(question, 0, 1, "g", 10, 0, lang=lang)
    return json.dumps(blocks, ensure_ascii=False)


def test_question_always_shows_a_difficulty_badge():
    assert "🔴 Hard ×1.5" in _question_blocks(difficulty="hard")
    assert "🟢 Facile ×0,75" in _question_blocks(lang="fr", difficulty="easy")
    assert "⚪ Undetermined difficulty" in _question_blocks()
    assert "⚪ Difficulté indéterminée" in _question_blocks(lang="fr")


def test_multiple_answer_question_and_vote_ack():
    q = parse_quiz({"questions": [{"question": "Even?", "choices": ["3", "4", "7", "10"], "answer": [1, 3]}]}, "t").questions[0]
    _, blocks = render.question(q, 0, 1, "g", 10, 0, lang="fr")
    assert "Plusieurs bonnes réponses" in json.dumps(blocks, ensure_ascii=False)
    assert "B* — 4" in render.vote_ack(q, frozenset({1, 3}), "en") and "D* — 10" in render.vote_ack(q, frozenset({1, 3}), "en")
    assert "empty" in render.vote_ack(q, frozenset(), "en")
    single = parse_quiz({"questions": [{"question": "Q?", "choices": ["a", "b"], "answer": 0}]}, "t").questions[0]
    assert "Several" not in json.dumps(render.question(single, 0, 1, "g", 10, 0)[1])
    assert "A — a" in render.vote_ack(single, frozenset({0}), "en")

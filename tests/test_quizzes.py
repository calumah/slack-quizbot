import os
from pathlib import Path

import pytest

from quizbot.quizzes import (
    QUESTIONS_DEFAULT,
    QUESTIONS_MAX,
    QUESTIONS_MIN,
    QuizError,
    build_quiz,
    is_random_name,
    parse_dirs,
    parse_file,
    parse_quiz,
    scan,
    slug,
)

ROOT = Path(__file__).parent.parent
EXAMPLE = ROOT / "quizzes" / "example"
FIXTURES = Path(__file__).parent / "fixtures" / "quizzes"


def _write(path: Path, theme: str, lang: str, n: int, title: str | None = None) -> None:
    """A valid quiz file with `n` distinct questions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    head = f"theme: {theme}\nlang: {lang}\n" + (f"title: {title}\n" if title else "")
    body = "questions:\n" + "".join(
        f"  - {{question: '{theme}-{lang}-q{i}', choices: [x, y], answer: 0}}\n" for i in range(n)
    )
    path.write_text(head + body)


def _q(**kw):
    base = {"question": "Q ?", "choices": ["a", "b"], "answer": 0}
    base.update(kw)
    return {"questions": [base]}


def test_example_quiz_is_valid_in_both_languages():
    catalog = scan(EXAMPLE)
    assert catalog.errors == []
    assert catalog.themes["example"].counts() == {"en": 5, "fr": 5}
    assert catalog.themes["example"].title("fr") == "Exemple"


def test_test_fixtures_are_valid():
    assert scan(FIXTURES).errors == []


def test_local_quizzes_are_all_valid():
    """Whatever is in the local, unversioned quiz folders (default `QUIZ_DIR`) must at least be valid."""
    assert scan([ROOT / "quizzes", ROOT / "quizbot-database" / "quizzes", ROOT / "quizzes-openquizzdb"]).errors == []


def test_scan_is_recursive_and_groups_by_theme_and_lang(tmp_path):
    _write(tmp_path / "anything" / "deep" / "a.yaml", "movies", "fr", 12, title="Cinéma")
    _write(tmp_path / "b.yml", "movies", "en", 7, title="Movies")
    _write(tmp_path / "c.yaml", "music", "en", 3)
    (tmp_path / "notes.txt").write_text("ignored")
    _write(tmp_path / ".hidden" / "d.yaml", "music", "fr", 3)  # hidden folders are skipped
    catalog = scan(tmp_path)
    assert catalog.errors == []
    assert catalog.themes["movies"].counts() == {"en": 7, "fr": 12}
    assert catalog.themes["movies"].title("fr") == "Cinéma"
    assert catalog.themes["music"].counts() == {"en": 3}
    assert catalog.counts() == {"en": 10, "fr": 12}
    assert catalog.themes["music"].title("fr") == "music"  # no title: falls back to the id


def test_scan_merges_every_file_of_a_theme_and_lang(tmp_path):
    _write(tmp_path / "fr" / "movies" / "a1.yaml", "movies", "fr", 5, title="Cinéma")
    _write(tmp_path / "fr" / "movies" / "b2.yaml", "movies", "fr", 7)
    _write(tmp_path / "elsewhere.yaml", "movies", "fr", 2)
    catalog = scan(tmp_path)
    assert catalog.errors == []
    assert catalog.themes["movies"].counts() == {"fr": 14}
    assert catalog.themes["movies"].title("fr") == "Cinéma"
    assert catalog.themes["movies"].sources["fr"] == ["elsewhere.yaml", "fr/movies/a1.yaml", "fr/movies/b2.yaml"]


def test_scan_merges_same_theme_across_roots(tmp_path):
    mine, imported = tmp_path / "mine", tmp_path / "imported"
    _write(mine / "fr" / "history.yaml", "history", "fr", 5, title="Histoire")
    _write(mine / "en" / "history.yaml", "history", "en", 6)
    _write(imported / "fr" / "history.yaml", "history", "fr", 8, title="Histoire (import)")
    _write(imported / "fr" / "arts.yaml", "arts", "fr", 7)
    catalog = scan([mine, imported, tmp_path / "missing"])
    assert catalog.errors == []
    history = catalog.themes["history"]
    assert history.counts() == {"en": 6, "fr": 13}
    assert history.title("fr") == "Histoire"  # first root giving a title wins
    assert history.sources["fr"] == ["mine/fr/history.yaml", "imported/fr/history.yaml"]
    assert catalog.themes["arts"].counts() == {"fr": 7}


def test_scan_accepts_the_same_file_name_in_several_folders(tmp_path):
    _write(tmp_path / "fr" / "movies" / "questions.yaml", "movies", "fr", 5)
    _write(tmp_path / "fr" / "movies" / "classics" / "questions.yaml", "movies", "fr", 3)
    _write(tmp_path / "en" / "movies" / "questions.yaml", "movies", "en", 4)
    catalog = scan(tmp_path)
    assert catalog.errors == []
    assert catalog.themes["movies"].counts() == {"en": 4, "fr": 8}


def test_scan_labels_roots_with_the_same_name(tmp_path):
    local, db = tmp_path / "quizzes", tmp_path / "quizbot-database" / "quizzes"
    _write(local / "x.yaml", "movies", "fr", 5)
    (db / "fr").mkdir(parents=True)
    (db / "fr" / "bad.yaml").write_text("questions: [\n")
    catalog = scan([local, db])
    assert catalog.themes["movies"].sources["fr"] == ["quizzes/x.yaml"]
    assert [p for p, _ in catalog.errors] == ["quizbot-database/quizzes/fr/bad.yaml"]


def test_scan_skips_languages_the_bot_does_not_support(tmp_path):
    _write(tmp_path / "es" / "movies.yaml", "movies", "es", 5)
    _write(tmp_path / "pt" / "movies.yaml", "movies", "pt-BR", 5)
    _write(tmp_path / "fr" / "movies.yaml", "movies", "fr", 6)
    (tmp_path / "bad.yaml").write_text("theme: movies\nlang: 42\nquestions: []\n")
    catalog = scan(tmp_path)
    assert catalog.themes["movies"].counts() == {"fr": 6}
    assert [p for p, _ in catalog.errors] == ["bad.yaml"]  # a malformed lang is still an error


def test_parse_dirs():
    sep = os.pathsep
    assert parse_dirs(f"quizzes{sep} ../more {sep}{sep}") == [Path("quizzes"), Path("../more")]
    assert parse_dirs("") == []


def test_scan_reports_invalid_files(tmp_path):
    (tmp_path / "ko.yaml").write_text("theme: x\nlang: fr\nquestions: []\n")
    (tmp_path / "bad.yaml").write_text("questions: [\n")
    paths = {p for p, _ in scan(tmp_path).errors}
    assert paths == {"ko.yaml", "bad.yaml"}


@pytest.mark.parametrize(
    "extra, msg",
    [
        ({}, "theme"),
        ({"theme": "Movies"}, "theme"),
        ({"theme": "movies"}, "lang"),
        ({"theme": "movies", "lang": "zz"}, "lang"),
        ({"theme": "movies", "lang": "fr", "title": 3}, "title"),
    ],
)
def test_parse_file_requires_theme_and_lang(extra, msg):
    with pytest.raises(QuizError, match=msg):
        parse_file({**_q(), **extra}, "f.yaml")


def test_parse_file_normalizes_lang():
    assert parse_file({**_q(), "theme": "movies", "lang": "FR-fr"}, "f.yaml").lang == "fr"


def test_find_theme_by_id_or_title_slug(tmp_path):
    _write(tmp_path / "a.yaml", "video-games", "fr", 5, title="Jeux vidéo")
    catalog = scan(tmp_path)
    assert slug("Jeux vidéo") == "jeux-video"
    for name in ("video-games", "VIDEO-GAMES", "jeux-vidéo", "jeux-video"):
        assert catalog.find(name).id == "video-games"
    assert catalog.find("nope") is None


@pytest.mark.parametrize(
    "data, msg",
    [
        (_q(choices=["seul"]), "choices"),
        (_q(choices=list("abcdefghijk")), "choices"),
        (_q(answer=2), "out of range"),
        (_q(answer="a"), "answer"),
        (_q(answer=True), "answer"),
        (_q(answer=[]), "answer"),
        (_q(time=2), "time"),
        (_q(question=""), "question"),
        (_q(source="wikipedia.org/x"), "source"),
        (_q(source=3), "source"),
        ({"questions": []}, "questions"),
        ([], "object"),
    ],
)
def test_invalid_quizzes(data, msg):
    with pytest.raises(QuizError, match=msg):
        parse_quiz(data, "t")


# --- Building a game ----------------------------------------------------------


@pytest.mark.parametrize("name", ["random", "Random", "aléatoire", "ALEATOIRE", "alea"])
def test_is_random_name_accepts_keywords(name):
    assert is_random_name(name)


@pytest.mark.parametrize("name", ["movies", "randomness", ""])
def test_is_random_name_rejects_others(name):
    assert not is_random_name(name)


@pytest.fixture
def catalog(tmp_path):
    _write(tmp_path / "fr" / "movies.yaml", "movies", "fr", 40, title="Cinéma")
    _write(tmp_path / "en" / "movies.yaml", "movies", "en", 3, title="Movies")
    _write(tmp_path / "fr" / "music.yaml", "music", "fr", 20)
    return scan(tmp_path)


def test_theme_quiz_draws_random_questions_in_lang(catalog):
    quiz = build_quiz(catalog, "movies", "fr", 8, "Random")
    assert quiz.name == "movies"
    assert quiz.title == "Cinéma"
    assert len(quiz.questions) == 8 == len(set(quiz.questions))
    assert all(q.text.startswith("movies-fr-") for q in quiz.questions)


def test_theme_quiz_count_default_and_clamp(catalog):
    assert len(build_quiz(catalog, "movies", "fr", None, "t").questions) == QUESTIONS_DEFAULT
    assert len(build_quiz(catalog, "movies", "fr", 100, "t").questions) == QUESTIONS_MAX
    assert len(build_quiz(catalog, "movies", "fr", 1, "t").questions) == QUESTIONS_MIN
    assert len(build_quiz(catalog, "movies", "en", 10, "t").questions) == 3  # all there is


def test_theme_quiz_errors(catalog):
    with pytest.raises(QuizError, match="not found"):
        build_quiz(catalog, "nope", "fr", 10, "t")
    with pytest.raises(QuizError, match="no questions in `en`.*`fr`"):
        build_quiz(catalog, "music", "en", 10, "t")


def test_random_quiz_mixes_themes_in_lang(catalog):
    quiz = build_quiz(catalog, "random", "fr", 25, "My title")
    assert quiz.name == "random"
    assert quiz.title == "My title"
    assert len(quiz.questions) == 25
    assert {q.text.split("-")[0] for q in quiz.questions} <= {"movies", "music"}
    assert all("-fr-" in q.text for q in quiz.questions)


def test_random_quiz_errors_when_lang_empty(tmp_path):
    _write(tmp_path / "a.yaml", "movies", "fr", 5)
    with pytest.raises(QuizError, match="No question"):
        build_quiz(scan(tmp_path), "random", "en", 5, "t")


# --- Images -----------------------------------------------------------------

FLAG = "https://upload.wikimedia.org/wikipedia/commons/thumb/4/4b/Flag_of_Chad.svg/330px-Flag_of_Chad.svg.png"


def test_image_url():
    quiz = parse_quiz(
        {
            "questions": [
                {**_q()["questions"][0], "image": f" {FLAG} ", "image_alt": "x"},
                {**_q()["questions"][0], "image": "https://example.com/photo.JPG?size=large"},
                {**_q()["questions"][0], "image": "https://example.com/render?id=3"},  # no extension: allowed
            ]
        },
        "t",
    )
    assert quiz.questions[0].image_url == FLAG
    assert quiz.questions[0].image_alt == "x"
    assert quiz.questions[1].image_url.endswith("?size=large")
    assert quiz.questions[2].image_url == "https://example.com/render?id=3"


@pytest.mark.parametrize(
    "image, msg",
    [
        ("images/flag.png", "http"),  # local files are no longer supported
        ("../flag.png", "http"),
        ("ftp://example.com/a.png", "http"),
        (42, "http"),
        ("https://example.com/a.webp", "format"),
        ("https://commons.wikimedia.org/wiki/File:Flag_of_Chad.svg", "thumbnail"),
        ("https://example.com/" + "a" * 3000 + ".png", "too long"),
    ],
)
def test_invalid_images(image, msg):
    data = {"questions": [{**_q()["questions"][0], "image": image}]}
    with pytest.raises(QuizError, match=msg):
        parse_quiz(data, "t")


def test_example_images_are_urls():
    example = scan(EXAMPLE).themes["example"]
    for questions in example.questions.values():
        with_image = [q for q in questions if q.image_url]
        assert with_image and all(q.image_url.startswith("https://") for q in with_image)


def test_source_url_is_parsed():
    quiz = parse_quiz(_q(source=" https://fr.wikipedia.org/wiki/Canberra "), "t")
    assert quiz.questions[0].source == "https://fr.wikipedia.org/wiki/Canberra"
    assert parse_quiz(_q(), "t").questions[0].source is None


def test_difficulty_per_file_and_per_question():
    data = {
        "difficulty": "hard",
        "questions": [
            {"question": "A", "choices": ["a", "b"], "answer": 0},
            {"question": "B", "choices": ["a", "b"], "answer": 0, "difficulty": "easy"},
        ],
    }
    quiz = parse_quiz(data, "t")
    assert [q.difficulty for q in quiz.questions] == ["hard", "easy"]
    assert parse_quiz(_q(), "t").questions[0].difficulty is None


@pytest.mark.parametrize("data", [_q(difficulty="extreme"), {**_q(), "difficulty": 3}])
def test_invalid_difficulty(data):
    with pytest.raises(QuizError, match="difficulty"):
        parse_quiz(data, "t")


def test_example_theme_is_hidden_but_playable(tmp_path):
    _write(tmp_path / "example.yaml", "example", "en", 5)
    _write(tmp_path / "movies.yaml", "movies", "en", 6)
    catalog = scan(tmp_path)
    assert list(catalog.visible()) == ["movies"]
    assert catalog.counts() == {"en": 6}  # totals ignore the hidden theme
    assert build_quiz(catalog, "example", "en", 5, "t").name == "example"  # still playable by name
    random_quiz = build_quiz(catalog, "random", "en", 25, "t")
    assert len(random_quiz.questions) == 6  # random games never draw from it

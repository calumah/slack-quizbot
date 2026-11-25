"""Loading and validation of quizzes in YAML format.

Quiz files can live anywhere under the quizzes folder (any sub-folder layout). Each file
declares the `theme` it belongs to and the `lang` its questions are written in, and there is
one file per (theme, lang). A game draws 5 to 25 random questions from a theme in a language,
or from every theme in that language for the random keyword.
"""

from __future__ import annotations

import random
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from quizbot.i18n import normalize_lang

MAX_CHOICES = 10
LETTERS = "ABCDEFGHIJ"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif"}  # formats Slack accepts in an image block

# Number of questions drawn for a game (clamped to MIN..MAX).
QUESTIONS_MIN = 5
QUESTIONS_MAX = 25
QUESTIONS_DEFAULT = 10

# Difficulty: multiplies the speed points of a correct answer. Unset counts as medium.
DIFFICULTY_MULTIPLIERS = {"easy": 0.75, "medium": 1.0, "hard": 1.5}

# "Random" theme: draw questions from across every theme.
RANDOM_KEYWORDS = frozenset({"random", "aleatoire", "aléatoire", "alea"})

THEME_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _check_difficulty(value: object, loc: str) -> str | None:
    if value is None:
        return None
    if value not in DIFFICULTY_MULTIPLIERS:
        raise QuizError(f"{loc}: 'difficulty' must be one of {', '.join(DIFFICULTY_MULTIPLIERS)}")
    return value


class QuizError(ValueError):
    """Invalid or missing quiz."""


@dataclass(frozen=True)
class Question:
    text: str
    choices: tuple[str, ...]
    answers: frozenset[int]
    time: int
    explanation: str | None = None
    difficulty: str | None = None  # key of DIFFICULTY_MULTIPLIERS, None = unspecified (medium)
    source: str | None = None  # URL to learn more (e.g. a Wikipedia article), shown with the answer
    image_url: str | None = None  # publicly hosted image
    image_path: Path | None = None  # local image, uploaded to Slack when the quiz starts
    image_alt: str | None = None


@dataclass(frozen=True)
class Quiz:
    name: str
    title: str
    questions: tuple[Question, ...] = field(default_factory=tuple)


def _parse_image(
    raw: dict, loc: str, base_dir: Path | None, root: Path | None = None
) -> tuple[str | None, Path | None]:
    """Local paths are relative to `base_dir` (the YAML file's folder) and must stay inside
    `root` (the quizzes folder, defaults to `base_dir`)."""
    image = raw.get("image")
    if image is None:
        return None, None
    if not isinstance(image, str) or not image.strip():
        raise QuizError(f"{loc}: 'image' must be a URL or a file path")
    image = image.strip()
    if image.startswith(("http://", "https://")):
        if len(image) > 3000:
            raise QuizError(f"{loc}: image URL too long (3000 characters max)")
        return image, None
    if base_dir is None:
        raise QuizError(f"{loc}: local image not possible without a reference folder")
    root = (root or base_dir).resolve()
    path = (base_dir.resolve() / image).resolve()
    if not path.is_relative_to(root):
        raise QuizError(f"{loc}: the image must be inside the quizzes folder ({image})")
    if path.suffix.lower() not in IMAGE_EXTS:
        raise QuizError(f"{loc}: unsupported image format ({path.suffix}), use png, jpg or gif")
    if not path.is_file():
        raise QuizError(f"{loc}: image not found ({image})")
    return None, path


def _parse_question(
    raw: object,
    idx: int,
    default_time: int,
    where: str,
    base_dir: Path | None = None,
    root: Path | None = None,
    default_difficulty: str | None = None,
) -> Question:
    loc = f"{where}, question {idx + 1}"
    if not isinstance(raw, dict):
        raise QuizError(f"{loc}: must be an object")

    text = raw.get("question")
    if not isinstance(text, str) or not text.strip():
        raise QuizError(f"{loc}: missing or empty 'question' field")

    choices = raw.get("choices")
    if not isinstance(choices, list) or not (2 <= len(choices) <= MAX_CHOICES):
        raise QuizError(f"{loc}: 'choices' must be a list of 2 to {MAX_CHOICES} items")
    choices_t = tuple(str(c) for c in choices)

    answer = raw.get("answer")
    answers_list = answer if isinstance(answer, list) else [answer]
    if not answers_list or not all(isinstance(a, int) and not isinstance(a, bool) for a in answers_list):
        raise QuizError(f"{loc}: 'answer' must be an index (integer) or a list of indices")
    for a in answers_list:
        if not 0 <= a < len(choices_t):
            raise QuizError(f"{loc}: 'answer' {a} out of range (0 to {len(choices_t) - 1})")

    time = raw.get("time", default_time)
    if not isinstance(time, int) or isinstance(time, bool) or time < 5:
        raise QuizError(f"{loc}: 'time' must be an integer >= 5")

    explanation = raw.get("explanation")
    if explanation is not None and not isinstance(explanation, str):
        raise QuizError(f"{loc}: 'explanation' must be text")

    difficulty = _check_difficulty(raw.get("difficulty", default_difficulty), loc)

    source = raw.get("source")
    if source is not None:
        if not isinstance(source, str) or not source.strip().startswith(("http://", "https://")):
            raise QuizError(f"{loc}: 'source' must be an http(s) URL")
        source = source.strip()
        if len(source) > 2000:
            raise QuizError(f"{loc}: 'source' URL too long (2000 characters max)")

    image_url, image_path = _parse_image(raw, loc, base_dir, root)
    image_alt = raw.get("image_alt")
    if image_alt is not None and not isinstance(image_alt, str):
        raise QuizError(f"{loc}: 'image_alt' must be text")

    return Question(
        text.strip(),
        choices_t,
        frozenset(answers_list),
        time,
        explanation,
        difficulty=difficulty,
        source=source,
        image_url=image_url,
        image_path=image_path,
        image_alt=image_alt,
    )


def _parse_questions(
    data: object, where: str, base_dir: Path | None, root: Path | None
) -> tuple[Question, ...]:
    if not isinstance(data, dict):
        raise QuizError(f"{where}: the file must contain a YAML object")
    default_time = data.get("time_per_question", 20)
    if not isinstance(default_time, int) or isinstance(default_time, bool) or default_time < 5:
        raise QuizError(f"{where}: 'time_per_question' must be an integer >= 5")
    default_difficulty = _check_difficulty(data.get("difficulty"), where)
    questions = data.get("questions")
    if not isinstance(questions, list) or not questions:
        raise QuizError(f"{where}: 'questions' must be a non-empty list")
    return tuple(
        _parse_question(q, i, default_time, where, base_dir, root, default_difficulty) for i, q in enumerate(questions)
    )


def parse_quiz(data: object, name: str, base_dir: Path | None = None) -> Quiz:
    """A standalone quiz from YAML data (no theme/lang needed). `base_dir`: reference folder
    for local image paths."""
    questions = _parse_questions(data, f"quiz '{name}'", base_dir, None)
    return Quiz(name=name, title=str(data.get("title") or name), questions=questions)


@dataclass(frozen=True)
class QuizFile:
    """One YAML file: a batch of questions for a theme, in one language."""

    theme: str
    lang: str
    title: str | None
    questions: tuple[Question, ...]


def parse_file(data: object, where: str, base_dir: Path | None = None, root: Path | None = None) -> QuizFile:
    questions = _parse_questions(data, where, base_dir, root)
    theme = data.get("theme")
    if not isinstance(theme, str) or not THEME_ID_RE.match(theme.strip()):
        raise QuizError(f"{where}: 'theme' is required (lowercase id, e.g. `movies`, `video-games`)")
    raw_lang = data.get("lang")
    lang = normalize_lang(raw_lang) if isinstance(raw_lang, str) else None
    if lang is None:
        raise QuizError(f"{where}: 'lang' is required and must be a supported language code (e.g. `en`, `fr`)")
    title = data.get("title")
    if title is not None and not isinstance(title, str):
        raise QuizError(f"{where}: 'title' must be text")
    return QuizFile(theme.strip(), lang, title.strip() if title else None, questions)

def slug(text: str) -> str:
    """`Jeux vidéo` -> `jeux-video`: lowercase, no accents, dashes."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


@dataclass
class Theme:
    id: str
    titles: dict[str, str] = field(default_factory=dict)  # lang -> display name
    questions: dict[str, list[Question]] = field(default_factory=dict)  # lang -> questions
    sources: dict[str, str] = field(default_factory=dict)  # lang -> file path (one file per theme and lang)

    def title(self, lang: str) -> str:
        return self.titles.get(lang) or next(iter(self.titles.values()), self.id)

    def counts(self) -> dict[str, int]:
        return {lang: len(qs) for lang, qs in sorted(self.questions.items())}


@dataclass
class Catalog:
    themes: dict[str, Theme] = field(default_factory=dict)
    errors: list[tuple[str, QuizError]] = field(default_factory=list)  # (relative path, error)

    def find(self, name: str) -> Theme | None:
        """A theme by id, or by the slug of one of its titles (`/quiz start cinéma`)."""
        key = slug(name)
        if key in self.themes:
            return self.themes[key]
        for theme in self.themes.values():
            if any(slug(t) == key for t in theme.titles.values()):
                return theme
        return None

    def counts(self) -> dict[str, int]:
        """Total number of questions per language, across every theme."""
        totals: dict[str, int] = {}
        for theme in self.themes.values():
            for lang, n in theme.counts().items():
                totals[lang] = totals.get(lang, 0) + n
        return dict(sorted(totals.items()))


def _quiz_files(directory: Path) -> list[Path]:
    """Every YAML file under `directory`, recursively, skipping hidden files and folders."""
    if not directory.is_dir():
        return []
    return sorted(
        p
        for p in directory.rglob("*")
        if p.suffix in (".yaml", ".yml")
        and p.is_file()
        and not any(part.startswith(".") for part in p.relative_to(directory).parts)
    )


def scan(directory: Path) -> Catalog:
    """Load every quiz file under `directory`. Invalid files are collected in `errors`."""
    catalog = Catalog()
    for path in _quiz_files(directory):
        rel = path.relative_to(directory).as_posix()
        try:
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
            except yaml.YAMLError as e:
                raise QuizError(f"{rel}: invalid YAML ({e})") from e
            qf = parse_file(data, rel, base_dir=path.parent, root=directory)
        except QuizError as e:
            catalog.errors.append((rel, e))
            continue
        theme = catalog.themes.setdefault(qf.theme, Theme(qf.theme))
        if qf.lang in theme.questions:
            other = theme.sources[qf.lang]
            catalog.errors.append(
                (rel, QuizError(f"{rel}: theme '{qf.theme}' in `{qf.lang}` is already defined by {other}"))
            )
            continue
        theme.questions[qf.lang] = list(qf.questions)
        theme.sources[qf.lang] = rel
        if qf.title:
            theme.titles[qf.lang] = qf.title
    catalog.themes = dict(sorted(catalog.themes.items()))
    return catalog


def is_random_name(name: str) -> bool:
    """Whether `name` is the reserved keyword for the random theme (any case)."""
    return name.strip().lower() in RANDOM_KEYWORDS


def clamp_count(count: int | None) -> int:
    if count is None:
        return QUESTIONS_DEFAULT
    return max(QUESTIONS_MIN, min(count, QUESTIONS_MAX))


def build_quiz(catalog: Catalog, name: str, lang: str, count: int | None, random_title: str) -> Quiz:
    """A game of `count` questions (clamped, 10 by default) drawn at random from theme `name`
    in `lang`, or from every theme for the random keyword. Fewer if not enough exist."""
    if is_random_name(name):
        pool = [q for theme in catalog.themes.values() for q in theme.questions.get(lang, [])]
        if not pool:
            raise QuizError(f"No question available in `{lang}` for a random quiz.")
        quiz_name, title = "random", random_title
    else:
        theme = catalog.find(name)
        if theme is None:
            raise QuizError(f"Theme '{name}' not found. Type `/quiz list` to see the themes.")
        pool = theme.questions.get(lang, [])
        if not pool:
            available = ", ".join(f"`{code}`" for code in theme.counts()) or "none"
            raise QuizError(f"Theme '{theme.id}' has no questions in `{lang}` (available: {available}).")
        quiz_name, title = theme.id, theme.title(lang)
    chosen = random.sample(pool, min(clamp_count(count), len(pool)))
    return Quiz(name=quiz_name, title=title, questions=tuple(chosen))

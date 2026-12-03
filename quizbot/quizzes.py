"""Loading and validation of quizzes in YAML format.

Quiz files can live anywhere under one or more quiz folders (any sub-folder layout). Each file
declares the `theme` it belongs to and the `lang` its questions are written in; all the files of a
(theme, lang), in any folder, add their questions to the same theme. A game draws 5 to 25 random questions from a theme in a language,
or from every theme in that language for the random keyword.
"""

from __future__ import annotations

import os
import random
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

import yaml

from quizbot.i18n import normalize_lang

MAX_CHOICES = 10
LETTERS = "ABCDEFGHIJ"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif"}  # formats Slack accepts in an image block
IMAGE_URL_MAX = 3000

# Number of questions drawn for a game (clamped to MIN..MAX).
QUESTIONS_MIN = 5
QUESTIONS_MAX = 25
QUESTIONS_DEFAULT = 10

# Difficulty: multiplies the speed points of a correct answer. Unset counts as medium.
DIFFICULTY_MULTIPLIERS = {"easy": 0.75, "medium": 1.0, "hard": 1.5}

# "Random" theme: draw questions from across every theme.
RANDOM_KEYWORDS = frozenset({"random", "aleatoire", "aléatoire", "alea"})

THEME_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
# Debug/demo themes: playable by name, but hidden from `/quiz list` and never drawn by a random game.
HIDDEN_THEMES = frozenset({"example"})
# A well-formed language code (`es`, `pt-BR`): files in a language the bot can't play yet are skipped, not errors.
LANG_CODE_RE = re.compile(r"^[a-z]{2,3}([-_][A-Za-z0-9]+)?$")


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
    image_url: str | None = None  # public http(s) image URL (e.g. a Wikimedia Commons PNG thumbnail)
    image_alt: str | None = None

    @property
    def multiple(self) -> bool:
        """Several right answers: players must select all of them (and only them)."""
        return len(self.answers) > 1


@dataclass(frozen=True)
class Quiz:
    name: str
    title: str
    questions: tuple[Question, ...] = field(default_factory=tuple)


def _parse_image(raw: dict, loc: str) -> str | None:
    """`image` must be a public http(s) URL that Slack can fetch, in a format its image block
    supports (png, jpg, gif). Local files are not supported."""
    image = raw.get("image")
    if image is None:
        return None
    if not isinstance(image, str) or not image.strip().startswith(("http://", "https://")):
        raise QuizError(f"{loc}: 'image' must be an http(s) URL (local files are not supported)")
    image = image.strip()
    if len(image) > IMAGE_URL_MAX:
        raise QuizError(f"{loc}: image URL too long ({IMAGE_URL_MAX} characters max)")
    suffix = PurePosixPath(urlparse(image).path).suffix.lower()
    if suffix and suffix not in IMAGE_EXTS:
        hint = ""
        if suffix == ".svg":
            hint = " For Wikimedia Commons, use the PNG thumbnail URL (upload.wikimedia.org/…/330px-….png)."
        raise QuizError(f"{loc}: unsupported image format ({suffix}), Slack needs png, jpg or gif.{hint}")
    return image


def _parse_question(
    raw: object,
    idx: int,
    default_time: int,
    where: str,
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

    image_url = _parse_image(raw, loc)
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
        image_alt=image_alt,
    )


def _parse_questions(data: object, where: str) -> tuple[Question, ...]:
    if not isinstance(data, dict):
        raise QuizError(f"{where}: the file must contain a YAML object")
    default_time = data.get("time_per_question", 20)
    if not isinstance(default_time, int) or isinstance(default_time, bool) or default_time < 5:
        raise QuizError(f"{where}: 'time_per_question' must be an integer >= 5")
    default_difficulty = _check_difficulty(data.get("difficulty"), where)
    questions = data.get("questions")
    if not isinstance(questions, list) or not questions:
        raise QuizError(f"{where}: 'questions' must be a non-empty list")
    return tuple(_parse_question(q, i, default_time, where, default_difficulty) for i, q in enumerate(questions))


def parse_quiz(data: object, name: str) -> Quiz:
    """A standalone quiz from YAML data (no theme/lang needed)."""
    questions = _parse_questions(data, f"quiz '{name}'")
    return Quiz(name=name, title=str(data.get("title") or name), questions=questions)


@dataclass(frozen=True)
class QuizFile:
    """One YAML file: a batch of questions for a theme, in one language."""

    theme: str
    lang: str
    title: str | None
    questions: tuple[Question, ...]


def parse_file(data: object, where: str) -> QuizFile:
    questions = _parse_questions(data, where)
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
    sources: dict[str, list[str]] = field(default_factory=dict)  # lang -> files (one per root directory)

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

    def visible(self) -> dict[str, Theme]:
        """The themes listed to players and used by random games (everything but HIDDEN_THEMES)."""
        return {tid: theme for tid, theme in self.themes.items() if tid not in HIDDEN_THEMES}

    def counts(self) -> dict[str, int]:
        """Total number of questions per language, across every visible theme."""
        totals: dict[str, int] = {}
        for theme in self.visible().values():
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


def _unsupported_lang(data: object) -> bool:
    """Whether the file is written in a valid language code that the bot doesn't support (yet)."""
    lang = data.get("lang") if isinstance(data, dict) else None
    return isinstance(lang, str) and bool(LANG_CODE_RE.match(lang.strip())) and normalize_lang(lang) is None


def _root_labels(roots: list[Path]) -> dict[Path, str]:
    """Each root's path relative to their common parent (`quizzes`, `quizbot-database/quizzes`)."""
    resolved = {root: root.resolve() for root in roots}
    common = Path(os.path.commonpath(list(resolved.values())))
    return {root: (path.relative_to(common).as_posix() if path != common else path.name) for root, path in resolved.items()}


def parse_dirs(value: str) -> list[Path]:
    """`QUIZ_DIR` value -> directories: several paths separated by `os.pathsep` (`:` on Linux/macOS)."""
    return [Path(part.strip()) for part in value.split(os.pathsep) if part.strip()]


def scan(directories: Path | Sequence[Path]) -> Catalog:
    """Load every quiz file under one or more root directories. Invalid files are collected in `errors`.

    All the files of a (theme, lang) are merged, whatever their folder or root (e.g. many small files per
    theme, your own questions + an imported set); the first file (roots in order, then path order) that
    gives a title wins. Files in a language the bot doesn't support (e.g. `es`) are skipped. With several
    roots, paths are prefixed with a short root label (`quizzes/…`, `quizbot-database/quizzes/…`)."""
    roots = [directories] if isinstance(directories, Path) else list(directories)
    labels = _root_labels(roots) if len(roots) > 1 else {}
    catalog = Catalog()
    for root in roots:
        for path in _quiz_files(root):
            rel = path.relative_to(root).as_posix()
            if labels:
                rel = f"{labels[root]}/{rel}"
            try:
                try:
                    data = yaml.safe_load(path.read_text(encoding="utf-8"))
                except yaml.YAMLError as e:
                    raise QuizError(f"{rel}: invalid YAML ({e})") from e
                if _unsupported_lang(data):
                    continue
                qf = parse_file(data, rel)
            except QuizError as e:
                catalog.errors.append((rel, e))
                continue
            theme = catalog.themes.setdefault(qf.theme, Theme(qf.theme))
            theme.questions.setdefault(qf.lang, []).extend(qf.questions)
            theme.sources.setdefault(qf.lang, []).append(rel)
            if qf.title:
                theme.titles.setdefault(qf.lang, qf.title)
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
        pool = [q for theme in catalog.visible().values() for q in theme.questions.get(lang, [])]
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

"""Bulk import of questions from OpenQuizzDB (https://www.openquizzdb.org), licensed CC BY-SA 4.0.

The site lists ~650 quizzes by category; each free download holds 4 French questions in
its own YAML format:

    thème: Johnny Depp au cinéma
    quizz:
        - question: ...
          propositions: [...]
          réponse: <text of the right proposition>
          anecdote: ...  (-> explanation)
          wikipédia: https://fr.wikipedia.org/wiki/...  (-> source, unless it's a bare placeholder)

Imported questions are converted to our format and written into the `fr` file of the target
theme in their own quiz folder, `quizzes-openquizzdb/` by default (gitignored: the content stays
CC BY-SA and never mixes with your own questions, which the bot merges in from `quizzes/` or any
other folder listed in `QUIZ_DIR`). Each category is a generated block delimited by markers;
re-running an import replaces that block only. Downloads are cached in `.cache/openquizzdb/`.

Usage:
    uv run python -m quizbot.openquizzdb list
    uv run python -m quizbot.openquizzdb import CINEMA=movies GEOGRAPHIE=geography:Géographie
"""

from __future__ import annotations

import argparse
import html
import re
import sys
import time
import urllib.request
import zlib
from dataclasses import dataclass
from pathlib import Path
from random import Random

import yaml

from quizbot.quizzes import THEME_ID_RE, QuizError, parse_file, scan

SITE = "https://www.openquizzdb.org"
LISTING_URL = f"{SITE}/listing"
DOWNLOAD_PAGE_URL = f"{SITE}/download.php?id={{id}}"
USER_AGENT = "QuizBot importer (Slack quiz bot; respects CC BY-SA attribution)"
LANG = "fr"  # OpenQuizzDB only publishes French content

BEGIN = "# >>> openquizzdb {category} (generated, do not edit by hand) >>>"
END = "# <<< openquizzdb {category} <<<"
ATTRIBUTION = (
    "# Source: OpenQuizzDB - {site} - licensed CC BY-SA 4.0"
    " (https://creativecommons.org/licenses/by-sa/4.0/).\n"
    "# Re-run `uv run python -m quizbot.openquizzdb import {category}=<theme>` to refresh this block."
)


@dataclass(frozen=True)
class ListedQuiz:
    id: int
    title: str
    category: str


# --- Parsing (pure, tested) -------------------------------------------------


def parse_listing(page: str) -> list[ListedQuiz]:
    """Quizzes of the listing page, with the category section each one sits in."""
    sections = [(m.start(), m.group(1)) for m in re.finditer(r'<div id="([A-Z]+)"></div></td></tr>', page)]
    out = []
    for m in re.finditer(r'onclick="goq\((\d+)\)"[^>]*>(.*?)</td>', page):
        before = [name for pos, name in sections if pos < m.start()]
        if not before:
            continue
        title = html.unescape(re.sub(r"<[^>]+>", "", m.group(2))).strip()
        out.append(ListedQuiz(int(m.group(1)), title, before[-1]))
    return out


def find_yaml_url(download_page: str) -> str | None:
    m = re.search(r'href="(https://download\.openquizzdb\.org/[^"]+\.yaml)"', download_page)
    return m.group(1) if m else None


def _clean(text: object) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
        value = value.replace("''", "'") if value and "'" in value else value
    return value


def parse_source(raw: str) -> tuple[str, list[dict]]:
    """(theme, items) from an OpenQuizzDB "YAML" file. Their files are often not valid YAML
    (`mise à jour: -`, unquoted ` : ` in French text), so this reads the fixed line layout
    instead: `key: value` lines, with `- ` items under `propositions:`."""
    theme = ""
    items: list[dict] = []
    current: dict | None = None
    in_props = False
    for line in raw.lstrip("\ufeff").splitlines():
        stripped = line.strip()
        if not stripped or stripped == "---":
            continue
        m = re.match(r"^(?:- )?([^\s:][^:]*?):(?:\s(.*))?$", stripped)
        if line.startswith("thème:"):
            theme = _unquote(line.split(":", 1)[1])
        elif stripped.startswith("- id:"):
            current = {"propositions": []}
            items.append(current)
            in_props = False
        elif current is not None and stripped == "propositions:":
            in_props = True
        elif current is not None and in_props and stripped.startswith("- "):
            current["propositions"].append(_unquote(stripped[2:]))
        elif current is not None and m:
            in_props = False
            current[m.group(1)] = _unquote(m.group(2) or "")
    return theme, items


def convert(raw: str, source: str) -> tuple[str, list[dict]]:
    """(quiz title, questions in our format) from an OpenQuizzDB file. Questions whose
    answer doesn't match a proposition are skipped. Choices are shuffled deterministically
    (same order on every run), since the source often lists the right answer first."""
    theme, items = parse_source(raw)
    if not items:
        raise ValueError(f"{source}: no question found")
    title = _clean(theme)
    if title.startswith("«") and title.endswith("»"):  # `« Harry Potter »` -> `Harry Potter`
        title = title[1:-1].strip()
    title = title or source
    questions = []
    for item in items:
        text = _clean(item.get("question"))
        choices = [_clean(c) for c in item.get("propositions") or []]
        answer = _clean(item.get("réponse"))
        if not text or len(choices) < 2 or answer not in choices or len(set(choices)) != len(choices):
            continue
        Random(zlib.crc32(text.encode())).shuffle(choices)
        q = {"question": text, "choices": choices, "answer": choices.index(answer)}
        anecdote = _clean(item.get("anecdote"))
        if anecdote:
            q["explanation"] = anecdote
        source = _clean(item.get("wikipédia"))
        # Many entries hold a bare placeholder (`https://fr.wikipedia.org/wiki/`) with no article.
        if re.match(r"^https?://\S+$", source) and not re.search(r"/wiki/?$", source):
            q["source"] = source
        questions.append(q)
    return title, questions


def normalize(text: str) -> str:
    return re.sub(r"[^\w]+", " ", text.lower()).strip()


def render_block(category: str, quizzes: list[tuple[ListedQuiz, str, list[dict]]]) -> str:
    """The generated block: attribution, then each source quiz's questions under a comment."""
    lines = [BEGIN.format(category=category), ATTRIBUTION.format(site=SITE, category=category)]
    for listed, title, questions in quizzes:
        lines.append(f"\n  # --- {title} ({DOWNLOAD_PAGE_URL.format(id=listed.id)}) ---")
        for q in questions:
            dumped = yaml.safe_dump([q], allow_unicode=True, sort_keys=False, width=1000, default_flow_style=None)
            lines.append("\n".join("  " + line for line in dumped.rstrip("\n").splitlines()))
    lines.append(END.format(category=category))
    return "\n".join(lines) + "\n"


def splice_block(content: str, category: str, block: str) -> str:
    """Replace the category's generated block in `content`, or append it at the end."""
    begin, end = BEGIN.format(category=category), END.format(category=category)
    if begin in content and end in content:
        start = content.index(begin)
        stop = content.index(end) + len(end)
        rest = content[stop:].lstrip("\n")
        return content[:start] + block + ("\n" + rest if rest else "")
    return content.rstrip("\n") + "\n\n" + block


def strip_block(content: str, category: str) -> str:
    begin, end = BEGIN.format(category=category), END.format(category=category)
    if begin in content and end in content:
        return content[: content.index(begin)] + content[content.index(end) + len(end) :]
    return content


# --- Network ------------------------------------------------------------------


class Fetcher:
    """HTTP GET with an on-disk cache and a polite delay between real requests."""

    def __init__(self, cache_dir: Path, delay: float = 0.5, refresh: bool = False):
        self.cache_dir = cache_dir
        self.delay = delay
        self.refresh = refresh

    def get(self, url: str, cache_name: str) -> str:
        path = self.cache_dir / cache_name
        if path.is_file() and not self.refresh:
            return path.read_text(encoding="utf-8")
        time.sleep(self.delay)
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as resp:
            text = resp.read().decode("utf-8", errors="replace")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return text


# --- Commands -------------------------------------------------------------------


def cmd_list(fetcher: Fetcher) -> None:
    listing = parse_listing(fetcher.get(LISTING_URL, "listing.html"))
    counts: dict[str, int] = {}
    for q in listing:
        counts[q.category] = counts.get(q.category, 0) + 1
    print(f"{len(listing)} quizzes (4 questions each):")
    for cat, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"  {cat:<14} {n:>3} quizzes  ~{4 * n} questions")


def _parse_mapping(arg: str) -> tuple[str, str, str | None]:
    """`CINEMA=movies` or `GEOGRAPHIE=geography:Géographie` -> (category, theme, title)."""
    if "=" not in arg:
        raise SystemExit(f"Expected CATEGORY=theme[:Title], got '{arg}'")
    cat, target = arg.split("=", 1)
    theme, _, title = target.partition(":")
    if not THEME_ID_RE.match(theme):
        raise SystemExit(f"Invalid theme id '{theme}' (lowercase letters, digits and dashes)")
    return cat.strip().upper(), theme, title.strip() or None


def cmd_import(fetcher: Fetcher, quiz_dir: Path, mappings: list[str], limit: int | None, dry_run: bool) -> None:
    listing = parse_listing(fetcher.get(LISTING_URL, "listing.html"))
    categories = {q.category for q in listing}
    catalog = scan(quiz_dir)
    for arg in mappings:
        category, theme_id, title = _parse_mapping(arg)
        if category not in categories:
            raise SystemExit(f"Unknown category '{category}'. Run `list` to see them.")

        theme = catalog.themes.get(theme_id)
        if theme and LANG in theme.sources:
            path = quiz_dir / theme.sources[LANG][0]
            content = path.read_text(encoding="utf-8")
        else:
            path = quiz_dir / LANG / f"{theme_id}.yaml"
            header = f"theme: {theme_id}\nlang: {LANG}\n"
            if title:
                header += f"title: {title}\n"
            content = header + "time_per_question: 20\nquestions:\n"

        # Questions already present outside this block are not imported twice.
        outside = strip_block(content, category)
        seen = {normalize(str(q.get("question", ""))) for q in (yaml.safe_load(outside) or {}).get("questions") or []}

        picked = [q for q in listing if q.category == category][:limit]
        converted = []
        skipped = 0
        for listed in picked:
            page = fetcher.get(DOWNLOAD_PAGE_URL.format(id=listed.id), f"pages/{listed.id}.html")
            url = find_yaml_url(page)
            if url is None:  # some quizzes are only playable in their web app
                skipped += 1
                continue
            try:
                qtitle, questions = convert(fetcher.get(url, f"yaml/{listed.id}.yaml"), url)
            except ValueError as e:
                print(f"  ! {listed.title}: {e}", file=sys.stderr)
                skipped += 1
                continue
            fresh = [q for q in questions if normalize(q["question"]) not in seen]
            seen |= {normalize(q["question"]) for q in fresh}
            if fresh:
                converted.append((listed, qtitle, fresh))

        n = sum(len(qs) for _, _, qs in converted)
        if n == 0 and not (theme and LANG in theme.sources):
            print(f"{category} -> {theme_id}: no new question, nothing written ({skipped} skipped)")
            continue
        new_content = splice_block(content, category, render_block(category, converted))
        try:
            parse_file(yaml.safe_load(new_content), str(path))
        except QuizError as e:
            raise SystemExit(f"Generated file would be invalid, nothing written: {e}") from e
        rel = path.relative_to(quiz_dir)
        print(f"{category} -> {theme_id} ({rel}): {n} questions from {len(converted)} quizzes, {skipped} skipped")
        if not dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(new_content, encoding="utf-8")
            catalog = scan(quiz_dir)


def main(argv: list[str] | None = None) -> None:
    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(prog="python -m quizbot.openquizzdb", description=__doc__.split("\n")[0])
    parser.add_argument("--quiz-dir", type=Path, default=root / "quizzes-openquizzdb", help="target quiz folder")
    parser.add_argument("--cache-dir", type=Path, default=root / ".cache" / "openquizzdb")
    parser.add_argument("--refresh", action="store_true", help="ignore the download cache")
    parser.add_argument("--delay", type=float, default=0.5, help="seconds between requests (default 0.5)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list OpenQuizzDB categories and their size")
    imp = sub.add_parser("import", help="import categories into themes")
    imp.add_argument("mappings", nargs="+", metavar="CATEGORY=theme[:Title]")
    imp.add_argument("--limit", type=int, help="max quizzes per category")
    imp.add_argument("--dry-run", action="store_true", help="show what would be imported, write nothing")
    args = parser.parse_args(argv)

    fetcher = Fetcher(args.cache_dir, args.delay, args.refresh)
    if args.cmd == "list":
        cmd_list(fetcher)
    else:
        cmd_import(fetcher, args.quiz_dir, args.mappings, args.limit, args.dry_run)


if __name__ == "__main__":
    main()

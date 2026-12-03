# QuizBot — notes for Claude

Live Slack quiz bot (Bolt for Python, async, Socket Mode). Questions are posted with A/B/C/D buttons,
votes stay secret until the timer ends, then answers, winners and a speed-based leaderboard are revealed.

## Language rule

- **Everything in the repo is written in English**: code, comments, docstrings, logs, error messages,
  tests, commit messages, `manifest.json`, docs, `.env.example`.
- The only exceptions:
  - the `fr` catalog in `quizbot/i18n.py` (user-facing bot strings are translated, `en` is the default);
  - quiz content (`*.yaml` in the quiz folders): each file holds questions in its own `lang`
    (`quizbot-database/quizzes/<lang>/…`, `quizzes/example/`). English and French question sets are written
    independently (different questions and counts are fine; don't just translate).
- The user talks to Claude in French; answer in French, but write files in English.
- Any new user-facing string goes through `i18n.t(lang, key, ...)` with a key in **both** `en` and `fr`.

## Layout

| Path | Role |
|---|---|
| `app.py` | Bolt handlers: `/quiz` subcommands (`list` with per-language totals, `start`, `schedule`, `unschedule`, `stop`, `lang`), button clicks, per-channel language |
| `quizbot/quizzes.py` | Recursive scan of one or more roots (`scan` → `Catalog` of `Theme`s; every file merged by its `theme`/`lang` content, path is irrelevant (any number of files per theme/lang); files in a well-formed but unsupported `lang` are skipped; `parse_dirs` splits `QUIZ_DIR` on `os.pathsep`), YAML validation (`parse_file`), `build_quiz` (5–25 random questions, default 10; `random` mixes all themes) |
| `quizbot/game.py` | Pure game logic: votes, scoring (500–1000 pts speed bonus × difficulty), streaks, leaderboard |
| `quizbot/render.py` | Block Kit message builders |
| `quizbot/runner.py` | Game flow: post question, timer updates, reveal; an image Slack rejects is dropped and the starter warned |
| `quizbot/openquizzdb.py` | CLI importer from openquizzdb.org (CC BY-SA 4.0, French only, 4 questions per quiz): `list`, `import CATEGORY=theme[:Title]`; writes a marker-delimited generated block in `quizzes-openquizzdb/fr/<theme>.yaml` (own gitignored root, never mixed with hand-written questions), cache in `.cache/openquizzdb/` |
| `quizbot/scheduler.py` | Scheduled games: `parse_when` (`18h30`, `25/12 18:30`, `2026-12-25 18:30` in `QUIZ_TZ`), `parse_days` (`lun,mer,ven`, `tous-les-jours`, `une-fois`…), `Scheduler` (JSON file `SCHEDULE_FILE`, one asyncio task per entry: `@here` reminders 10 min and 1 min before (`REMINDER_LEADS`; `reminded` = count already handled, persisted; passed ones skipped), then start; recurring entries re-armed for their next weekday, in their stored `tz`) |
| `quizbot/i18n.py` | `MESSAGES` catalog (`en`, `fr`), `t()`, `normalize_lang`, `resolve_lang` |
| `quizzes/` | Example + optional local quizzes: one YAML per (theme, lang), any folder layout (re-read on every command). **Only `quizzes/example/` is versioned** (theme `example`, en + fr, uses every field; a debug theme in `HIDDEN_THEMES`: not listed, not drawn by `random`, still startable by name); the rest is local, gitignored, bind-mounted in Docker |
| `quizbot-database/` | Clone of the separate repo `calumah/quizbot-database` (own git repo, gitignored here, CC BY 4.0): hand-written questions under its `quizzes/` (convention `quizzes/<lang>/<theme>/<random>.yaml`, layout not enforced), its own `scripts/validate.py` (standalone, stricter than the bot) + CI. Keep its rules in sync with `quizzes.py` |
| `quizzes-openquizzdb/` | Local OpenQuizzDB import (gitignored, CC BY-SA, never goes into `quizbot-database`). `QUIZ_DIR` defaults to `quizzes:quizbot-database/quizzes:quizzes-openquizzdb` |
| `LICENSE` | GNU GPL v3 (official text); project is `GPL-3.0-or-later` (`pyproject.toml`). Imported OpenQuizzDB content stays CC BY-SA 4.0 |
| `manifest.json` | Slack app manifest (scopes: `chat:write`, `commands`, `channels:join`) |
| `tests/` | pytest suite, one file per module + `test_app.py`; `tests/fixtures/quizzes/` = fixed quizzes for tests (never depend on local `quizzes/` content) |

## Key behaviors

- Game state is in memory only (running games, `channel_lang`): a restart drops it. Scheduled games are the
  exception: persisted in `SCHEDULE_FILE` (default `data/schedules.json`, gitignored), reloaded at startup
  (missed by more than 15 min → dropped, or moved to the next day if recurring). Theme/lang are validated when
  scheduling, questions drawn at each start. A bare time (`16h`) recurs Monday–Friday by default; a date or
  `une-fois`/`once` makes a one-off.
- One quiz per channel. Bot auto-joins public channels; private ones need `/invite @QuizBot`.
- `/quiz start <theme|random> [n] [lang]`: `n` clamped to 5–25 (10 by default), questions drawn at random.
  A theme is found by id or by the slug of any of its titles (`jeux-vidéo` → `video-games`).
- Game language = explicit arg > channel language (`/quiz lang` setting, else `fr` = `DEFAULT_CHANNEL_LANG`).
  It sets both the bot messages and which questions are drawn (error if the theme has none in that language).
  Command replies (list, help, errors) use the channel language. The Slack locale is not used (no `users:read` scope).
  `DEFAULT_LANG` (`en`) is only the i18n catalog fallback.
- Quiz YAML fields: `theme` (required id, `[a-z0-9-]`), `lang` (required, `en`/`fr`), `title` (optional, per lang),
  `time_per_question` (>= 5, default 20 s), `difficulty` (file default), `questions[]` with `question`, `choices` (2–10), `answer` (index, or list = multiple choice: a `multi_open` button opens a checkbox modal (`render.multi_modal`, submitted to the `multi_vote` view handler → `Game.set_selection`), only the exact set scores; `Question.multiple`),
  optional `time` (overrides `time_per_question`), `difficulty` (`easy`/`medium`/`hard` → speed points ×0.75/×1/×1.5,
  unset = scored as medium, badge always shown, ⚪ "undetermined" when unset; `DIFFICULTY_MULTIPLIERS` in `quizzes.py`), `explanation`, `source` (http(s) URL, rendered as a
  localized "Learn more" link at reveal), `image` (public http(s) URL only, no local files;
  extension, if any, must be png/jpg/gif; prefer Wikimedia Commons PNG thumbnails `upload.wikimedia.org/.../330px-X.svg.png`), `image_alt`. All files with the same (theme, lang) are merged, wherever they are: folders are only conventions.
- Quiz content outside `quizzes/example/` is local (not in the repo): don't assume which themes exist.
  Hand-written questions are in `quizbot-database/` (separate repo: commit there, not here); the bulk of the
  French set is imported from OpenQuizzDB (in `quizzes-openquizzdb/`).

- OpenQuizzDB files are not valid YAML (`mise à jour: -`, unquoted ` : `): the importer parses them line by line.
  Their download page is `download.php?id=N` and links a tokenized `download.openquizzdb.org/.../openquizzdb_N.yaml`.
  Never hand-edit inside `# >>> openquizzdb` blocks (overwritten on re-import); keep the attribution comments.

## Commands

```bash
uv sync               # install
uv run app.py         # run (needs SLACK_BOT_TOKEN, SLACK_APP_TOKEN in .env)
uv run pytest         # tests (asyncio_mode=auto)
uv run ruff check .   # lint
```

Docker: `docker build -t quizbot . && docker run -d --env-file .env -v ./quizzes:/app/quizzes -v ./quizbot-database/quizzes:/app/quizbot-database/quizzes -v ./quizzes-openquizzdb:/app/quizzes-openquizzdb -v ./data:/app/data quizbot`.

## When changing things

- Keep `README.md` and this file in sync with new commands/options.
- If a `/quiz` subcommand changes, update `usage_hint` in `manifest.json` (the Slack app must be updated manually).
- Run `uv run pytest` after changes.

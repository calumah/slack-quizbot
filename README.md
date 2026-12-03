# QuizBot

Live Slack quizzes. Each question is posted with A/B/C/D buttons, and the message updates live
(timer and number of voters). **Votes stay secret** until the timer ends: each player gets a confirmation
only they can see, and can change their mind. The vote breakdown, the right answer and the winners are then revealed.
A leaderboard closes the game, with a speed bonus: 500 to 1000 points per correct answer, scaled by the question's
difficulty (easy ×0.75, medium ×1, hard ×1.5), plus a streak bonus for consecutive correct answers.

## Installing the Slack app

1. Go to <https://api.slack.com/apps>, then **Create New App** › **From a manifest**. Pick the workspace and paste `manifest.json`.
2. In **Basic Information** › **App-Level Tokens**, generate a token with the `connections:write` scope (`xapp-…`).
3. In **Install App**, install the app in the workspace and copy the **Bot User OAuth Token** (`xoxb-…`).
4. Run `cp .env.example .env` and fill in both tokens.

## Running

```bash
uv sync
uv run app.py
```

Socket Mode: no public URL needed, the process just has to run during quizzes.

With Docker:
```bash
docker build -t quizbot .
docker run -d --env-file .env -v ./quizzes:/app/quizzes -v ./quizbot-database/quizzes:/app/quizbot-database/quizzes \
  -v ./quizzes-openquizzdb:/app/quizzes-openquizzdb -v ./data:/app/data --name quizbot quizbot
```

## Usage

| Command | Effect |
|---|---|
| `/quiz list` | Lists the themes, their number of questions per language and the totals per language |
| `/quiz start <theme> [n] [lang]` | Starts a game of `n` random questions from the theme (5 to 25, 10 by default), one game per channel |
| `/quiz start random [n] [lang]` | Same, drawing from **every** theme |
| `/quiz schedule <when> <theme> [n] [lang] [days]` | Schedules a game in the channel (Monday to Friday by default), with reminders 10 minutes and 1 minute before |
| `/quiz schedule` | Lists the games scheduled in the channel |
| `/quiz unschedule <id>` | Cancels a scheduled game (the whole series if recurring) |
| `/quiz stop` | Stops the game and shows the partial leaderboard |
| `/quiz lang [code]` | Shows or sets the bot language for the channel (`en`, `fr`) |

`n` and `lang` are optional and can come in any order: `/quiz start movies 15 fr`. Out-of-range counts are
clamped to 5–25; if the theme has fewer questions, all of them are used (shuffled).
A theme can be named by its id (`video-games`) or its title in any language (`jeux-vidéo`).

The game language decides both the bot messages and **which questions are drawn**: the explicit argument,
otherwise the channel language (`/quiz lang`), otherwise **French**. Command replies (`/quiz list`, help, errors)
follow the channel language too, French by default.
English and French questions are written independently: a theme doesn't need the same questions, or the same
number of questions, in each language.

Questions don't live in this repository (only the `example` theme in `quizzes/example/`, in English and French).
The `example` theme is a debug/demo theme: hidden from `/quiz list` and never drawn by `random`, but
`/quiz start example` still works (`HIDDEN_THEMES` in `quizbot/quizzes.py`).
The open question set is a separate repository, [quizbot-database](https://github.com/calumah/quizbot-database)
(CC BY 4.0, any language, with its own validation script). Clone it inside the bot folder:

```bash
git clone https://github.com/calumah/quizbot-database.git   # gitignored here, part of the default QUIZ_DIR
```

You can also add local files under `quizzes/` (gitignored, except `example/`), or import French questions from
OpenQuizzDB (see below). With Docker, the quiz folders are bind-mounted, so the content lives on the host and
a `git pull` in `quizbot-database/` is picked up without restarting (files are re-read on every command).

### Several quiz folders

`QUIZ_DIR` lists one or more folders separated by `:` (`;` on Windows). The default is
`quizzes:quizbot-database/quizzes:quizzes-openquizzdb`: the example and your local files, the open question
database, and the OpenQuizzDB import kept in its own folder. A clone elsewhere works too:
`QUIZ_DIR=quizzes:../quizbot-database/quizzes`.

- **Only the content of a file matters.** Every YAML file, in any folder, sub-folder or root, is merged by its
  `theme` and `lang` fields: `quizbot-database/quizzes/fr/history/a1.yaml`, `…/history/b2.yaml` and
  `quizzes-openquizzdb/fr/history.yaml` form one `history` theme. Folders and file names are just conventions.
- The first file giving a `title` (folders in `QUIZ_DIR` order, then path order) wins.
- Files in a language the bot can't play yet (e.g. `lang: es`) are skipped, not reported as errors.
- Missing folders are skipped. With several folders, errors in `/quiz list` show paths relative to their common parent.

### Scheduled games

`/quiz schedule 16h random` schedules a game with the same options as `/quiz start`, **every weekday at 16:00**.
Arguments can come in any order (`/quiz schedule random 16h` works too).

| Example | Runs |
|---|---|
| `/quiz schedule 16h random` | Monday to Friday at 16:00 (default for a bare time) |
| `/quiz schedule 9:15 movies 6 lun,ven` | Mondays and Fridays (`mon,fri`, ranges like `lun-jeu` / `mon-thu` work too) |
| `/quiz schedule 12h30 general tous-les-jours` | Every day (`daily`); `week-end` / `weekend` for Saturday and Sunday |
| `/quiz schedule 18h30 movies une-fois` | Once, today (or tomorrow if already past); `once` in English |
| `/quiz schedule 25/12 18:30 random` | Once on that date (`25/12/2026 18:30` and `2026-12-25 18:30` work too) |

Times can be written `18:30`, `18h30` or `18h`. They are read in the `QUIZ_TZ` time zone (`Europe/Paris` by default,
the local time is kept across DST changes) and shown to each user in their own time zone.

- The theme and language are checked right away; the questions are drawn anew at each start.
- A recurring game is re-armed for its next day right after each start; `/quiz unschedule <id>` cancels the series.
- The bot posts an `@here` reminder in the channel 10 minutes before, then another one 1 minute before. A reminder
  whose time has already passed is skipped (a game scheduled 5 minutes ahead only gets the 1-minute one), and a
  restart never sends the same reminder twice.
- If a game is already running at that time, the scheduled one is skipped and its author is told (ephemeral message).
- Scheduled games are saved to `SCHEDULE_FILE` (`data/schedules.json` by default) and survive a restart; a game missed
  while the bot was down still starts if it is at most 15 minutes late, otherwise it is dropped (a recurring one
  moves to its next day).
- At most 20 scheduled games per channel. Anyone in the channel can list or cancel them.

The bot joins public channels on its own. In a private channel, invite it first with `/invite @QuizBot`.

## Writing questions

To share questions, add them to [quizbot-database](https://github.com/calumah/quizbot-database): its README has
writing guidelines and `uv run scripts/validate.py` checks your files (stricter than the bot). The format:

YAML files **anywhere** under a quiz folder (any layout, any number of files per theme and language; hidden files
and folders are ignored), for example `quizzes/fr/<theme>/<name>.yaml`. Start from
`quizzes/example/en.yaml`, which uses every field (multiple answers, image, difficulty, source…).

```yaml
theme: general               # theme id (lowercase, dashes): links the languages together
lang: en                     # language of the questions in this file
title: General knowledge     # optional: theme name shown in this language
time_per_question: 20        # optional, seconds (>= 5), 20 by default
difficulty: medium           # optional default for the file: easy, medium or hard
questions:
  - question: What is the capital of Australia?
    choices: [Sydney, Canberra, Melbourne, Perth]   # 2 to 10 choices
    answer: 1                # index (from 0), or a list: [0, 2]
    time: 15                 # optional, overrides time_per_question
    difficulty: hard         # optional, overrides the file's difficulty
    explanation: Canberra was built to settle the rivalry between Sydney and Melbourne.  # optional
    source: https://en.wikipedia.org/wiki/Canberra   # optional, shown as a "Learn more" link with the answer
```

`choices` can hold up to 10 answers (buttons A to J): 6 choices make a hard question harder to guess.
With a list in `answer` ("Which of these numbers are even?"), the question becomes **multiple choice**: instead of
letter buttons it shows a "Pick my answers" button that opens a modal with one checkbox per choice (pre-ticked with the
player's current selection, so they can reopen it to change their mind until the timer ends). Nothing is posted in
the channel. Only the exact set of right answers scores; speed points use the time of the last submission.
`difficulty` multiplies the speed points (easy ×0.75, medium ×1, hard ×1.5; unset counts as medium, the streak
bonus is not multiplied) and shows a badge under the question: 🟢 / 🟡 / 🔴, or ⚪ "Undetermined difficulty" when it is not set. Set it on
every question (or as the file default).

Files with the same `theme` and `lang` are merged. Files are re-read on every command, so no restart is
needed. `/quiz list` reports invalid files.

### Images

Add `image` (a public http(s) URL) and optionally `image_alt` (the alt text) to a question:

```yaml
  - question: Which country does this flag belong to?
    image: https://upload.wikimedia.org/wikipedia/commons/thumb/4/4b/Flag_of_Chad.svg/330px-Flag_of_Chad.svg.png
    image_alt: A vertical tricolour flag
    choices: [Romania, Andorra, Chad, Moldova]
    answer: 2
```

- Only URLs are supported (no local files): Slack downloads the image itself, so it must be public, and in a format
  Slack's image block supports (png, jpg or gif; URLs ending in another extension are rejected).
- **Wikimedia Commons** is the recommended source: free licenses, stable URLs, and hotlinking is allowed. Use the
  direct file URL on `upload.wikimedia.org`, not the `commons.wikimedia.org/wiki/File:…` page. SVG files (most flags,
  logos, maps) must go through their PNG thumbnail: `…/thumb/<a>/<ab>/<File>.svg/330px-<File>.svg.png`
  (pick a common width such as 330, 500 or 960 px).
- Check the image's license on its Commons page: public domain needs nothing, CC BY / CC BY-SA images need a credit
  (put it in the `explanation` or `source`).
- Beware: the URL can give the answer away (`Flag_of_Chad`) to players who open the image in their browser.

If Slack can't load the image (broken URL, unsupported format, host rate-limiting), the question is posted without it
and the starter gets a private warning with the URL.

## Importing questions from OpenQuizzDB

[OpenQuizzDB](https://www.openquizzdb.org) publishes ~650 French quizzes (4 questions each), grouped in categories,
under the **CC BY-SA 4.0** license. An importer converts them into our format:

```bash
uv run python -m quizbot.openquizzdb list                       # categories and their size
uv run python -m quizbot.openquizzdb import CINEMA=movies --dry-run
uv run python -m quizbot.openquizzdb import CINEMA=movies TELEVISION=pop-culture GEOGRAPHIE=geography:Géographie
```

- Imports go to their own folder, `quizzes-openquizzdb/` (gitignored, `--quiz-dir` to change it), so the
  CC BY-SA content never mixes with your own questions. The bot merges both into the same themes (see
  [Several quiz folders](#several-quiz-folders)).
- `CATEGORY=theme` writes into the theme's `fr` file there (created as `quizzes-openquizzdb/fr/<theme>.yaml` if
  missing, with the optional `:Title`). Options: `--limit N` (quizzes per category), `--refresh` (ignore the cache), `--delay`.
- Questions go into a generated block between `# >>> openquizzdb CATEGORY` markers, with the source and license.
  Re-running an import replaces that block; a question already in the file is never imported twice.
- Choices are shuffled (deterministically), the source anecdote becomes the `explanation` and its Wikipedia link
  the `source` (placeholder links with no article are dropped).
- Downloads are cached in `.cache/openquizzdb/`.

**License:** imported questions remain CC BY-SA 4.0: keep the attribution comments, and share any redistributed
quiz file containing them under the same license.

## Development

```bash
uv run pytest
uv run ruff check .
```

- `quizbot/quizzes.py`: recursive scan of the YAML files, validation, themes, building a game
- `quizbot/game.py`: pure game logic (votes, scores, leaderboard)
- `quizbot/render.py`: Block Kit messages
- `quizbot/runner.py`: game flow (post, timer, reveal)
- `quizbot/scheduler.py`: scheduled games (time parsing, JSON persistence, reminder and start)
- `quizbot/i18n.py`: bot messages in English and French
- `quizbot/openquizzdb.py`: OpenQuizzDB importer (CLI)
- `app.py`: Bolt handlers (`/quiz`, button clicks)

Game state is kept in memory: restarting the process interrupts running games.

## License

QuizBot is free software: you can redistribute it and/or modify it under the terms of the
[GNU General Public License](LICENSE) as published by the Free Software Foundation, either version 3
of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY; see the
[LICENSE](LICENSE) file for details.

Questions imported from OpenQuizzDB are not part of the repository and remain under their own license,
CC BY-SA 4.0 (see [Importing questions from OpenQuizzDB](#importing-questions-from-openquizzdb)).

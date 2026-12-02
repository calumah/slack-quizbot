"""Translation of the bot's interface (not the quiz content).

Simple per-language catalog. `t(lang, key, **params)` renders with a fallback to
the default language and then to the key itself. Plural forms are written in an
invariant "(s)" style to avoid any runtime pluralization logic.
"""

from __future__ import annotations

DEFAULT_LANG = "en"  # catalog fallback for missing keys and unknown languages
DEFAULT_CHANNEL_LANG = "fr"  # language of a channel without `/quiz lang`: command replies and games
SUPPORTED: tuple[str, ...] = ("en", "fr")
LANG_NAMES = {"en": "English", "fr": "Français"}


MESSAGES: dict[str, dict[str, str]] = {
    "fr": {
        # intro
        "intro.fallback": "🎲 Quiz : {title}",
        "intro.body": (
            "<@{starter}> lance un quiz de *{n} questions* !\n"
            "Cliquez sur un bouton pour voter. Votre vote reste *secret* jusqu'à la fin du chrono, "
            "et vous pouvez changer d'avis tant que le temps n'est pas écoulé.\n"
            "Plus vous répondez vite, plus vous gagnez de points — et les bonnes réponses "
            "d'affilée font grimper votre série 🔥."
        ),
        "intro.starting": "Première question dans {delay} secondes…",
        # question
        "question.title": "Question {n}/{total}",
        "question.votes": "🗳️ {n} vote(s)",
        "question.multiple": "☑️ Plusieurs bonnes réponses : sélectionne-les toutes (clique à nouveau pour retirer un choix).",
        # reveal
        "reveal.fallback": "Question {n}/{total} : réponse {good}",
        "reveal.header_done": "Question {n}/{total} — terminé",
        "reveal.nobody_voted": "Personne n'a voté 🦗",
        "reveal.nobody_found": "Personne n'a trouvé sur {n} votant(s) 😬",
        "reveal.winners": "🎯 {k}/{n} bonne(s) réponse(s) : {names}{more}",
        "reveal.more": " et {x} autres",
        "reveal.source": "En savoir plus",
        "difficulty.easy": "Facile",
        "difficulty.medium": "Moyen",
        "difficulty.hard": "Difficile",
        "difficulty.unset": "Difficulté indéterminée",
        # leaderboard
        "leaderboard.fallback": "🏆 Classement : {title}",
        "leaderboard.title_final": "🏆 Classement final",
        "leaderboard.title_stopped": "🏁 Quiz interrompu, classement partiel",
        "leaderboard.subtitle": "{title} · {n} question(s) jouée(s)",
        "leaderboard.empty": "Aucun participant… la prochaine fois peut-être ! 🦗",
        # votes (ephemeral)
        "vote.ack": (
            "✅ Ton vote : *{letter} — {choice}*\n"
            "_Tu peux changer d'avis jusqu'à la fin du chrono._"
        ),
        "vote.ack_multiple": (
            "✅ Ta sélection :\n{picked}\n"
            "_Plusieurs bonnes réponses : clique sur un bouton pour l'ajouter ou le retirer. "
            "Seule la combinaison exacte rapporte des points._"
        ),
        "vote.cleared": "↩️ Ta sélection est vide : tu ne votes plus pour cette question.",
        "vote.too_late": "⏱️ Trop tard, le vote est clos pour cette question !",
        "vote.no_game": "Ce quiz est terminé.",
        # runner (errors)
        "runner.image_failed": (
            "⚠️ Slack n'a pas pu charger l'image de la question {n} (<{url}>) : "
            "elle est posée sans image. Vérifie que l'URL est publique et pointe vers un png, jpg ou gif."
        ),
        "runner.cannot_post": "Je ne peux pas poster dans ce channel. Invite-moi d'abord avec `/invite @QuizBot`.",
        "runner.error_slack": "Le quiz s'est arrêté sur une erreur Slack : `{err}`",
        "runner.error_unexpected": "Le quiz s'est arrêté sur une erreur inattendue 😵 (voir les logs).",
        # commands
        "cmd.no_quiz_found": "Aucun quiz trouvé dans `{dir}`.",
        "cmd.list_header": "*Thèmes disponibles* (nombre de questions par langue)",
        "cmd.list_item": "• `{name}` : {title} — {counts}",
        "cmd.list_count": "`{code}` {n}",
        "cmd.list_item_invalid": "• `{name}` ⚠️ _invalide : {err}_",
        "cmd.list_total": "*Total* : {themes} thème(s) — {counts}",
        "cmd.list_footer": (
            "\n\nLance un thème avec `/quiz start <thème> [n] [langue]` : n questions tirées au hasard "
            "({min} à {max}, 10 par défaut ; en français sans langue ni `/quiz lang`). `random` mélange tous les thèmes."
        ),
        "cmd.start_usage": (
            "Usage : `/quiz start <thème> [n] [langue]` (n questions au hasard, 5 à 25, 10 par défaut ; "
            "`random` pour mélanger tous les thèmes). Tape `/quiz list` pour voir les thèmes."
        ),
        "cmd.random_title": "Quiz aléatoire",
        "cmd.already_running": "Un quiz est déjà en cours dans ce channel. Arrête-le d'abord avec `/quiz stop`.",
        "cmd.quiz_error": "⚠️ {err}",
        "cmd.no_running": "Aucun quiz en cours dans ce channel.",
        "cmd.stopped": "🛑 Quiz arrêté.",
        "cmd.schedule_usage": (
            "Usage : `/quiz schedule <quand> <thème> [n] [langue] [jours]` (dans n'importe quel ordre), ex. `/quiz schedule 16h random`.\n"
            "• Une heure seule (`16:00`, `16h`) : tous les jours de semaine, du lundi au vendredi.\n"
            "• Jours : `tous-les-jours`, `week-end`, `lun,mer,ven`, `lun-jeu`… ou `une-fois`.\n"
            "• Une date (`25/12 18:30`, `2026-12-25 18:30`) : une seule fois.\n"
            "Heure de {tz}. `/quiz schedule` seul liste les quiz programmés."
        ),
        "cmd.schedule_bad_time": (
            "Aucune heure valide dans `{when}`. Formats acceptés : `18:30`, `18h30`, `18h`, `25/12 18:30`, `2026-12-25 18:30`."
        ),
        "cmd.schedule_past": "Cette date est déjà passée ({when}).",
        "cmd.schedule_too_many": "Trop de quiz programmés dans ce channel (max {max}). Annule-en un avec `/quiz unschedule <id>`.",
        "cmd.schedule_done": (
            "📅 Quiz *{title}* ({n} questions, `{code}`) programmé pour le {when}{recurrence} (id `{id}`).\n"
            "Le channel sera prévenu 10 minutes puis 1 minute avant. Annule avec `/quiz unschedule {id}`."
        ),
        "cmd.schedule_list_header": "*Quiz programmés dans ce channel*",
        "cmd.schedule_list_item": "• `{id}` : {when}{recurrence} — `{theme}`, {n} questions, `{code}` (par <@{user}>)",
        "cmd.schedule_list_empty": "Aucun quiz programmé dans ce channel. Programmes-en un avec `/quiz schedule <quand> <thème>`.",
        "cmd.unschedule_usage": "Usage : `/quiz unschedule <id>` (les ids sont listés par `/quiz schedule`).",
        "cmd.unschedule_unknown": "Aucun quiz programmé avec l'id `{id}` dans ce channel.",
        "cmd.unschedule_done": "🗑️ Quiz programmé `{id}` ({when}{recurrence}) annulé.",
        "recur.suffix": " · 🔁 {days}",
        "recur.weekdays": "du lundi au vendredi",
        "recur.daily": "tous les jours",
        "recur.weekend": "le week-end",
        "day.0": "lun", "day.1": "mar", "day.2": "mer", "day.3": "jeu", "day.4": "ven", "day.5": "sam", "day.6": "dim",
        # scheduled games
        "schedule.reminder": "<!here> ⏰ Le quiz *{title}* commence dans {minutes} minutes ! (programmé par <@{user}>)",
        "schedule.reminder_one": "<!here> ⏰ Le quiz *{title}* commence dans 1 minute, à vos marques ! (programmé par <@{user}>)",
        "schedule.skipped_busy": "Le quiz programmé `{id}` n'a pas été lancé : un quiz était déjà en cours dans ce channel.",
        "schedule.failed": "Le quiz programmé `{id}` n'a pas pu être lancé : {err}",
        "cmd.lang_current": "Langue du bot dans ce channel : *{name}* (`{code}`). Change-la avec `/quiz lang <code>` ({codes}).",
        "cmd.lang_set": "✅ Langue du bot réglée sur *{name}* (`{code}`) pour ce channel.",
        "cmd.lang_unknown": "Langue inconnue : `{code}`. Langues disponibles : {codes}.",
        "cmd.help": (
            "*QuizBot*, des quiz en direct avec vote secret\n"
            "• `/quiz list` : liste les thèmes et leur nombre de questions par langue\n"
            "• `/quiz start <thème> [n] [langue]` : n questions du thème tirées au hasard (5 à 25, 10 par défaut)\n"
            "• `/quiz start random [n] [langue]` : pareil, en mélangeant tous les thèmes\n"
            "• `/quiz schedule <quand> <thème> [n] [langue] [jours]` : programme un quiz, avec un rappel 10 minutes "
            "puis 1 minute avant. `16h` seul = du lundi au vendredi ; `lun,mer,ven`, `tous-les-jours`, `une-fois` ou une date "
            "(`25/12 18:30`) pour changer. `/quiz schedule` seul liste les quiz programmés\n"
            "• `/quiz unschedule <id>` : annule un quiz programmé\n"
            "• `/quiz stop` : arrête le quiz en cours\n"
            "• `/quiz lang <code>` : choisit la langue du bot dans ce channel ({codes})\n"
            "Les questions sont des fichiers YAML (un par thème et par langue) dans le dossier `quizzes/`."
        ),
    },
    "en": {
        # intro
        "intro.fallback": "🎲 Quiz: {title}",
        "intro.body": (
            "<@{starter}> is starting a *{n}-question* quiz!\n"
            "Click a button to vote. Your vote stays *secret* until the timer ends, "
            "and you can change your mind until time runs out.\n"
            "The faster you answer, the more points you earn — and correct answers "
            "in a row build up your streak 🔥."
        ),
        "intro.starting": "First question in {delay} seconds…",
        # question
        "question.title": "Question {n}/{total}",
        "question.votes": "🗳️ {n} vote(s)",
        "question.multiple": "☑️ Several right answers: select all of them (click again to remove a choice).",
        # reveal
        "reveal.fallback": "Question {n}/{total}: answer {good}",
        "reveal.header_done": "Question {n}/{total} — done",
        "reveal.nobody_voted": "Nobody voted 🦗",
        "reveal.nobody_found": "Nobody got it among {n} voter(s) 😬",
        "reveal.winners": "🎯 {k}/{n} correct answer(s): {names}{more}",
        "reveal.more": " and {x} more",
        "reveal.source": "Learn more",
        "difficulty.easy": "Easy",
        "difficulty.medium": "Medium",
        "difficulty.hard": "Hard",
        "difficulty.unset": "Undetermined difficulty",
        # leaderboard
        "leaderboard.fallback": "🏆 Leaderboard: {title}",
        "leaderboard.title_final": "🏆 Final leaderboard",
        "leaderboard.title_stopped": "🏁 Quiz stopped, partial leaderboard",
        "leaderboard.subtitle": "{title} · {n} question(s) played",
        "leaderboard.empty": "No participants… maybe next time! 🦗",
        # votes (ephemeral)
        "vote.ack": (
            "✅ Your vote: *{letter} — {choice}*\n"
            "_You can change your mind until the timer ends._"
        ),
        "vote.ack_multiple": (
            "✅ Your selection:\n{picked}\n"
            "_Several right answers: click a button to add or remove it. "
            "Only the exact combination scores._"
        ),
        "vote.cleared": "↩️ Your selection is empty: you no longer vote on this question.",
        "vote.too_late": "⏱️ Too late, voting is closed for this question!",
        "vote.no_game": "This quiz is over.",
        # runner (errors)
        "runner.image_failed": (
            "⚠️ Slack couldn't load the image of question {n} (<{url}>): "
            "it is asked without it. Check that the URL is public and points to a png, jpg or gif."
        ),
        "runner.cannot_post": "I can't post in this channel. Invite me first with `/invite @QuizBot`.",
        "runner.error_slack": "The quiz stopped on a Slack error: `{err}`",
        "runner.error_unexpected": "The quiz stopped on an unexpected error 😵 (check the logs).",
        # commands
        "cmd.no_quiz_found": "No quiz found in `{dir}`.",
        "cmd.list_header": "*Available themes* (questions per language)",
        "cmd.list_item": "• `{name}`: {title} — {counts}",
        "cmd.list_count": "`{code}` {n}",
        "cmd.list_item_invalid": "• `{name}` ⚠️ _invalid: {err}_",
        "cmd.list_total": "*Total*: {themes} theme(s) — {counts}",
        "cmd.list_footer": (
            "\n\nStart a theme with `/quiz start <theme> [n] [language]`: n random questions "
            "({min} to {max}, 10 by default; in French unless a language or `/quiz lang` is set). `random` mixes every theme."
        ),
        "cmd.start_usage": (
            "Usage: `/quiz start <theme> [n] [language]` (n random questions, 5 to 25, 10 by default; "
            "`random` to mix every theme). Type `/quiz list` to see the themes."
        ),
        "cmd.random_title": "Random quiz",
        "cmd.already_running": "A quiz is already running in this channel. Stop it first with `/quiz stop`.",
        "cmd.quiz_error": "⚠️ {err}",
        "cmd.no_running": "No quiz running in this channel.",
        "cmd.stopped": "🛑 Quiz stopped.",
        "cmd.schedule_usage": (
            "Usage: `/quiz schedule <when> <theme> [n] [language] [days]` (in any order), e.g. `/quiz schedule 16:00 random`.\n"
            "• A bare time (`16:00`, `16h`): every weekday, Monday to Friday.\n"
            "• Days: `daily`, `weekend`, `mon,wed,fri`, `mon-thu`… or `once`.\n"
            "• A date (`25/12 18:30`, `2026-12-25 18:30`): one time only.\n"
            "{tz} time. `/quiz schedule` alone lists the scheduled quizzes."
        ),
        "cmd.schedule_bad_time": (
            "No valid time in `{when}`. Accepted formats: `18:30`, `18h30`, `18h`, `25/12 18:30`, `2026-12-25 18:30`."
        ),
        "cmd.schedule_past": "That date is already past ({when}).",
        "cmd.schedule_too_many": "Too many quizzes scheduled in this channel (max {max}). Cancel one with `/quiz unschedule <id>`.",
        "cmd.schedule_done": (
            "📅 Quiz *{title}* ({n} questions, `{code}`) scheduled for {when}{recurrence} (id `{id}`).\n"
            "The channel will be pinged 10 minutes and 1 minute before. Cancel with `/quiz unschedule {id}`."
        ),
        "cmd.schedule_list_header": "*Quizzes scheduled in this channel*",
        "cmd.schedule_list_item": "• `{id}`: {when}{recurrence} — `{theme}`, {n} questions, `{code}` (by <@{user}>)",
        "cmd.schedule_list_empty": "No quiz scheduled in this channel. Schedule one with `/quiz schedule <when> <theme>`.",
        "cmd.unschedule_usage": "Usage: `/quiz unschedule <id>` (ids are listed by `/quiz schedule`).",
        "cmd.unschedule_unknown": "No scheduled quiz with id `{id}` in this channel.",
        "cmd.unschedule_done": "🗑️ Scheduled quiz `{id}` ({when}{recurrence}) cancelled.",
        "recur.suffix": " · 🔁 {days}",
        "recur.weekdays": "Monday to Friday",
        "recur.daily": "every day",
        "recur.weekend": "weekends",
        "day.0": "Mon", "day.1": "Tue", "day.2": "Wed", "day.3": "Thu", "day.4": "Fri", "day.5": "Sat", "day.6": "Sun",
        # scheduled games
        "schedule.reminder": "<!here> ⏰ The *{title}* quiz starts in {minutes} minutes! (scheduled by <@{user}>)",
        "schedule.reminder_one": "<!here> ⏰ The *{title}* quiz starts in 1 minute, get ready! (scheduled by <@{user}>)",
        "schedule.skipped_busy": "Scheduled quiz `{id}` was not started: a quiz was already running in this channel.",
        "schedule.failed": "Scheduled quiz `{id}` could not be started: {err}",
        "cmd.lang_current": "Bot language in this channel: *{name}* (`{code}`). Change it with `/quiz lang <code>` ({codes}).",
        "cmd.lang_set": "✅ Bot language set to *{name}* (`{code}`) for this channel.",
        "cmd.lang_unknown": "Unknown language: `{code}`. Available languages: {codes}.",
        "cmd.help": (
            "*QuizBot*, live quizzes with secret voting\n"
            "• `/quiz list`: list the themes and their number of questions per language\n"
            "• `/quiz start <theme> [n] [language]`: n random questions from the theme (5 to 25, 10 by default)\n"
            "• `/quiz start random [n] [language]`: same, mixing every theme\n"
            "• `/quiz schedule <when> <theme> [n] [language] [days]`: schedule a quiz, with reminders 10 minutes "
            "and 1 minute before. `16:00` alone = Monday to Friday; `mon,wed,fri`, `daily`, `once` or a date "
            "(`25/12 18:30`) to change it. `/quiz schedule` alone lists the scheduled quizzes\n"
            "• `/quiz unschedule <id>`: cancel a scheduled quiz\n"
            "• `/quiz stop`: stop the running quiz\n"
            "• `/quiz lang <code>`: set the bot language in this channel ({codes})\n"
            "Questions are YAML files (one per theme and language) in the `quizzes/` folder."
        ),
    },
}


def t(lang: str, key: str, **params: object) -> str:
    """Render string `key` in `lang`, falling back to the default language then the key."""
    table = MESSAGES.get(lang) or MESSAGES[DEFAULT_LANG]
    s = table.get(key)
    if s is None:
        s = MESSAGES[DEFAULT_LANG].get(key, key)
    if not params:
        return s
    try:
        return s.format(**params)
    except (KeyError, IndexError):
        return s


def normalize_lang(code: str | None) -> str | None:
    """`en-US`, `fr_FR`, `EN` -> `en`/`fr`; returns None if the language is not supported."""
    if not code:
        return None
    base = code.replace("_", "-").split("-", 1)[0].lower()
    return base if base in SUPPORTED else None


def resolve_lang(code: str | None) -> str:
    """Like normalize_lang but always returns a valid language (default if unknown)."""
    return normalize_lang(code) or DEFAULT_LANG


def codes_hint() -> str:
    """E.g. `en`, `fr` — for help messages."""
    return ", ".join(f"`{c}`" for c in SUPPORTED)

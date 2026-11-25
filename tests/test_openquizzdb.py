"""OpenQuizzDB import: parsing and file splicing, without any network."""

import yaml

from quizbot.openquizzdb import (
    ListedQuiz,
    convert,
    find_yaml_url,
    parse_listing,
    render_block,
    splice_block,
)
from quizbot.quizzes import parse_file

# Shaped like their real files: BOM, `mise à jour: -` and an unquoted ` : ` (both invalid YAML).
SOURCE = """﻿---
fournisseur: OpenQuizzDB - Fournisseur de contenu libre (https://www.openquizzdb.org)
licence: CC BY-SA
rédacteur: Philippe Bresoux
thème: « Harry Potter »
mise à jour: -
quizz:
    - id: 1
      question: Quel poste tient Harry : attrapeur ou autre ?
      propositions:
      - Attrapeur
      - Lanceur
      - Gardien
      - Poursuiveur
      réponse: Attrapeur
      wikipédia: https://fr.wikipedia.org/wiki/Quidditch
      anecdote: Le Vif d'Or est inspiré d'un jeu médiéval.
    - id: 2
      question: Réponse absente des propositions ?
      propositions:
      - A
      - B
      réponse: C
      wikipédia: https://fr.wikipedia.org/wiki/
      anecdote:
    - id: 3
      question: 'Le nom de famille d''Hermione ?'
      propositions:
      - Gaunt
      - Granger
      réponse: Granger
      wikipédia: https://fr.wikipedia.org/wiki/
      anecdote:
"""

LISTING = """
<tr><td colspan="2"><div id="CINEMA"></div></td></tr>
<td class="mytt_theme" title="x" onclick="goq(215)"> Johnny Depp au cinéma</td>
<td class="mytt_theme" title="x" onclick="goq(324)"> Belles du cin&eacute;ma</td>
<tr><td colspan="2"><div id="MUSIQUE"></div></td></tr>
<td class="mytt_theme" title="x" onclick="goq(7)"> Rock</td>
"""


def test_parse_listing_assigns_categories():
    assert parse_listing(LISTING) == [
        ListedQuiz(215, "Johnny Depp au cinéma", "CINEMA"),
        ListedQuiz(324, "Belles du cinéma", "CINEMA"),
        ListedQuiz(7, "Rock", "MUSIQUE"),
    ]


def test_find_yaml_url():
    page = '<a href="https://download.openquizzdb.org/4/OpenQuizzDB_0215/openquizzdb_215.yaml">YAML</a>'
    assert find_yaml_url(page).endswith("openquizzdb_215.yaml")
    assert find_yaml_url("<html>web app only</html>") is None


def test_convert_tolerates_invalid_yaml_and_skips_bad_questions():
    title, questions = convert(SOURCE, "src")
    assert title == "Harry Potter"
    assert [q["question"] for q in questions] == [
        "Quel poste tient Harry : attrapeur ou autre ?",
        "Le nom de famille d'Hermione ?",
    ]
    q = questions[0]
    assert sorted(q["choices"]) == sorted(["Attrapeur", "Lanceur", "Gardien", "Poursuiveur"])
    assert q["choices"][q["answer"]] == "Attrapeur"
    assert q["explanation"] == "Le Vif d'Or est inspiré d'un jeu médiéval."
    assert "explanation" not in questions[1]
    assert q["source"] == "https://fr.wikipedia.org/wiki/Quidditch"
    assert "source" not in questions[1]  # bare `/wiki/` placeholder is dropped
    assert convert(SOURCE, "src") == (title, questions)  # shuffle is deterministic


HAND_WRITTEN = """theme: movies
lang: fr
title: Cinéma
questions:
  - question: Question écrite à la main ?
    choices: [a, b]
    answer: 0
"""


def test_splice_block_appends_then_replaces_and_stays_valid():
    _, questions = convert(SOURCE, "src")
    listed = ListedQuiz(181, "Harry Potter", "LITTERATURE")
    first = splice_block(HAND_WRITTEN, "LITTERATURE", render_block("LITTERATURE", [(listed, "Harry Potter", questions)]))
    second = splice_block(first, "LITTERATURE", render_block("LITTERATURE", [(listed, "Harry Potter", questions[:1])]))
    assert first.startswith(HAND_WRITTEN)
    assert "CC BY-SA 4.0" in first
    assert second.count(">>> openquizzdb LITTERATURE") == 1
    assert len(parse_file(yaml.safe_load(first), "f").questions) == 3
    qf = parse_file(yaml.safe_load(second), "f")
    assert [q.text for q in qf.questions] == ["Question écrite à la main ?", "Quel poste tient Harry : attrapeur ou autre ?"]

"""Interface translation helpers."""

from quizbot.i18n import DEFAULT_LANG, normalize_lang, resolve_lang, t


def test_default_language_is_english():
    assert DEFAULT_LANG == "en"


def test_normalize_lang():
    assert normalize_lang("en-US") == "en"
    assert normalize_lang("fr_FR") == "fr"
    assert normalize_lang("EN") == "en"
    assert normalize_lang("de") is None  # unsupported
    assert normalize_lang(None) is None
    assert normalize_lang("") is None


def test_resolve_lang_always_valid():
    assert resolve_lang("fr-CA") == "fr"
    assert resolve_lang("de") == DEFAULT_LANG
    assert resolve_lang(None) == DEFAULT_LANG


def test_translation_and_formatting():
    assert t("fr", "vote.too_late").startswith("⏱️ Trop tard")
    assert t("en", "vote.too_late").startswith("⏱️ Too late")
    assert t("en", "question.title", n=2, total=5) == "Question 2/5"
    assert t("fr", "question.title", n=2, total=5) == "Question 2/5"


def test_unknown_language_falls_back_to_default():
    # An unsupported language falls back to the default-language string, not the raw key.
    assert t("de", "vote.no_game") == t(DEFAULT_LANG, "vote.no_game")


def test_unknown_key_returns_key():
    assert t("en", "does.not.exist") == "does.not.exist"

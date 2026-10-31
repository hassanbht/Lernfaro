"""The synthetic Persian evaluation corpus.

The corpus is product data: it decides what the owner listens to, and it must
stay free of anything private. These tests guard both properties.
"""

from __future__ import annotations

from deeptutor.services.narration import corpus


def test_the_corpus_has_exactly_twenty_sentences():
    assert len(corpus.SENTENCES) == 20
    assert len({sentence.sentence_id for sentence in corpus.SENTENCES}) == 20


def test_every_category_is_represented():
    present = {sentence.category for sentence in corpus.SENTENCES}

    assert present == set(corpus.CATEGORIES)


def test_the_integrity_check_passes_and_reports_its_shape():
    report = corpus.check_integrity()

    assert report["sentences"] == 20
    assert report["has_latin_terms"] is True
    assert report["has_decimals"] is True
    assert report["has_dates"] is True
    assert report["characters"] == corpus.total_characters()


def test_decimals_dates_and_times_are_present_in_the_text():
    text = " ".join(sentence.text for sentence in corpus.SENTENCES)

    assert "۰٫۲۵" in text, "a Persian decimal must be tested"
    assert "۱۴۰۵/۰۳/۱۲" in text, "a Solar Hijri date must be tested"
    assert "۸:۳۰" in text, "a clock time must be tested"


def test_latin_technical_terms_appear_inside_persian_sentences():
    latin = [s for s in corpus.SENTENCES if s.category == "latin"]

    assert latin
    assert any("VP9" in sentence.text for sentence in latin)


def test_at_least_one_long_explanation_exists():
    explanations = [s for s in corpus.SENTENCES if s.category == "explanation"]

    assert explanations
    assert max(sentence.characters for sentence in explanations) > 120


def test_no_sentence_carries_personal_data_markers():
    for sentence in corpus.SENTENCES:
        assert "@" not in sentence.text
        assert "http" not in sentence.text.lower()


def test_every_sentence_is_short_enough_to_review():
    for sentence in corpus.SENTENCES:
        assert sentence.characters <= corpus.MAX_SENTENCE_CHARS


def test_sentence_text_is_not_blank():
    for sentence in corpus.SENTENCES:
        assert sentence.text.strip()
        assert sentence.probes.strip()

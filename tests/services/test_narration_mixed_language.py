"""The Phase 4.12.12 corpus and the rule that splits it.

Two things are being pinned here. The corpus text is copied verbatim from the
owner's request and must stay byte-identical, because every variant of the
comparison is judged against it. And the split must be exactly reversible: the
spans must reconstruct the sentence character-for-character, because a split that
loses or reorders text would change what the owner listens to while looking like a
voice comparison.

These tests use no provider and no network. They are about text only.
"""

from __future__ import annotations

from deeptutor.services.narration import codemix

#: The canonical corpus, written out again independently of the module that ships
#: it. This duplication is the point: it is the only thing that fails if the shipped
#: text is edited by accident.
CANONICAL: dict[str, str] = {
    "A": "الگوریتم جستجوی دودویی یا Binary Search، هر بار فضای جستجو را نصف می‌کند.",
    "B": "اگر ۱۲۵ گرم شکر را بین ۵ نفر تقسیم کنیم، به هر نفر ۲۵ گرم می‌رسد.",
    "C": "در Flutter، مقدار را از API دریافت می‌کنیم و نتیجه را در قالب JSON نمایش می‌دهیم.",
    "D": "برای پیدا کردن مقدار، ابتدا Binary Search را اجرا کن؛ سپس نتیجه را از API دریافت کن.",
    "E": "در این مثال، Big O یا O of n، پیچیدگی زمانی الگوریتم را توصیف می‌کند.",
}


def _corpus():
    from deeptutor.services.narration import mixed_corpus

    return mixed_corpus


# --------------------------------------------------------------------------- #
# Corpus preservation
# --------------------------------------------------------------------------- #


def test_the_corpus_is_the_five_cases_in_order():
    corpus = _corpus()

    assert [case.case_id for case in corpus.CASES] == ["A", "B", "C", "D", "E"]
    assert len(corpus.CASES) == 5


def test_every_case_is_byte_identical_to_the_canonical_text():
    corpus = _corpus()

    for case in corpus.CASES:
        assert case.text == CANONICAL[case.case_id], (
            f"Case {case.case_id} no longer matches the canonical text"
        )


def test_the_persian_joiner_is_preserved_not_normalised_away():
    corpus = _corpus()

    # Cases A, B, C and E contain a zero-width non-joiner; case D does not. The
    # invariant is that whatever the canonical text has, the corpus still has
    # character-for-character — normalising the joiner away would change the word.
    for case_id, canonical in CANONICAL.items():
        text = corpus.case(case_id).text
        assert text.count("\u200c") == canonical.count("\u200c")

    assert "\u200c" in corpus.case("A").text


def test_the_integrity_check_passes_and_reports_its_shape():
    corpus = _corpus()

    report = corpus.check_integrity()

    assert report["cases"] == 5
    assert report["case_ids"] == ["A", "B", "C", "D", "E"]
    assert report["control_case"] == "B"
    assert report["mixed_cases"] == 4
    assert report["characters"] == corpus.total_characters()
    assert "Binary Search" in report["latin_terms"]


def test_the_control_case_is_persian_only_and_never_splits():
    corpus = _corpus()

    control = corpus.case("B")

    assert control.expects_latin is False
    assert control.is_mixed is False
    assert len(control.spans) == 1
    assert control.latin_terms == ()


def test_the_mixed_cases_do_split():
    corpus = _corpus()

    for case_id in ("A", "C", "D", "E"):
        assert _corpus().case(case_id).is_mixed is True


def test_no_case_carries_personal_data_markers():
    corpus = _corpus()

    for case in corpus.CASES:
        assert "@" not in case.text
        assert "http" not in case.text.lower()
        assert case.characters <= corpus.MAX_CASE_CHARS


def test_an_unknown_case_id_is_refused():
    corpus = _corpus()

    try:
        corpus.case("Z")
    except corpus.CorpusIntegrityError:
        return
    raise AssertionError("an unknown case id was accepted")


# --------------------------------------------------------------------------- #
# Segmentation
# --------------------------------------------------------------------------- #


def test_the_spans_reconstruct_every_case_exactly():
    corpus = _corpus()

    for case in corpus.CASES:
        rebuilt = "".join(span.text for span in case.spans)
        assert rebuilt == case.text, f"case {case.case_id} did not survive the split"


def test_each_script_maps_to_one_locale():
    assert codemix.SCRIPT_LOCALES[codemix.ARABIC] == "fa-IR"
    assert codemix.SCRIPT_LOCALES[codemix.LATIN] == "en-US"


def test_case_a_splits_into_persian_term_persian():
    corpus = _corpus()

    spans = corpus.case("A").spans

    assert [span.script for span in spans] == [codemix.ARABIC, codemix.LATIN, codemix.ARABIC]
    assert [span.locale for span in spans] == ["fa-IR", "en-US", "fa-IR"]


def test_a_multi_word_english_term_is_one_span_not_two():
    # The defect this guards: folding neutral runs one at a time split
    # "Binary Search" into two English requests and turned a Persian sentence into
    # one request per word.
    spans = codemix.spans("ابتدا Binary Search را اجرا کن.")

    latin = [span for span in spans if span.script == codemix.LATIN]

    assert len(latin) == 1
    assert latin[0].text.strip() == "Binary Search"
    assert len(spans) == 3


def test_a_persian_only_sentence_is_one_span():
    spans = codemix.spans("این یک جملهٔ ساده است.")

    assert len(spans) == 1
    assert spans[0].script == codemix.ARABIC


def test_the_english_spans_of_case_c_are_the_three_terms():
    corpus = _corpus()

    assert corpus.case("C").latin_terms == ("Flutter،", "API", "JSON")


def test_case_e_keeps_the_two_latin_phrases_apart():
    corpus = _corpus()

    spans = corpus.case("E").spans
    latin = [span.text.strip() for span in spans if span.script == codemix.LATIN]

    assert latin == ["Big O", "O of n،"]


def test_span_indices_are_contiguous_and_ordered():
    corpus = _corpus()

    for case in corpus.CASES:
        indices = [span.index for span in case.spans]
        assert indices == list(range(len(case.spans)))


def test_a_leading_bracket_joins_the_following_run():
    spans = codemix.spans("(API) یک رابط است.")

    assert spans[0].script == codemix.LATIN
    assert spans[0].text.startswith("(")
    assert "".join(span.text for span in spans) == "(API) یک رابط است."


def test_trailing_punctuation_stays_with_the_term_it_follows():
    spans = codemix.spans("از API دریافت کن.")

    latin = [span for span in spans if span.script == codemix.LATIN]

    assert latin[0].text.startswith("API")
    # The space after the term belongs to the English span, which is what puts the
    # switch pause after the term rather than before it.
    assert latin[0].text.endswith(" ")


def test_digits_alone_are_attributed_to_the_lesson_language():
    spans = codemix.spans("۱۲۵")

    assert len(spans) == 1
    assert spans[0].script == codemix.DEFAULT_SCRIPT
    assert spans[0].text == "۱۲۵"


def test_an_unsupported_script_fails_closed():
    try:
        codemix.spans("این متن Привет دارد.")
    except codemix.SegmentationError:
        return
    raise AssertionError("a Cyrillic run was absorbed into a neighbouring span")


def test_blank_text_is_refused():
    try:
        codemix.spans("   ")
    except codemix.SegmentationError:
        return
    raise AssertionError("blank text was accepted")


def test_a_harakat_stays_with_its_letter():
    # A combining mark (category Mn) must not break a word into two spans.
    assert codemix.classify_char("َ") == codemix.ARABIC

    spans = codemix.spans("کِتاب")

    assert len(spans) == 1


def test_the_zero_width_joiner_is_neutral_not_its_own_span():
    assert codemix.classify_char("\u200c") == codemix.NEUTRAL

    spans = codemix.spans("می\u200cکند")

    assert len(spans) == 1
    assert "\u200c" in spans[0].text


def test_latin_letters_with_diacritics_are_latin():
    assert codemix.classify_char("é") == codemix.LATIN
    assert codemix.classify_char("A") == codemix.LATIN
    assert codemix.classify_char("۹") == codemix.NEUTRAL


def test_latin_and_persian_term_helpers_agree_with_the_split():
    text = "از API و کتاب استفاده کن."

    assert codemix.latin_terms(text) == ("API",)
    assert "کتاب" in " ".join(codemix.persian_terms(text))
    assert codemix.persian_terms(text) == ("از", "و کتاب استفاده کن.")
    assert codemix.is_monolingual("فقط فارسی است.") is True
    assert codemix.is_monolingual(text) is False


def test_the_span_summary_is_plain_data_for_a_manifest():
    summary = codemix.span_summary("از API استفاده کن.")

    assert isinstance(summary, list)
    assert all({"index", "script", "locale", "text", "characters"} <= set(row) for row in summary)
    assert "".join(row["text"] for row in summary) == "از API استفاده کن."


def test_only_the_two_recorded_locales_are_reported_as_supported():
    assert codemix.locale_is_supported("fa-IR") is True
    assert codemix.locale_is_supported("en-US") is True
    assert codemix.locale_is_supported("de-AT") is False
    assert codemix.locale_is_supported("not a locale") is False


def test_the_corpus_span_plan_covers_every_case():
    corpus = _corpus()

    plan = corpus.span_plan()

    assert [row["case_id"] for row in plan] == ["A", "B", "C", "D", "E"]
    assert all(row["spans"] for row in plan)

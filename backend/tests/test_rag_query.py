from app.agents.retrieval import _bm25_query
from app.core.config import settings


def test_question_becomes_terms_without_filler_words() -> None:
    text = _bm25_query("How long do I have to return whole-bean coffee?")
    assert text == "long return whole-bean whole bean coffee"


def test_code_keeps_the_hyphen_that_the_index_keeps() -> None:
    # The index stores 'flt' and '-208'; the query must build the same lexemes.
    assert _bm25_query("What is the code FLT-208?") == "code flt-208 flt 208"


def test_only_filler_words_gives_no_query() -> None:
    assert _bm25_query("what is it?") is None


def test_terms_are_unique_and_ordered() -> None:
    assert _bm25_query("refund refund policy policy") == "refund policy"


def test_short_upper_case_tokens_are_kept() -> None:
    assert _bm25_query("HR holiday policy") == "hr holiday policy"
    assert _bm25_query("hr holiday policy") == "holiday policy"


def test_terms_are_capped() -> None:
    text = _bm25_query(" ".join(f"word{index}" for index in range(40)))
    assert text is not None
    assert len(text.split(" ")) == settings.rag_max_terms

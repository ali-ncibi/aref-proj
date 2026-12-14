from app.services.evaluations import answer_error

CITED = [{"document_id": "d1", "title": "shipping.md", "page": None}]
ABSENT_MESSAGE = "The answer cites a passage for a fact that is not in the documents."


def check(
    *,
    expect_absent: bool = False,
    text: str = "30 days.",
    citations: list[dict] | None = None,
    has_scopes: bool = True,
    error: str | None = None,
) -> str | None:
    return answer_error(
        expect_absent=expect_absent,
        text=text,
        citations=CITED if citations is None else citations,
        has_scopes=has_scopes,
        error=error,
    )


def test_present_fact_needs_a_citation() -> None:
    assert check() is None
    assert check(citations=[]) == "The answer has no citation."


def test_absent_fact_passes_without_a_citation() -> None:
    assert check(expect_absent=True, text="I cannot find that.", citations=[]) is None


def test_absent_fact_fails_when_the_answer_cites_a_passage() -> None:
    assert check(expect_absent=True, text="We ship to Japan in 5 days.") == ABSENT_MESSAGE


def test_plain_answer_is_not_flagged() -> None:
    assert check(text="You pay 4.95 euros [1].") is None


def test_an_earlier_error_is_kept() -> None:
    assert check(expect_absent=True, text="", citations=[], error="Model call failed.") == (
        "Model call failed."
    )
    assert check(text="   ", error=None) is None

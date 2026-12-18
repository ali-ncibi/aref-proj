from app.services.evaluations import (
    CorrectnessResult,
    check_numeric,
    is_numeric_reference,
    normalize_answer,
    numbers_in,
    parse_verdict,
    retrieval_hit,
)


class NoModel:
    """A gateway that must not be called for exact and numeric checks."""

    async def chat_model(self, *args, **kwargs):
        raise AssertionError("the model check should not run")


def test_exact_match_ignores_case_citations_and_punctuation() -> None:
    assert normalize_answer("Yes, his name is Richard A. Johnson [1].") == (
        "yes, his name is richard a. johnson"
    )
    assert normalize_answer("**$1,577.00**") == "$1,577.00"


def test_numeric_reference_detects_money_percent_and_ratios() -> None:
    assert is_numeric_reference("$1577.00")
    assert is_numeric_reference("36%")
    assert is_numeric_reference("0.96")
    assert is_numeric_reference("$20 billion")
    assert not is_numeric_reference("Yes, his name is Richard A. Johnson.")
    assert not is_numeric_reference(
        "The Consumer Health business segment will be treated as a discontinued operation."
    )


def test_numeric_check_matches_commas_rounding_and_percent() -> None:
    result = check_numeric("$1577.00", "Capital expenditure was $1,577 million [1].")
    assert result.correct is True
    assert result.method == "numeric"
    result = check_numeric("36%", "It was 36 percent of the total [2].")
    assert result.correct is True
    result = check_numeric("$8.70", "The result is $8.7.")
    assert result.correct is True
    result = check_numeric("$8.70", "The balance was 8.738 billion [1].")
    assert result.correct is True


def test_numeric_check_fails_on_a_wrong_number() -> None:
    result = check_numeric("$1577.00", "Capital expenditure was $1,375 million [1].")
    assert result.correct is False
    assert result.method == "numeric"
    assert "1577.00" in result.reason
    assert check_numeric("$8.70", "The balance was $8.80 billion [1].").correct is False


def test_negative_numbers_are_read() -> None:
    assert numbers_in("-$473 million [1]") == [-473]
    assert numbers_in("(1,577)") == [-1577]


def test_verdict_parser_accepts_pass_and_fail() -> None:
    assert parse_verdict("PASS: The answer states the same amount.") == (
        True,
        "The answer states the same amount.",
    )
    assert parse_verdict("FAIL - The answer gives the wrong number.") == (
        False,
        "The answer gives the wrong number.",
    )
    assert parse_verdict("**Pass**\nSame conclusion.") == (True, "Same conclusion.")
    assert parse_verdict("") == (False, "The answer check returned no verdict.")


async def test_exact_and_numeric_checks_do_not_call_the_model() -> None:
    from app.services.evaluations import check_correctness

    exact = await check_correctness(
        NoModel(),
        "model",
        question="Who was the nominee?",
        reference="Yes, his name is Richard A. Johnson.",
        answer="Yes, his name is Richard A. Johnson [1].",
    )
    assert exact.correct is True
    assert exact.method == "exact"

    numeric = await check_correctness(
        NoModel(),
        "model",
        question="What was capex?",
        reference="$1577.00",
        answer="Capex was $1,577 million [2].",
    )
    assert numeric.correct is True
    assert numeric.method == "numeric"


def test_retrieval_hit_uses_the_expected_document() -> None:
    document = "00000000-0000-0000-0000-000000000001"
    other = "00000000-0000-0000-0000-000000000002"
    assert retrieval_hit(document, [other, document]) is True
    assert retrieval_hit(document, [other]) is False
    assert retrieval_hit(None, [document]) is None
    assert CorrectnessResult().correct is None


def test_retrieval_hit_checks_citations_when_the_answer_cites_them() -> None:
    document = "00000000-0000-0000-0000-000000000001"
    other = "00000000-0000-0000-0000-000000000002"
    # Shown passages do not count when the answer cites a different passage.
    assert retrieval_hit(document, [other, document], [{"document_id": other}]) is False
    assert retrieval_hit(document, [other], [{"document_id": document}]) is True
    # Without citations, the passages shown to the model are checked.
    assert retrieval_hit(document, [other, document], []) is True
    assert retrieval_hit(document, [other], []) is False

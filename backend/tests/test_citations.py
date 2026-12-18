from app.agents.citations import cited_numbers


def test_one_number_in_one_bracket() -> None:
    assert cited_numbers("You pay 4.95 euros [1].") == {1}


def test_several_numbers_in_one_bracket() -> None:
    assert cited_numbers("See [1, 2] and [3].") == {1, 2, 3}


def test_semicolon_and_spacing_are_read_too() -> None:
    assert cited_numbers("Steps [1;2] and [ 3 ]") == {1, 2, 3}


def test_text_without_a_number_gives_nothing() -> None:
    assert cited_numbers("No citation here [n].") == set()

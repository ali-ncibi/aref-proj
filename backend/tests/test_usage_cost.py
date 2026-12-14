from app.services.usage import _cost


def test_cost_adds_llm_and_embedding_prices() -> None:
    prices = ((0.1, 0.3), 0.15)
    value = _cost(prices, 1_000_000, 1_000_000, 1_000_000)
    assert value is not None
    assert abs(value - 0.55) < 1e-9


def test_cost_is_none_when_a_used_price_is_missing() -> None:
    assert _cost((None, 0.15), 10, 0, 0) is None
    assert _cost(((0.1, 0.3), None), 0, 0, 500) is None


def test_cost_ignores_an_unused_price() -> None:
    value = _cost(((0.1, 0.3), None), 1_000_000, 0, 0)
    assert value is not None
    assert abs(value - 0.1) < 1e-9

from app.adapters.ingestion import docling_parser


def test_a_short_file_is_one_pass(monkeypatch) -> None:
    monkeypatch.setattr(docling_parser, "WINDOW_PAGES", 20)

    assert docling_parser.windows_for(20) == [None]
    assert docling_parser.windows_for(0) == [None]


def test_a_long_file_is_read_window_by_window(monkeypatch) -> None:
    monkeypatch.setattr(docling_parser, "WINDOW_PAGES", 20)

    assert docling_parser.windows_for(45) == [(1, 20), (21, 40), (41, 45)]
    assert docling_parser.windows_for(160) == [
        (1, 20),
        (21, 40),
        (41, 60),
        (61, 80),
        (81, 100),
        (101, 120),
        (121, 140),
        (141, 160),
    ]

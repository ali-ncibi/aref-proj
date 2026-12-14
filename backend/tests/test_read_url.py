from app.agents.tools.read_url import _is_private, _to_text


def test_private_addresses_are_rejected() -> None:
    assert _is_private("127.0.0.1")
    assert _is_private("10.0.0.1")
    assert _is_private("::1")
    assert not _is_private("8.8.8.8")


def test_page_text_skips_scripts_and_keeps_the_title() -> None:
    title, text = _to_text(
        "<html><head><title>Hello &amp; bye</title><style>x{}</style></head>"
        "<body><h1>Title</h1><script>bad()</script><p>Body text.</p></body></html>"
    )
    assert title == "Hello & bye"
    assert "Title" in text and "Body text." in text
    assert "bad()" not in text and "x{}" not in text

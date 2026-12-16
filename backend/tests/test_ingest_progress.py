import time
import uuid
from datetime import UTC, datetime

from app.services import ingest_progress


class FakePool:
    """Just enough Redis for the saved progress."""

    def __init__(self, values: dict[str, str] | None = None) -> None:
        self.values = values or {}
        self.saved: dict[str, str] = {}

    async def mget(self, *keys: str):
        return [self.values.get(key) for key in keys]

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.saved[key] = value


def _return(pool):
    async def inner():
        return pool

    return inner


async def test_the_state_of_each_document_is_read(monkeypatch) -> None:
    document_id = uuid.uuid4()
    raw = '{"stage": "reading", "page": 60, "total_pages": 160, "started_at": 1}'
    pool = FakePool({ingest_progress.progress_key(document_id): raw})
    monkeypatch.setattr(ingest_progress, "get_pool", _return(pool))

    found = await ingest_progress.read_many([document_id, uuid.uuid4()])

    assert list(found) == [str(document_id)]
    assert found[str(document_id)]["page"] == 60


async def test_a_broken_redis_reads_nothing(monkeypatch) -> None:
    async def boom():
        raise RuntimeError("redis is down")

    monkeypatch.setattr(ingest_progress, "get_pool", boom)

    assert await ingest_progress.read_many([uuid.uuid4()]) == {}


async def test_the_state_is_saved_with_a_limit(monkeypatch) -> None:
    pool = FakePool()
    monkeypatch.setattr(ingest_progress, "get_pool", _return(pool))
    document_id = uuid.uuid4()

    await ingest_progress.write(document_id, {"stage": "reading", "page": 20})

    key = ingest_progress.progress_key(document_id)
    assert key in pool.saved
    assert '"page": 20' in pool.saved[key]


def test_a_reading_state_shows_the_page_window() -> None:
    started = time.time() - 90

    progress = ingest_progress.to_progress(
        {
            "stage": "reading",
            "page_from": 41,
            "page": 60,
            "total_pages": 160,
            "started_at": started,
        },
        datetime.fromtimestamp(started - 5, UTC),
    )

    assert progress is not None
    assert (progress.page_from, progress.page, progress.total_pages) == (41, 60, 160)
    assert progress.elapsed_seconds >= 89


def test_the_state_of_an_earlier_run_is_dropped() -> None:
    started = time.time() - 600

    progress = ingest_progress.to_progress(
        {"stage": "indexing", "started_at": started, "total": 40},
        datetime.fromtimestamp(started + 5, UTC),
    )

    assert progress is None


def test_an_unknown_stage_is_ignored() -> None:
    assert ingest_progress.to_progress({"stage": "bogus", "started_at": time.time()}, None) is None


def test_an_empty_state_is_ignored() -> None:
    assert ingest_progress.to_progress({}, None) is None

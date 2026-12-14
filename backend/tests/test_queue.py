import uuid

from app.workers import queue


class FakePool:
    """Just enough ARQ for the ingest queue."""

    def __init__(self, waiting: bool = False, takes_job: bool = True) -> None:
        self.waiting = waiting
        self.takes_job = takes_job
        self.calls: list[tuple[str, tuple, dict]] = []
        self.deleted: list[str] = []

    async def zscore(self, key: str, job_id: str):
        assert key == "arq:queue"
        return 1.0 if self.waiting else None

    async def delete(self, *keys: str) -> int:
        self.deleted.extend(keys)
        return len(keys)

    async def enqueue_job(self, name: str, *args, **kwargs):
        self.calls.append((name, args, kwargs))
        return object() if self.takes_job else None


def _return(value):
    async def inner():
        return value

    return inner


async def test_the_job_id_is_the_document_id(monkeypatch) -> None:
    pool = FakePool()
    monkeypatch.setattr(queue, "get_pool", _return(pool))
    document_id = uuid.uuid4()

    queued = await queue.enqueue_ingest(document_id)

    assert queued is True
    name, args, kwargs = pool.calls[0]
    assert name == "ingest_document"
    assert args == (str(document_id),)
    assert kwargs == {"_job_id": f"ingest:{document_id}"}
    # The old job key, its result and any dead marker are gone first.
    assert pool.deleted == [
        f"arq:job:ingest:{document_id}",
        f"arq:result:ingest:{document_id}",
        f"arq:in-progress:ingest:{document_id}",
    ]


async def test_a_job_that_already_waits_is_not_queued_again(monkeypatch) -> None:
    pool = FakePool(waiting=True)
    monkeypatch.setattr(queue, "get_pool", _return(pool))

    assert await queue.enqueue_ingest(uuid.uuid4()) is False
    assert pool.calls == []
    assert pool.deleted == []


async def test_a_finished_job_does_not_block_a_new_one(monkeypatch) -> None:
    pool = FakePool()
    monkeypatch.setattr(queue, "get_pool", _return(pool))

    assert await queue.enqueue_ingest(uuid.uuid4()) is True
    assert len(pool.calls) == 1


async def test_a_broken_redis_does_not_raise(monkeypatch) -> None:
    async def boom():
        raise RuntimeError("redis is down")

    monkeypatch.setattr(queue, "get_pool", boom)

    assert await queue.enqueue_ingest(uuid.uuid4()) is False

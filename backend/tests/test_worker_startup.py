import pytest

from app.workers.main import release_stuck_jobs


class FakeRedis:
    """Just enough Redis for the startup cleanup."""

    def __init__(self, queue: list[bytes], started: set[str]) -> None:
        self.queue = queue
        self.started = started
        self.deleted: list[str] = []

    async def zrange(self, key: str, start: int, end: int) -> list[bytes]:
        assert key == "arq:queue"
        return self.queue

    async def delete(self, key: str) -> int:
        job_id = key.removeprefix("arq:in-progress:")
        if job_id in self.started:
            self.started.discard(job_id)
            self.deleted.append(job_id)
            return 1
        return 0


@pytest.mark.asyncio
async def test_a_queued_job_with_a_started_marker_is_released() -> None:
    redis = FakeRedis([b"job-1", b"job-2"], {"job-1"})

    released = await release_stuck_jobs({"redis": redis})

    assert released == 1
    assert redis.deleted == ["job-1"]


@pytest.mark.asyncio
async def test_a_finished_job_keeps_its_marker_untouched() -> None:
    redis = FakeRedis([], {"job-3"})

    released = await release_stuck_jobs({"redis": redis})

    assert released == 0
    assert redis.started == {"job-3"}


@pytest.mark.asyncio
async def test_no_redis_gives_no_error() -> None:
    assert await release_stuck_jobs({}) == 0

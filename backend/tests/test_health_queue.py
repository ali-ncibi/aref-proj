from app.api.admin.health import queue_state


def test_an_empty_queue_is_healthy() -> None:
    assert queue_state(0, 0) == (True, "No job in the queue.")


def test_a_fresh_job_is_healthy() -> None:
    assert queue_state(3, 20) == (True, "3 job(s) in the queue.")


def test_a_job_that_waited_minutes_is_still_healthy() -> None:
    assert queue_state(1, 240) == (True, "1 job(s) in the queue, oldest waited 4 minute(s).")


def test_a_job_that_waited_too_long_is_not_healthy() -> None:
    ok, detail = queue_state(2, 7200)
    assert not ok
    assert detail == "2 job(s) in the queue, oldest waited 2 hour(s). The queue is stuck."


def test_the_limit_itself_is_healthy() -> None:
    assert queue_state(1, 600)[0] is True
    assert queue_state(1, 601)[0] is False

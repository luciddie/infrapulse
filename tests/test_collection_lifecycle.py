from contextlib import contextmanager
from threading import Event

from app.services.collection_leadership import collection_leadership
from app.services.collection_lifecycle import CollectionScheduler


def test_postgres_leadership_exclusive_and_released():
    with collection_leadership() as first:
        assert first is not None and first()
        with collection_leadership() as second:
            assert second is None
        assert first()
    with collection_leadership() as third:
        assert third is not None and third()


def test_disabled_scheduler_no_database():
    @contextmanager
    def forbidden():
        raise AssertionError("Disabled scheduler contacted database")
        yield
    scheduler = CollectionScheduler(leadership=forbidden)
    scheduler.start('{"enabled":false}', environ={})
    assert scheduler.thread is None
    scheduler.stop()


def test_shutdown_releases_leadership(monkeypatch):
    from app.services import collection_lifecycle as lifecycle

    entered, exited = Event(), Event()

    class FakeEngine:
        enabled = True

        def __init__(self, *args, **kwargs):
            self.stop_event = Event()

        def run_due(self, *, can_dispatch):
            assert can_dispatch()
            entered.set()
            return 0

        def seconds_until_due(self):
            return 300

    @contextmanager
    def leadership():
        try:
            yield lambda: True
        finally:
            exited.set()

    monkeypatch.setattr(lifecycle, "CollectionEngine", FakeEngine)
    scheduler = CollectionScheduler(leadership=leadership)
    scheduler.start('{"enabled":false}', environ={})
    try:
        assert entered.wait(5)
    finally:
        scheduler.stop()
    assert exited.is_set()
    assert scheduler.thread is None

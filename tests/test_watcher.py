import threading
from functools import partial
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

import watch


@pytest.fixture
def monitoring(monkeypatch, tmp_path):
    """Queue monitor threads and advance polling by deterministic one-second ticks."""
    workers = []
    clock = SimpleNamespace(tick=0)

    def queue(target, args, daemon):
        return SimpleNamespace(start=lambda: workers.append(partial(target, *args)))

    monkeypatch.setattr(
        watch,
        "threading",
        SimpleNamespace(Thread=queue, Lock=threading.Lock, Event=threading.Event),
    )
    monkeypatch.setattr(watch, "time", SimpleNamespace(monotonic=lambda: clock.tick))
    fingerprint = Mock(return_value="initial")
    monkeypatch.setattr(watch.snapshots, "fingerprint", fingerprint)
    launch = Mock(return_value=True)

    def resolve(key):
        (tmp_path / key).mkdir(exist_ok=True)
        return tmp_path / key, {}

    watcher = watch.Watchers(resolve, launch, interval=1, delay=2)

    def poll(*digests, worker=0):
        task = workers[worker]
        event = task.args[1]
        ticks = iter(digests)

        def wait(interval):
            if event.is_set():
                return True
            digest = next(ticks, None)
            if digest is None:
                return True
            clock.tick += interval
            if isinstance(digest, BaseException) or callable(digest):
                fingerprint.side_effect = digest
            else:
                fingerprint.side_effect = None
                fingerprint.return_value = digest
            return False

        monkeypatch.setattr(event, "wait", wait)
        task()

    return SimpleNamespace(
        watcher=watcher,
        poll=poll,
        workers=workers,
        clock=clock,
        launch=launch,
        fingerprint=fingerprint,
    )


def test_enable_is_idempotent_and_unchanged_files_do_not_trigger_runs(monitoring):
    m = monitoring
    m.watcher.enable("app")
    m.watcher.enable("app")
    assert len(m.workers) == 1
    m.poll(*["initial"] * 5)
    assert m.watcher.state() == {"watching": ["app"], "watchErrors": {}}
    m.launch.assert_not_called()


def test_edits_restart_debounce_and_later_edits_schedule_new_runs(monitoring):
    m = monitoring
    launches = []

    def launch(key):
        launches.append((key, m.clock.tick))
        return True

    m.launch.side_effect = launch
    m.watcher.enable("web")
    m.poll("a", "a", "b", "b", "b", "b", "c", "c", "c", "c")
    assert launches == [("web", 5), ("web", 9)]
    assert m.watcher.state()["watchErrors"] == {}


def test_busy_runner_retries_once_idle_then_clears_pending_work(monitoring):
    m = monitoring
    m.launch.side_effect = [False, False, True]
    m.watcher.enable("api")
    m.poll(*["changed"] * 8)
    assert m.launch.call_args_list == [call("api")] * 3
    assert m.watcher.state() == {"watching": ["api"], "watchErrors": {}}


def test_initial_scan_failure_leaves_no_polling_thread(monitoring):
    m = monitoring
    m.fingerprint.side_effect = OSError("initial scan failed")
    with pytest.raises(OSError):
        m.watcher.enable("api")
    assert not m.workers
    assert m.watcher.state()["watching"] == []


@pytest.mark.parametrize("where", ["scan", "launch"])
def test_runtime_error_stops_only_broken_watch_and_hides_private_details(
    monitoring, where
):
    m = monitoring
    m.watcher.enable("web")
    m.watcher.enable("api")
    error = RuntimeError("secret/user/source.py")
    if where == "scan":
        m.poll(error)
    else:
        m.launch.side_effect = error
        m.poll("changed", "changed", "changed")

    state = m.watcher.state()
    assert state["watching"] == ["api"]
    assert set(state["watchErrors"]) == {"web"}
    assert state["watchErrors"]["web"] and "secret" not in str(state)
    # A client editing the returned snapshot cannot mutate the watch registry.
    state["watchErrors"].clear()
    state["watching"].clear()
    assert "web" in m.watcher.state()["watchErrors"]
    m.fingerprint.side_effect = None
    m.watcher.enable("web")
    assert m.watcher.state() == {"watching": ["api", "web"], "watchErrors": {}}


def test_disable_clears_last_error_even_when_monitor_already_stopped(monitoring):
    m = monitoring
    m.watcher.enable("app")
    m.poll(OSError("unavailable"))
    assert "app" in m.watcher.state()["watchErrors"]
    m.watcher.disable("app")
    m.watcher.disable("app")
    assert m.watcher.state() == {"watching": [], "watchErrors": {}}


def test_disable_during_last_scan_prevents_queued_launch(monitoring):
    m = monitoring
    m.watcher.enable("web")

    def disable(_):
        m.watcher.disable("web")
        return "changed"

    m.poll("changed", "changed", disable)
    m.launch.assert_not_called()
    assert m.watcher.state() == {"watching": [], "watchErrors": {}}


def test_error_from_replaced_monitor_cannot_cancel_new_watch(monitoring):
    m = monitoring
    m.watcher.enable("app")

    def replace(_):
        m.watcher.disable("app")
        m.fingerprint.side_effect = None
        m.watcher.enable("app")
        raise RuntimeError("previous monitor stopped")

    m.poll(replace)
    assert len(m.workers) == 2
    assert m.watcher.state() == {"watching": ["app"], "watchErrors": {}}
    m.poll("new", "new", "new", worker=1)
    m.launch.assert_called_once_with("app")


def test_stop_cancels_all_queued_workers(monitoring):
    m = monitoring
    for key in ("app", "api"):
        m.watcher.enable(key)
    m.watcher.stop()
    m.watcher.stop()
    m.fingerprint.reset_mock()
    for index in range(2):
        m.poll("changed", "changed", "changed", worker=index)
    m.fingerprint.assert_not_called()
    m.launch.assert_not_called()
    assert m.watcher.state() == {"watching": [], "watchErrors": {}}


def test_replaced_folder_stops_watch(monitoring, tmp_path):
    m = monitoring
    m.watcher.enable("app")
    (tmp_path / "app").rename(tmp_path / "old")
    (tmp_path / "app").mkdir()
    m.poll("changed")
    assert m.watcher.state()["watchErrors"]["app"]
    assert m.watcher.state()["watching"] == []
    m.launch.assert_not_called()

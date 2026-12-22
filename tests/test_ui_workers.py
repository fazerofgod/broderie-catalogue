import gc
import threading

import pytest

from ui.workers import TaskRunner


@pytest.fixture
def runner(qapp):
    r = TaskRunner(max_threads=4)
    yield r
    r.shutdown(3000)


def test_result_and_callbacks_run_in_ui_thread(qtbot, runner):
    seen = {}

    def fn(ctx):
        seen["worker"] = threading.current_thread()
        return 42

    got = []
    runner.submit(fn, on_result=lambda v: (got.append(v), seen.__setitem__("cb", threading.current_thread())))
    qtbot.waitUntil(lambda: got == [42], timeout=3000)
    assert seen["worker"] is not threading.main_thread()
    assert seen["cb"] is threading.main_thread()


def test_progress_and_message(qtbot, runner):
    prog, msgs = [], []

    def fn(ctx):
        ctx.progress(1, 2, "a")
        ctx.message("bonjour")
        ctx.progress(2, 2, "b")

    done = []
    runner.submit(fn, on_progress=lambda *a: prog.append(a), on_message=msgs.append,
                  on_finished=lambda: done.append(1))
    qtbot.waitUntil(lambda: bool(done), timeout=3000)
    assert prog == [(1, 2, "a"), (2, 2, "b")] and msgs == ["bonjour"]


def test_error_is_reported_not_raised(qtbot, runner):
    errs = []

    def fn(ctx):
        raise ValueError("boum")

    runner.submit(fn, on_error=errs.append)
    qtbot.waitUntil(lambda: errs == ["boum"], timeout=3000)


def test_base_exception_is_reported_not_raised(qtbot, runner):
    errs = []

    def fn(ctx):
        raise SystemExit("stop")

    runner.submit(fn, on_error=errs.append)
    qtbot.waitUntil(lambda: errs == ["stop"], timeout=3000)


def test_cancel(qtbot, runner):
    started, got = threading.Event(), []

    def fn(ctx):
        started.set()
        ctx.cancel.wait(5)
        return ctx.cancelled

    w = runner.submit(fn, on_result=got.append)
    assert started.wait(2)
    w.cancel()
    qtbot.waitUntil(lambda: got == [True], timeout=3000)


def test_reference_kept_without_caller_reference(qtbot, runner):
    got = []
    gate = threading.Event()

    def fn(ctx):
        gate.wait(2)
        return "ok"

    runner.submit(fn, on_result=got.append)      # aucune référence conservée par l'appelant
    gc.collect()
    gate.set()
    qtbot.waitUntil(lambda: got == ["ok"], timeout=3000)
    qtbot.waitUntil(lambda: runner.active_count == 0, timeout=3000)


def test_generation_ignores_stale_results(qtbot, runner):
    got, release = [], threading.Event()

    def slow(ctx):
        release.wait(3)
        return "ancien"

    runner.submit(slow, key="k", on_result=got.append)
    runner.submit(lambda ctx: "récent", key="k", on_result=got.append)
    qtbot.waitUntil(lambda: got == ["récent"], timeout=3000)
    release.set()
    qtbot.wait(200)
    assert got == ["récent"]
    assert runner.generation("k") == 2


def test_shutdown_cancels_and_waits(qtbot, qapp):
    r = TaskRunner()
    started = threading.Event()

    def fn(ctx):
        started.set()
        ctx.cancel.wait(10)

    r.submit(fn)
    assert started.wait(2)
    assert r.shutdown(3000) is True
    assert r.submit(lambda c: 1) is None        # plus de nouvelle tâche après l'arrêt


def _gated(release, value, boom=False):
    def fn(ctx):
        release.wait(3)
        if boom:
            raise ValueError("secret")
        return value
    return fn


def test_superseded_task_still_finishes_but_delivers_no_result(qtbot, runner, caplog):
    ev, release = [], threading.Event()
    caplog.set_level("ERROR", logger="broderie.workers")
    runner.submit(_gated(release, "A", boom=True), key="k", on_result=lambda v: ev.append(("rA", v)),
                  on_error=lambda m: ev.append(("eA", m)), on_finished=lambda: ev.append("fA"))
    runner.submit(_gated(release, "B"), key="k", on_result=lambda v: ev.append(("rB", v)),
                  on_finished=lambda: ev.append("fB"))
    assert runner.is_running("k")
    release.set()
    qtbot.waitUntil(lambda: not runner.is_running("k") and len(ev) >= 3, timeout=3000)
    qtbot.wait(150)
    assert sorted(map(str, ev)) == sorted(map(str, [("rB", "B"), "fA", "fB"]))
    assert "ValueError" in caplog.text                  # l'exception de A est journalisée, pas muette


def test_three_rapid_submissions_same_key(qtbot, runner):
    ev, release = [], threading.Event()
    for n in "ABC":
        runner.submit(_gated(release, n), key="k", on_result=lambda v: ev.append(("r", v)),
                      on_finished=lambda n=n: ev.append(("f", n)))
    release.set()
    qtbot.waitUntil(lambda: not runner.is_running("k") and len(ev) >= 4, timeout=3000)
    qtbot.wait(150)
    assert sorted(ev) == [("f", "A"), ("f", "B"), ("f", "C"), ("r", "C")]


def test_cancel_then_resubmit(qtbot, runner):
    ev = []
    w = runner.submit(lambda c: (c.cancel.wait(3), "A")[1], key="k", on_result=lambda v: ev.append(("r", v)),
                      on_finished=lambda: ev.append("fA"))
    w.cancel()
    runner.submit(lambda c: "B", key="k", on_result=lambda v: ev.append(("r", v)), on_finished=lambda: ev.append("fB"))
    qtbot.waitUntil(lambda: not runner.is_running("k") and len(ev) >= 3, timeout=3000)
    qtbot.wait(150)
    assert sorted(map(str, ev)) == sorted(map(str, [("r", "B"), "fA", "fB"]))

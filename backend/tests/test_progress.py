import io

from eval.progress import Progress


def test_progress_lines_and_eta():
    out, now = io.StringIO(), [0.0]
    p = Progress(4, "bm25", stream=out, every=2, clock=lambda: now[0])
    for _ in range(4):
        now[0] += 3
        p.step()
    lines = out.getvalue().splitlines()
    assert lines == ["[2/4] bm25 · 6s elapsed, ~6s left", "[4/4] bm25 · 12s elapsed, ~0s left"]


def test_progress_note_and_first_step_without_eta():
    out, now = io.StringIO(), [0.0]
    p = Progress(3, "e2e", stream=out, clock=lambda: now[0])
    now[0] += 2
    p.step("qa-01 ok")
    assert out.getvalue().splitlines() == ["[1/3] e2e qa-01 ok · 2s elapsed"]

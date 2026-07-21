"""Tests for the kanban CLI surface (hermes_cli.kanban)."""

from __future__ import annotations

import argparse
import json
import os
import threading
from pathlib import Path

import pytest

from hermes_cli import kanban as kc
from hermes_cli import kanban_db as kb


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    kb.init_db()
    return home


# ---------------------------------------------------------------------------
# Workspace flag parsing
# ---------------------------------------------------------------------------







# ---------------------------------------------------------------------------
# run_slash smoke tests (end-to-end via the same entry both CLI and gateway use)
# ---------------------------------------------------------------------------



def test_kanban_list_json_includes_session_id(kanban_home):
    """JSON output exposes `session_id` so external clients (Scarf, web
    dashboards) don't need a side query to filter by chat session."""
    from hermes_cli import kanban_db as kb
    with kb.connect() as conn:
        kb.create_task(
            conn, title="acp task", assignee="alice", session_id="acp-x"
        )
    raw = kc.run_slash("list --json")
    payload = json.loads(raw)
    assert any(
        row.get("title") == "acp task"
        and row.get("session_id") == "acp-x"
        for row in payload
    )


def test_board_override_is_isolated_per_concurrent_call(kanban_home, monkeypatch):
    kb.create_board("alpha")
    kb.create_board("beta")

    parser = argparse.ArgumentParser(prog="hermes", add_help=False)
    sub = parser.add_subparsers(dest="command")
    kc.build_parser(sub)

    barrier = threading.Barrier(2)
    original_init_db = kb.init_db

    def slow_init_db(*args, **kwargs):
        try:
            barrier.wait(timeout=5)
        except threading.BrokenBarrierError:
            pass
        return original_init_db(*args, **kwargs)

    monkeypatch.setattr(kb, "init_db", slow_init_db)

    failures: list[str] = []

    def worker(board: str, title: str) -> None:
        args = parser.parse_args(["kanban", "--board", board, "create", title])
        rc = kc.kanban_command(args)
        if rc != 0:
            failures.append(f"{board}:{rc}")

    t1 = threading.Thread(target=worker, args=("alpha", "alpha-task"))
    t2 = threading.Thread(target=worker, args=("beta", "beta-task"))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert failures == []

    with kb.connect_closing(board="alpha") as conn:
        alpha_titles = [row.title for row in kb.list_tasks(conn, limit=100)]
    with kb.connect_closing(board="beta") as conn:
        beta_titles = [row.title for row in kb.list_tasks(conn, limit=100)]

    assert alpha_titles == ["alpha-task"]
    assert beta_titles == ["beta-task"]


# ---------------------------------------------------------------------------
# Integration with the COMMAND_REGISTRY
# ---------------------------------------------------------------------------






# ---------------------------------------------------------------------------
# reclaim + reassign CLI smoke tests
# ---------------------------------------------------------------------------

def test_run_slash_reclaim_running_task(kanban_home):
    import re
    import time
    import secrets
    from hermes_cli import kanban_db as kb

    out1 = kc.run_slash("create 'stuck worker task' --assignee broken-model")
    m = re.search(r"(t_[a-f0-9]+)", out1)
    assert m
    tid = m.group(1)

    # Simulate a running claim outside TTL.
    conn = kb.connect()
    try:
        lock = secrets.token_hex(4)
        conn.execute(
            "UPDATE tasks SET status='running', claim_lock=?, claim_expires=?, "
            "worker_pid=? WHERE id=?",
            (lock, int(time.time()) + 3600, 4242, tid),
        )
        conn.execute(
            "INSERT INTO task_runs (task_id, status, claim_lock, claim_expires, "
            "worker_pid, started_at) VALUES (?, 'running', ?, ?, ?, ?)",
            (tid, lock, int(time.time()) + 3600, 4242, int(time.time())),
        )
        rid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute("UPDATE tasks SET current_run_id=? WHERE id=?", (rid, tid))
        conn.commit()
    finally:
        conn.close()

    out = kc.run_slash(f"reclaim {tid} --reason 'test'")
    assert "Reclaimed" in out, out
    # Status back to ready.
    out2 = kc.run_slash(f"show {tid}")
    assert "ready" in out2.lower()




# ---------------------------------------------------------------------------
# /kanban specify — slash surface (same entry point CLI + gateway use)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# /kanban help / no-args / unknown-action UX (issue #21794)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# #68613: unblock positional preflight (no partial mutation)
# ---------------------------------------------------------------------------


def test_unblock_rejects_reason_looking_positional_before_mutation(kanban_home, capsys):
    """Reason text before a real id must not partially unblock."""
    import re

    out = kc.run_slash("create 'x' --assignee alice")
    tid = re.search(r"(t_[a-f0-9]+)", out).group(1)
    kc.run_slash(f"claim {tid}")
    assert "Blocked" in kc.run_slash(f"block {tid} 'need decision'")

    ns = argparse.Namespace(
        task_ids=["skill external_dirs fixed; retry review", tid],
        reason=None,
    )
    code = kc._cmd_unblock(ns)
    captured = capsys.readouterr()
    assert code == 1
    assert "invalid task id" in captured.err
    assert "--reason" in captured.err
    assert "No tasks were unblocked" in captured.err
    show = kc.run_slash(f"show {tid}")
    assert "blocked" in show.lower()


def test_unblock_with_reason_flag_and_valid_id(kanban_home):
    import re

    out = kc.run_slash("create 'x' --assignee alice")
    tid = re.search(r"(t_[a-f0-9]+)", out).group(1)
    kc.run_slash(f"claim {tid}")
    kc.run_slash(f"block {tid} 'need decision'")
    ns = argparse.Namespace(task_ids=[tid], reason="skill external_dirs fixed")
    assert kc._cmd_unblock(ns) == 0
    show = kc.run_slash(f"show {tid}")
    status_line = next(
        line for line in show.splitlines() if line.strip().lower().startswith("status")
    )
    assert "blocked" not in status_line.lower()
    assert "ready" in status_line.lower() or "todo" in status_line.lower()


def test_unblock_accepts_legacy_short_hex_ids(kanban_home, capsys):
    """Legacy short t_<hex> ids (any length) must still unblock (#68668 policy)."""
    import re

    out = kc.run_slash("create 'x' --assignee alice")
    tid = re.search(r"(t_[a-f0-9]+)", out).group(1)
    # Synthesize a short-looking id shape for the validator itself.
    assert kc._looks_like_task_id("t_abcd")
    assert kc._looks_like_task_id(tid)
    assert not kc._looks_like_task_id("skill external_dirs fixed")
    assert not kc._looks_like_task_id("")


def test_unblock_bulk_valid_ids_no_partial_on_unknown(kanban_home, capsys):
    """Unknown but well-formed ids must not crash; valid blocked ids still unblock."""
    import re

    out = kc.run_slash("create 'x' --assignee alice")
    tid = re.search(r"(t_[a-f0-9]+)", out).group(1)
    kc.run_slash(f"claim {tid}")
    kc.run_slash(f"block {tid} 'need decision'")
    ns = argparse.Namespace(task_ids=[tid, "t_deadbeef"], reason=None)
    code = kc._cmd_unblock(ns)
    captured = capsys.readouterr()
    # One success, one cannot-unblock → non-zero, but the valid one unblocked.
    assert code == 1
    show = kc.run_slash(f"show {tid}")
    status_line = next(
        line for line in show.splitlines() if line.strip().lower().startswith("status")
    )
    assert "blocked" not in status_line.lower()


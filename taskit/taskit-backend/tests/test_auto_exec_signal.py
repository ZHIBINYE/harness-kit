"""Failing tests for the auto-trigger-on-IN_PROGRESS Django signal.

These tests cover scenarios S1–S7 from the scenario matrix in
docs/mock-first/multi-user-project-mgmt/tracker.md (Auto-exec signal section).

The signal does NOT exist yet — every test here is expected to fail until
tasks/signals.py receives the ``auto_trigger_on_in_progress`` receiver.

Patch target: ``tasks.signals.get_strategy``
The signal will do ``from .execution import get_strategy`` inside signals.py,
binding the name ``get_strategy`` at module level.  We use ``create=True``
on every patch so tests can run even before that import exists; without it
every test would die with AttributeError before reaching its assertion.

Expected failure modes before implementation:
  S1 — AssertionError: trigger not called (signal doesn't exist)
  S2 — passes trivially *if* signal absent (no trigger and no error); we add
       an explicit assertion that the history row exists to keep it meaningful.
       Once the signal is implemented, the patch ensures trigger is not called.
  S3 — ImportError on ``from tasks.signals import auto_trigger_on_in_progress``
       converted to self.fail() so the test shows FAIL not ERROR.
  S4 — passes trivially when signal absent; becomes meaningful once signal exists.
  S5 — AssertionError: trigger not called + metadata not updated.
  S6 — passes trivially when signal absent; becomes meaningful once signal exists.
  S7 — assertLogs raises AssertionError (no log emitted because signal absent).
"""

import logging
from unittest.mock import MagicMock, patch

from django.test import override_settings

from tasks.models import Task, TaskHistory, TaskStatus
from .base import APITestCase


# Patch target — the signal will import get_strategy into tasks.signals
# via ``from .execution import get_strategy``.
_GET_STRATEGY_PATH = "tasks.signals.get_strategy"

# create=True lets patch create the attribute even when it doesn't exist yet.
# This is intentional: we want the *assertion* to fail, not the patch setup.
_P = {"create": True}


def _make_mock_strategy():
    """Return a Mock that looks like a configured ExecutionStrategy."""
    strategy = MagicMock()
    strategy.trigger = MagicMock()
    return strategy


class TestAutoExecSignal(APITestCase):
    """Signal fires strategy.trigger(task) when TaskHistory records status→IN_PROGRESS."""

    def setUp(self):
        super().setUp()
        self.board = self.make_board()

    def _make_in_progress_history(self, task, changed_by="human@example.com",
                                  old_value="TODO"):
        """Create a TaskHistory row: status field, old→IN_PROGRESS."""
        return TaskHistory.objects.create(
            task=task,
            field_name="status",
            old_value=old_value,
            new_value="IN_PROGRESS",
            changed_by=changed_by,
        )

    # ── S1: Happy path — signal fires once ─────────────────────────────────

    @override_settings(ODIN_EXECUTION_STRATEGY="local")
    def test_s1_trigger_called_once_on_in_progress(self):
        """S1: Human moves task TODO→IN_PROGRESS; strategy.trigger called exactly once."""
        mock_strategy = _make_mock_strategy()
        task = self.make_task(self.board, status=TaskStatus.TODO)

        with patch(_GET_STRATEGY_PATH, return_value=mock_strategy, **_P):
            self._make_in_progress_history(task)

        mock_strategy.trigger.assert_called_once()
        triggered_task = mock_strategy.trigger.call_args[0][0]
        self.assertEqual(triggered_task.id, task.id)

    # ── S2: No strategy configured — silent no-op ──────────────────────────

    @override_settings(ODIN_EXECUTION_STRATEGY="")
    def test_s2_no_trigger_when_strategy_not_configured(self):
        """S2: ODIN_EXECUTION_STRATEGY is empty; get_strategy() returns None; trigger not called.

        When the signal is absent this test passes trivially (no trigger called).
        The row-existence assertion keeps it meaningful: it verifies the save
        succeeded without side-effects, which remains correct after implementation.
        After implementation, the patch(return_value=None) exercises the
        ``if strategy is None: return`` guard.
        """
        task = self.make_task(self.board, status=TaskStatus.TODO)

        # Patch get_strategy to return None — mirrors real behaviour when env var unset.
        with patch(_GET_STRATEGY_PATH, return_value=None, **_P):
            history = self._make_in_progress_history(task)

        # History row must exist — save succeeded with no error
        self.assertTrue(TaskHistory.objects.filter(id=history.id).exists())
        # No trigger object to assert on since strategy is None — the test is
        # structurally correct: if the signal called strategy.trigger() it would
        # AttributeError on None and bubble up as a 500, caught by the try/except in S7.
        # Here we confirm no exception propagated and the row exists.

    # ── S3: Idempotency — metadata guard prevents double-fire ──────────────

    @override_settings(ODIN_EXECUTION_STRATEGY="local")
    def test_s3_trigger_not_called_when_metadata_mark_present(self):
        """S3: task.metadata already marks the history row as triggered;
        calling the signal receiver directly must not invoke trigger again.

        This test calls the signal function directly (bypassing Django's dispatch)
        to isolate the idempotency guard without relying on TaskHistory.save().
        ImportError means the signal is not implemented yet → FAIL.
        """
        try:
            from tasks.signals import auto_trigger_on_in_progress
        except ImportError:
            self.fail(
                "tasks.signals.auto_trigger_on_in_progress does not exist — "
                "implement the signal to make this test pass."
            )

        mock_strategy = _make_mock_strategy()
        task = self.make_task(self.board, status=TaskStatus.IN_PROGRESS)

        # Create a history row so we have a real PK to use as the idempotency mark.
        history = TaskHistory.objects.create(
            task=task,
            field_name="status",
            old_value="TODO",
            new_value="IN_PROGRESS",
            changed_by="human@example.com",
        )

        # Simulate view code that already ran trigger and wrote the metadata mark.
        task.metadata["execution_triggered_for_history_id"] = history.id
        task.save(update_fields=["metadata"])

        # Now invoke the signal receiver directly — it should bail early on the mark.
        with patch(_GET_STRATEGY_PATH, return_value=mock_strategy, **_P):
            auto_trigger_on_in_progress(
                sender=TaskHistory,
                instance=history,
                created=True,
            )

        mock_strategy.trigger.assert_not_called()

    # ── S4: Wrong field — not a status change ──────────────────────────────

    @override_settings(ODIN_EXECUTION_STRATEGY="local")
    def test_s4_no_trigger_on_non_status_field_change(self):
        """S4: TaskHistory row for 'priority' field; signal ignores non-status rows.

        Passes trivially when signal absent. Becomes a real guard once implemented:
        the ``if instance.field_name != 'status': return`` branch is exercised.
        We add an explicit assert that trigger was NOT called so the test has
        a meaningful assertion in both states.
        """
        mock_strategy = _make_mock_strategy()
        task = self.make_task(self.board, status=TaskStatus.IN_PROGRESS)

        with patch(_GET_STRATEGY_PATH, return_value=mock_strategy, **_P):
            TaskHistory.objects.create(
                task=task,
                field_name="priority",
                old_value="MEDIUM",
                new_value="HIGH",
                changed_by="human@example.com",
            )

        mock_strategy.trigger.assert_not_called()

    # ── S5: Rerun — DONE→IN_PROGRESS, stale metadata mark ─────────────────

    @override_settings(ODIN_EXECUTION_STRATEGY="local")
    def test_s5_trigger_called_on_rerun_done_to_in_progress(self):
        """S5: task was DONE, metadata has a stale execution_triggered_for_history_id.
        A new TaskHistory row has a higher id → trigger fires, metadata updated.
        """
        mock_strategy = _make_mock_strategy()
        task = self.make_task(self.board, status=TaskStatus.DONE)

        # Seed metadata with a stale (low) history id — guaranteed lower than any real PK.
        task.metadata["execution_triggered_for_history_id"] = 1
        task.save(update_fields=["metadata"])

        with patch(_GET_STRATEGY_PATH, return_value=mock_strategy, **_P):
            new_history = TaskHistory.objects.create(
                task=task,
                field_name="status",
                old_value="DONE",
                new_value="IN_PROGRESS",
                changed_by="human@example.com",
            )

        # Trigger must fire — this is a new, unseen history row.
        mock_strategy.trigger.assert_called_once()

        # Metadata must be updated to the new history id after the signal runs.
        task.refresh_from_db()
        self.assertEqual(
            task.metadata.get("execution_triggered_for_history_id"),
            new_history.id,
        )

    # ── S6: Agent-initiated change — avoid loops ───────────────────────────

    @override_settings(ODIN_EXECUTION_STRATEGY="local")
    def test_s6_no_trigger_when_changed_by_odin_agent(self):
        """S6: changed_by contains '@odin.agent' — signal must skip to avoid loops.

        Passes trivially when signal absent.  Meaningful once the
        ``if '@odin.agent' in changed_by: return`` guard is in place.
        """
        mock_strategy = _make_mock_strategy()
        task = self.make_task(self.board, status=TaskStatus.TODO)

        with patch(_GET_STRATEGY_PATH, return_value=mock_strategy, **_P):
            TaskHistory.objects.create(
                task=task,
                field_name="status",
                old_value="TODO",
                new_value="IN_PROGRESS",
                changed_by="claude+sonnet@odin.agent",
            )

        mock_strategy.trigger.assert_not_called()

    # ── S7: trigger() raises — error logged, save succeeds, no 500 ─────────

    @override_settings(ODIN_EXECUTION_STRATEGY="local")
    def test_s7_trigger_exception_is_swallowed_and_logged(self):
        """S7: strategy.trigger() raises RuntimeError; history row still in DB,
        no exception propagates out of the signal, error is logged at ERROR level.

        Expected failure before implementation:
          assertLogs raises AssertionError — no log emitted because signal absent.
        """
        mock_strategy = _make_mock_strategy()
        mock_strategy.trigger.side_effect = RuntimeError("boom — execution backend down")

        task = self.make_task(self.board, status=TaskStatus.TODO)

        with patch(_GET_STRATEGY_PATH, return_value=mock_strategy, **_P):
            with self.assertLogs("taskit.signals", level=logging.ERROR):
                # Must not raise — the signal swallows the exception
                history = TaskHistory.objects.create(
                    task=task,
                    field_name="status",
                    old_value="TODO",
                    new_value="IN_PROGRESS",
                    changed_by="human@example.com",
                )

        # History row must exist — the original save() succeeded despite the trigger error.
        self.assertTrue(TaskHistory.objects.filter(id=history.id).exists())

        # trigger() must have been called (the signal reached it before the error).
        mock_strategy.trigger.assert_called_once()

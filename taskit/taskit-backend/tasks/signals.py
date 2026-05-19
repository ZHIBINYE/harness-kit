"""Auto-comment on significant task status transitions.

Listens for TaskHistory post_save events. When a task transitions to
FAILED or DONE via a mechanism that doesn't already post its own comment
(e.g. manual status change in the UI, DAG executor fallback), this signal
creates a system comment recording the transition.

Execution results from Odin's execution_result endpoint already post
detailed metric comments — those are identified by changed_by containing
"@odin.agent" and are skipped here to avoid duplicate comments.
"""

import logging

from django.db.models.signals import post_save
from django.dispatch import receiver

from .execution import get_strategy

logger = logging.getLogger("taskit.signals")


@receiver(post_save, sender="tasks.TaskHistory")
def auto_comment_on_status_transition(sender, instance, created, **kwargs):
    """Create a system comment when a task transitions to FAILED or DONE."""
    if not created:
        return

    if instance.field_name != "status":
        return

    new_status = (instance.new_value or "").upper()
    if new_status not in ("FAILED", "DONE"):
        return

    # Skip if this change came from execution_result (already posts its own comment).
    # execution_result uses actor emails like "claude+model@odin.agent".
    changed_by = instance.changed_by or ""
    if "@odin.agent" in changed_by:
        return

    # Avoid circular import
    from .models import TaskComment

    # Guard against duplicate: don't comment if a system comment for the same
    # transition was already posted in the last 5 seconds
    from django.utils import timezone
    import datetime

    cutoff = timezone.now() - datetime.timedelta(seconds=5)
    existing = TaskComment.objects.filter(
        task_id=instance.task_id,
        author_email="system@taskit",
        created_at__gte=cutoff,
        content__contains=new_status,
    ).exists()
    if existing:
        return

    # If we already have a rich failure comment, skip generic status noise.
    if new_status == "FAILED":
        rich_failure_exists = TaskComment.objects.filter(
            task_id=instance.task_id,
            created_at__gte=cutoff,
        ).exclude(author_email="system@taskit").filter(
            content__contains="Failure type:"
        ).exists()
        if rich_failure_exists:
            return

    old_status = instance.old_value or "unknown"
    content = f"Status changed: {old_status} \u2192 {new_status} (by {changed_by})"

    TaskComment.objects.create(
        task_id=instance.task_id,
        author_email="system@taskit",
        author_label="system",
        content=content,
    )
    logger.info(
        "[task:%s] Auto-comment: %s \u2192 %s (by %s)",
        instance.task_id, old_status, new_status, changed_by,
    )


@receiver(post_save, sender="tasks.TaskHistory")
def auto_trigger_on_in_progress(sender, instance, created, **kwargs):
    """Trigger Odin execution when a task transitions to IN_PROGRESS.

    Centralized fallback: existing view code paths still call strategy.trigger()
    explicitly, but those callsites mark task.metadata['execution_triggered_for_history_id']
    so this signal won't double-fire. Any future code path that creates a status
    history row will auto-fire execution via this signal.

    Behavior:
      - Fires only when field_name == "status" AND new_value.upper() == "IN_PROGRESS"
      - Skips if changed_by contains "@odin.agent" (agent moved status itself)
      - Skips if get_strategy() returns None (ODIN_EXECUTION_STRATEGY unset)
      - Skips if task.metadata['execution_triggered_for_history_id'] >= instance.id
      - Updates task.metadata with current history id atomically before calling trigger
      - Swallows + logs strategy.trigger() exceptions so the original save() succeeds
    """
    if not created:
        return

    if instance.field_name != "status":
        return

    if (instance.new_value or "").upper() != "IN_PROGRESS":
        return

    if "@odin.agent" in (instance.changed_by or ""):
        return

    # Lazy import of Task to avoid circular imports at module load time.
    from .models import Task

    strategy = get_strategy()
    if strategy is None:
        return

    try:
        task = Task.objects.get(id=instance.task_id)
    except Task.DoesNotExist:
        logger.warning(
            "auto_trigger_on_in_progress: Task %s not found (history=%s) \u2014 skipping",
            instance.task_id, instance.id,
        )
        return

    # Idempotency guard: if a previous code path already triggered for this
    # history id (or a newer one) AND the task is already in the target state,
    # bail out without calling trigger again.
    #
    # The task-status check is critical: if the task's current status doesn't
    # match the history's new_value, the mark is stale (left over from a prior
    # execution cycle) and we must trigger even if the stored id >= instance.id.
    triggered_for = task.metadata.get("execution_triggered_for_history_id")
    task_current_status = (task.status or "").upper()
    new_status_upper = (instance.new_value or "").upper()
    if (
        triggered_for is not None
        and triggered_for >= instance.id
        and task_current_status == new_status_upper
    ):
        return

    # Mark atomically before calling trigger so a concurrent post_save for the
    # same history row cannot sneak through while trigger() is still running.
    task.metadata["execution_triggered_for_history_id"] = instance.id
    task.save(update_fields=["metadata"])

    try:
        strategy.trigger(task)
        logger.info(
            "Auto-triggered execution for task %s (history=%s)",
            task.id, instance.id,
        )
    except Exception:
        logger.exception(
            "Auto-trigger failed for task %s (history=%s)",
            task.id, instance.id,
        )

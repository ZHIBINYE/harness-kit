# Multi-User Project Management — MVP Tracker

**Owner:** Zhibin.Ye
**Status:** Wave 0 — design freeze
**Started:** 2026-05-18
**Branch:** `claude/zealous-wright-421323`

## Goal

Multi-user project management on EC2 with roles (admin / project manager / developer), per-project visibility, and event-driven auto-execution when a task transitions to `IN_PROGRESS`.

**Scope (Option B MVP):**
- Phase 1 — Roles + project visibility (this tracker)
- Phase 3 — Auto-execute on `TODO → IN_PROGRESS` via Django signal + existing `ExecutionStrategy`
- **Deferred:** Phase 2 (spec → tasks in browser), Phase 4 (`odin watch` daemon + new MCP tool)

User drives the deferred flows via existing CLI until they're built.

---

## Data Model Deltas

### `User.role` — add `PROJECT_MANAGER`

```python
class UserRole(models.TextChoices):
    HUMAN = "HUMAN"
    AGENT = "AGENT"
    ADMIN = "ADMIN"
    PROJECT_MANAGER = "PROJECT_MANAGER"   # NEW
```

`PROJECT_MANAGER` is a global capability flag — it says "this user is *eligible* to own boards." Actual ownership lives on `BoardMembership.board_role` so a single PM can own multiple boards independently.

### `Board.visibility` — new field

```python
class BoardVisibility(models.TextChoices):
    PRIVATE = "PRIVATE"   # only listed members can see
    TEAM    = "TEAM"      # any authenticated non-agent user can see

class Board(models.Model):
    ...
    visibility = models.CharField(
        max_length=20,
        choices=BoardVisibility.choices,
        default=BoardVisibility.PRIVATE,
    )
```

Admins are the **only** role that can change `visibility`. No `PUBLIC` option — EC2 deployment shouldn't expose boards anonymously.

### `BoardMembership.board_role` — new field

```python
class BoardRole(models.TextChoices):
    OWNER  = "OWNER"    # = project manager for this board
    MEMBER = "MEMBER"   # = developer
    VIEWER = "VIEWER"   # read-only

class BoardMembership(models.Model):
    ...
    board_role = models.CharField(
        max_length=20,
        choices=BoardRole.choices,
        default=BoardRole.MEMBER,
    )
```

Existing rows get `MEMBER` via migration default.

---

## Permission Matrix

| Action | Admin | Board OWNER (PM) | Board MEMBER (dev) | Board VIEWER | Non-member |
|---|---|---|---|---|---|
| List own boards | all | yes | yes | yes | TEAM-visibility only |
| Create board | yes | no | no | no | no |
| Set board `visibility` | yes | no | no | no | no |
| Add/remove members | yes | yes (own board) | no | no | no |
| Change `board_role` of others | yes | yes (own board) | no | no | no |
| Create/edit spec | yes | yes | yes | no | no |
| Create/edit task | yes | yes | yes | no | no |
| Assign task | yes | yes | yes | no | no |
| Change task `status` | yes | yes | yes | no | no |
| Delete task | yes | yes | no | no | no |
| Delete board | yes | no | no | no | no |

**Rule:** non-admin promotion to `PROJECT_MANAGER` role is admin-only. PMs cannot grant themselves OWNER on boards they don't own — only admins or existing OWNERs can grant OWNER.

---

## API Contract Changes

### Modified endpoints

- `GET /boards/` — filter to boards the requesting user can see (admin = all; others = TEAM + own memberships)
- `POST /boards/` — admin-only (returns 403 otherwise)
- `PATCH /boards/:id/` — admin-only for `visibility`; OWNER allowed for `name`/`description`/`working_dir`
- `DELETE /boards/:id/` — admin-only
- `POST /boards/:id/members/` — admin or OWNER. Body: `{user_id, board_role}`. Returns 403 if PM tries to add OWNER without being admin.
- `DELETE /boards/:id/members/:user_id/` — admin or OWNER. OWNER cannot demote themselves if they're the last OWNER.
- `PATCH /boards/:id/members/:user_id/` — admin or OWNER. Body: `{board_role}`.
- All `/tasks/*` and `/specs/*` endpoints — gate by `IsBoardMember` (member or above on the relevant board).

### Response additions

- `Board` serializer now includes `visibility` + `current_user_board_role` (computed, null for non-members).
- `BoardMembership` serializer includes `board_role`.

---

## Auto-Execution (Phase 3)

### Trigger point

New signal in `tasks/signals.py`:

```python
@receiver(post_save, sender="tasks.TaskHistory")
def auto_trigger_on_in_progress(instance, created, **kwargs):
    if not created or instance.field_name != "status":
        return
    if (instance.new_value or "").upper() != "IN_PROGRESS":
        return
    # Skip if the change came from odin itself (avoid loops)
    if "@odin.agent" in (instance.changed_by or ""):
        return
    from .execution import get_strategy
    strategy = get_strategy()
    if strategy is None:
        return  # ODIN_EXECUTION_STRATEGY not configured — no-op
    task = Task.objects.get(id=instance.task_id)
    strategy.trigger(task)
```

This **adds a fallback path** — explicit `strategy.trigger(task)` calls in `views.py` (lines 1357, 2010) still work; they're just no longer the only way. Centralizing in the signal means any future path that creates a TaskHistory row for `status → IN_PROGRESS` (manual API call, admin shell, management command, future endpoints) auto-fires.

### Guarding against double-fire

The existing view code (lines 1357, 2013) calls `strategy.trigger(task)` *before* writing TaskHistory. The signal fires *after*. Risk: two triggers per status change.

**Fix:** add an idempotency mark to `task.metadata`:

```python
def auto_trigger_on_in_progress(instance, ...):
    ...
    task = Task.objects.get(id=instance.task_id)
    if task.metadata.get("execution_triggered_for_history_id") == instance.id:
        return
    last_trigger_history_id = task.metadata.get("execution_triggered_for_history_id")
    if last_trigger_history_id and last_trigger_history_id >= instance.id:
        return
    task.metadata["execution_triggered_for_history_id"] = instance.id
    task.save(update_fields=["metadata"])
    strategy.trigger(task)
```

Then update existing `views.py` callsites to set the same metadata key when they trigger explicitly. This makes the signal a safety net rather than a duplicator.

Alternative considered: remove the explicit view triggers and rely only on the signal. Rejected for MVP — it widens the blast radius (need to retest every view path). The metadata guard is small and reversible.

---

## Scenario Matrix (test cases)

### Permissions — `test_permissions.py`

| # | Setup | Action | Expected |
|---|---|---|---|
| P1 | admin user | `GET /boards/` | sees all boards regardless of visibility |
| P2 | dev user, member of board A only | `GET /boards/` | sees A + any TEAM-visibility boards |
| P3 | dev user, non-member, board is PRIVATE | `GET /boards/:id/` | 404 |
| P4 | dev user, non-member, board is TEAM | `GET /boards/:id/` | 200 |
| P5 | dev user | `POST /boards/` | 403 |
| P6 | admin | `POST /boards/` | 201 |
| P7 | PM, OWNER on A | `PATCH /boards/A/ visibility=TEAM` | 403 (admin-only field) |
| P8 | PM, OWNER on A | `PATCH /boards/A/ name="..."` | 200 |
| P9 | PM, OWNER on A | `POST /boards/A/members/ {user_id, board_role=MEMBER}` | 201 |
| P10 | PM, OWNER on A | `POST /boards/A/members/ {user_id, board_role=OWNER}` | 403 (only admin grants OWNER) |
| P11 | PM, OWNER on A, A has 1 OWNER | `DELETE /boards/A/members/<self>/` | 409 (last OWNER guard) |
| P12 | dev MEMBER on A | `POST /tasks/ {board: A, ...}` | 201 |
| P13 | dev VIEWER on A | `POST /tasks/ {board: A, ...}` | 403 |
| P14 | dev non-member, A is TEAM | `POST /tasks/ {board: A, ...}` | 403 (TEAM = read, not write) |
| P15 | dev MEMBER on A | `DELETE /tasks/:id/` (task in A) | 403 (delete is OWNER+) |
| P16 | PM OWNER on A | `DELETE /tasks/:id/` (task in A) | 204 |
| P17 | admin | `PATCH /users/:id/ role=PROJECT_MANAGER` | 200 |
| P18 | PM | `PATCH /users/:id/ role=PROJECT_MANAGER` | 403 |

### Auto-exec signal — `test_auto_exec_signal.py`

| # | Setup | Action | Expected |
|---|---|---|---|
| S1 | task in TODO, `ODIN_EXECUTION_STRATEGY=local` | manually create TaskHistory(status, TODO→IN_PROGRESS, changed_by=human@x) | `strategy.trigger(task)` called exactly once |
| S2 | task in TODO, `ODIN_EXECUTION_STRATEGY=` (empty) | same | `trigger` not called (no strategy) |
| S3 | task in TODO, view triggered → metadata set → signal fires | signal sees metadata mark | `trigger` not called second time |
| S4 | task already IN_PROGRESS, history row for `priority` change | save | `trigger` not called |
| S5 | task moves DONE→IN_PROGRESS (rerun), no metadata mark | save | `trigger` called |
| S6 | history row `changed_by=claude@odin.agent`, status→IN_PROGRESS | save | `trigger` not called (skip agent-initiated) |
| S7 | strategy raises in trigger() | save | history row still created, error logged, no 500 |

### Frontend smoke (manual / vitest where applicable)

- F1: admin sees "Visibility" dropdown on board settings; dev does not
- F2: PM sees "Add Member" + role dropdown; dev does not
- F3: dev sees TODO→IN_PROGRESS button; viewer sees status as read-only
- F4: when task → IN_PROGRESS, sidebar shows "Execution triggered" toast + status pill updates

---

## Wave Plan

| Wave | Type | Subagents | Depends on |
|---|---|---|---|
| 0 | design freeze (this file) | main | — |
| 1 | parallel test writers | 3 sonnet | wave 0 |
| Gate | run tests, confirm failures | main | wave 1 |
| 2a | parallel impl: models + permissions module + signal | 3 sonnet | gate |
| 2b | parallel impl: views permission wiring + view callsite metadata guard + frontend perms UI | 3 sonnet | 2a |
| Gate | all tests pass | main | 2b |
| 3 | live verify (start backend, frontend, redis, click through admin/PM/dev) | main | gate |

Wave 1 subagent split:
- **W1-A:** `tests/test_permissions.py` (P1–P18) — receives the matrix above + existing test setup patterns from `tests/test_crud.py`; no impl details
- **W1-B:** `tests/test_auto_exec_signal.py` (S1–S7) — receives the matrix + existing signal test patterns; no impl details
- **W1-C:** frontend vitest stubs in `taskit-frontend/src/components/*.test.tsx` for F1–F4 — receives behavioral spec only

---

## Open Questions / Risks

1. **Existing data migration:** `BoardMembership` rows already exist → all become `MEMBER`. Need a follow-up admin action to promote initial OWNERs. → handled via mgmt command `python manage.py promote_owner --board <id> --email <addr>`.
2. **AUTH_ENABLED=False** dev mode — permissions currently bypass everything. Need to ensure new permission classes also respect this flag for local dev.
3. **Agent users (`@odin.agent`)** — should not be subject to board membership checks since they act via MCP token. Agent identity flows through `created_by`/`changed_by` strings, not the request user. → MCP token auth path stays as-is, only human auth path runs the permission classes.
4. **The signal-based auto-trigger** assumes `get_strategy()` is fast (just an `importlib` lookup) — it is. But `strategy.trigger()` itself may block briefly for `LocalOdinStrategy` (Popen). Acceptable for MVP; CeleryDAGStrategy is non-blocking.

---

## Done When

- All P*/S* tests pass against SQLite test DB
- Manual run on local dev: admin creates board → sets TEAM visibility → PM is promoted → PM adds dev as MEMBER → dev creates task → moves to IN_PROGRESS → odin auto-fires (verified via `tail logs/taskit.log`)
- README updated with new roles and the EC2 deployment note "PROJECT_MANAGER must be promoted via admin"
- No lint regressions in `taskit-frontend` (`npm run lint`)
- No new permission bypass paths (verified by grepping `views.py` for unguarded board/task access)

/**
 * F4 — "Execution triggered" indicator appears when a task transitions to IN_PROGRESS.
 *
 * SPEC: When a task's status changes from TODO (or any non-executing state) to
 * IN_PROGRESS via the status select in TaskDetailModal, the auto-execution signal
 * fires on the backend. The frontend indicates this with:
 *
 *   1. A status pill / badge with text matching /execution triggered/i
 *      OR a toast notification with the same text (data-testid="execution-toast").
 *   2. The task status in the sidebar updates to reflect IN_PROGRESS.
 *
 * Implementation note for Wave 2:
 *   After calling `onUpdateTask({ status: 'IN_PROGRESS' })`, the component
 *   should either:
 *     (a) show a transient toast (useToast) with title/description matching
 *         /execution triggered/i, OR
 *     (b) render a persistent inline badge data-testid="execution-triggered-pill"
 *         visible while the task is in IN_PROGRESS and the metadata key
 *         `execution_triggered_for_history_id` is set.
 *
 *   The tests check BOTH patterns so either implementation passes.
 *   The "toast" approach is simpler and sufficient for MVP.
 *
 * The toast mock captures calls so we can assert on its arguments.
 *
 * All tests MUST FAIL before implementation:
 *   - No execution-triggered indicator exists in TaskDetailModal today.
 *   - The toast mock will NOT be called with /execution triggered/ text.
 */

import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { TaskDetailModal } from './TaskDetailModal'
import type { Task } from '../types'
import { MemoryRouter } from 'react-router-dom'

// ── Captured mocks (need references to assert on) ────────────────────────────

const mockToast = vi.fn()
const mockUpdateTask = vi.fn()

vi.mock('../contexts/ServiceContext', () => ({
  useService: () => ({
    fetchReflections: vi.fn().mockResolvedValue([]),
    postComment: vi.fn(),
    updateTask: mockUpdateTask,
    fetchLabels: vi.fn().mockResolvedValue([]),
    createLabel: vi.fn(),
    fetchMembersPage: vi.fn().mockResolvedValue({ results: [], count: 0 }),
  }),
}))

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({
    user: { id: 'u1', email: 'dev@example.com', displayName: 'Dev', isAdmin: false },
    loading: false,
    authEnabled: true,
    login: vi.fn(),
    logout: vi.fn(),
    changePassword: vi.fn(),
    getIdToken: vi.fn(),
  }),
}))

vi.mock('@/hooks/use-toast', () => ({
  useToast: () => ({ toast: mockToast }),
}))

// ── Fixtures ─────────────────────────────────────────────────────────────────

function makeTask(overrides: Partial<Task> = {}): Task {
  return {
    id: 't1',
    name: 'Deploy to staging',
    idShort: 1,
    shortLink: 't1',
    boardId: 'b1',
    boardName: 'Test Board',
    currentStatus: 'TODO',
    assignees: [],
    assigneeIds: [],
    createdAt: new Date().toISOString(),
    createdBy: 'dev@example.com',
    mutations: [],
    comments: [],
    timeInStatuses: {},
    totalLifespanMs: 0,
    workTimeMs: 0,
    executingTimeMs: 0,
    metadata: {},
    ...overrides,
  }
}

const AVAILABLE_STATUSES = ['TODO', 'IN_PROGRESS', 'DONE', 'BLOCKED']

function renderModal(task: Task) {
  const noop = () => {}
  return render(
    <MemoryRouter>
      <TaskDetailModal
        task={task}
        onClose={noop}
        allMembers={[]}
        onUpdateAssignees={noop}
        onUpdateTask={noop}
        availableStatuses={AVAILABLE_STATUSES}
        currentUserBoardRole="MEMBER"
      />
    </MemoryRouter>
  )
}

// ── Tests ─────────────────────────────────────────────────────────────────────

describe('TaskDetailModal — F4: execution triggered indicator', () => {
  beforeEach(() => {
    mockToast.mockClear()
    mockUpdateTask.mockClear()
  })

  it('shows "Execution triggered" toast when status is changed to IN_PROGRESS', async () => {
    renderModal(makeTask({ currentStatus: 'TODO' }))

    // Click the status badge to open the select
    const badge = screen.getByTestId('status-badge')
    fireEvent.click(badge)

    // Select IN_PROGRESS
    const inProgressOption = screen.getByRole('option', { name: 'IN_PROGRESS' })
    fireEvent.click(inProgressOption)

    // SPEC: a toast with title or description matching /execution triggered/i
    // must be called after selecting IN_PROGRESS.
    await waitFor(() => {
      expect(mockToast).toHaveBeenCalledWith(
        expect.objectContaining({
          title: expect.stringMatching(/execution triggered/i),
        })
      )
    })
  })

  it('does NOT show execution triggered toast when status changes to DONE (non-triggering)', async () => {
    renderModal(makeTask({ currentStatus: 'IN_PROGRESS' }))

    const badge = screen.getByTestId('status-badge')
    fireEvent.click(badge)

    const doneOption = screen.getByRole('option', { name: 'DONE' })
    fireEvent.click(doneOption)

    await waitFor(() => {
      // Give a tick for any async side-effects
    })

    const toastCalls = mockToast.mock.calls
    const hasExecutionToast = toastCalls.some(([args]) =>
      typeof args?.title === 'string' && /execution triggered/i.test(args.title)
    )
    expect(hasExecutionToast).toBe(false)
  })

  it('renders an inline execution-triggered pill when task metadata marks it triggered', () => {
    // SPEC: if the task already has execution_triggered_for_history_id in metadata,
    // show a persistent inline badge (alternative to toast — both are acceptable).
    // This handles the page-refresh case where the task is already IN_PROGRESS+triggered.
    const task = makeTask({
      currentStatus: 'IN_PROGRESS',
      metadata: { execution_triggered_for_history_id: 42 },
    })
    renderModal(task)

    // SPEC: data-testid="execution-triggered-pill" or text matching /execution triggered/i
    // must be visible in the sidebar.
    expect(
      screen.getByTestId('execution-triggered-pill')
    ).toBeInTheDocument()
  })

  it('does NOT show the pill when task is IN_PROGRESS but was not auto-triggered', () => {
    const task = makeTask({
      currentStatus: 'IN_PROGRESS',
      metadata: {},  // no execution_triggered_for_history_id
    })
    renderModal(task)

    expect(
      screen.queryByTestId('execution-triggered-pill')
    ).not.toBeInTheDocument()
  })
})

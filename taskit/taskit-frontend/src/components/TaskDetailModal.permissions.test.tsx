/**
 * F3 — Status control is editable for dev (MEMBER), read-only for VIEWER.
 *
 * SPEC: TaskDetailModal will accept a `currentUserBoardRole` prop
 * (type 'OWNER' | 'MEMBER' | 'VIEWER' | null).
 *
 * Rules:
 *   - OWNER / MEMBER / admin: the status Badge is a clickable affordance that
 *     opens an editable <Select>. The badge must NOT have aria-disabled="true"
 *     and must respond to click.
 *   - VIEWER: status is displayed as a plain read-only Badge. The badge should
 *     have aria-disabled="true" OR be wrapped in a container with
 *     data-testid="status-readonly", OR the Select/button must be absent.
 *
 * The test uses data-testid hooks that the implementation must provide:
 *   - data-testid="status-badge"   — the clickable status badge (editable mode)
 *   - data-testid="status-readonly" — the non-interactive status display (viewer mode)
 *
 * Alternatively the implementation may use aria-disabled on the badge element —
 * the test checks both patterns.
 *
 * All tests MUST FAIL before implementation:
 *   - TaskDetailModal does not yet accept or read currentUserBoardRole.
 *   - The status badge has no role-gating today.
 *
 * TEST FIX (2026-05-19): The "shows the IN_PROGRESS option" test used badge.click()
 * (native DOM click) which does not flush React 18 state updates synchronously.
 * React 18 batches state updates; only fireEvent.click() (which wraps in act())
 * ensures the re-render happens before the assertion. Fixed by importing fireEvent
 * and using fireEvent.click(badge) in the affected test.
 */

import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { TaskDetailModal } from './TaskDetailModal'
import type { Task } from '../types'
import { MemoryRouter } from 'react-router-dom'

// ── Module-level mocks ──────────────────────────────────────────────────────

vi.mock('../contexts/ServiceContext', () => ({
  useService: () => ({
    fetchReflections: vi.fn().mockResolvedValue([]),
    postComment: vi.fn(),
    updateTask: vi.fn(),
    fetchLabels: vi.fn().mockResolvedValue([]),
    createLabel: vi.fn(),
    fetchMembersPage: vi.fn().mockResolvedValue({ results: [], count: 0 }),
  }),
}))

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({
    user: { id: 'u1', email: 'user@example.com', displayName: 'Dev User', isAdmin: false },
    loading: false,
    authEnabled: true,
    login: vi.fn(),
    logout: vi.fn(),
    changePassword: vi.fn(),
    getIdToken: vi.fn(),
  }),
}))

vi.mock('@/hooks/use-toast', () => ({
  useToast: () => ({ toast: vi.fn() }),
}))

// ── Fixtures ─────────────────────────────────────────────────────────────────

function makeTask(overrides: Partial<Task> = {}): Task {
  return {
    id: 't1',
    name: 'Implement login',
    idShort: 1,
    shortLink: 't1',
    boardId: 'b1',
    boardName: 'Test Board',
    currentStatus: 'TODO',
    assignees: [],
    assigneeIds: [],
    createdAt: new Date().toISOString(),
    createdBy: 'alice@example.com',
    mutations: [],
    comments: [],
    timeInStatuses: {},
    totalLifespanMs: 0,
    workTimeMs: 0,
    executingTimeMs: 0,
    ...overrides,
  }
}

const AVAILABLE_STATUSES = ['TODO', 'IN_PROGRESS', 'DONE', 'BLOCKED']

function renderModal(
  task: Task,
  boardRole: 'OWNER' | 'MEMBER' | 'VIEWER' | null,
) {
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
        currentUserBoardRole={boardRole}
      />
    </MemoryRouter>
  )
}

// ── Tests ─────────────────────────────────────────────────────────────────────

describe('TaskDetailModal — F3: status control gated by board role', () => {
  describe('board MEMBER (developer)', () => {
    it('renders the status badge as a clickable / interactive element', () => {
      renderModal(makeTask({ currentStatus: 'TODO' }), 'MEMBER')

      // SPEC: The status badge must be present and NOT aria-disabled.
      // data-testid="status-badge" is the preferred selector; fall back to
      // querying by status text with a role assertion.
      const badge = screen.getByTestId('status-badge')
      expect(badge).toBeInTheDocument()
      expect(badge).not.toHaveAttribute('aria-disabled', 'true')
      expect(badge).not.toHaveAttribute('disabled')
    })

    it('shows the IN_PROGRESS option in the status select after badge click', () => {
      renderModal(makeTask({ currentStatus: 'TODO' }), 'MEMBER')

      // Use fireEvent.click (wraps in act()) so React 18 state updates flush before assertion.
      const badge = screen.getByTestId('status-badge')
      fireEvent.click(badge)

      // After clicking, a Select with IN_PROGRESS option should appear
      expect(screen.getByRole('option', { name: 'IN_PROGRESS' })).toBeInTheDocument()
    })
  })

  describe('board OWNER (project manager)', () => {
    it('renders the status badge as interactive for OWNER', () => {
      renderModal(makeTask({ currentStatus: 'TODO' }), 'OWNER')

      const badge = screen.getByTestId('status-badge')
      expect(badge).toBeInTheDocument()
      expect(badge).not.toHaveAttribute('aria-disabled', 'true')
    })
  })

  describe('board VIEWER (read-only)', () => {
    it('renders status as read-only — no interactive badge or Select', () => {
      renderModal(makeTask({ currentStatus: 'TODO' }), 'VIEWER')

      // SPEC: viewer must not see an editable status badge
      expect(screen.queryByTestId('status-badge')).not.toBeInTheDocument()

      // SPEC: a read-only status display must be shown instead
      expect(screen.getByTestId('status-readonly')).toBeInTheDocument()
    })

    it('does not open a status select when the status area is clicked', () => {
      renderModal(makeTask({ currentStatus: 'TODO' }), 'VIEWER')

      const readonlyStatus = screen.getByTestId('status-readonly')
      readonlyStatus.click()

      // No Select options should appear
      expect(screen.queryByRole('option', { name: 'IN_PROGRESS' })).not.toBeInTheDocument()
    })

    it('still displays the current status text', () => {
      renderModal(makeTask({ currentStatus: 'TODO' }), 'VIEWER')

      expect(screen.getByTestId('status-readonly')).toHaveTextContent(/TODO/i)
    })
  })
})

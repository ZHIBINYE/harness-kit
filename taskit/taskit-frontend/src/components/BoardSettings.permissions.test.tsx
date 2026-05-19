/**
 * F1 — Board visibility control is admin-only.
 *
 * SPEC: After implementation, ManageMembersModal (or a future BoardSettings
 * panel) will accept a `currentUserBoardRole` prop (type BoardRole | null)
 * and a `currentUserIsAdmin` boolean derived from AuthContext.
 * The "Visibility" dropdown (label text matches /visibility/i) must only render
 * when `currentUserIsAdmin === true`.
 *
 * Board type will gain a `visibility` field: 'PRIVATE' | 'TEAM'.
 * The Board serializer also returns `currentUserBoardRole`:
 *   'OWNER' | 'MEMBER' | 'VIEWER' | null.
 *
 * These tests target ManageMembersModal because that's the existing modal for
 * board-level settings. If a dedicated BoardSettings component is extracted
 * during implementation, move these tests there.
 *
 * TEST FIX (2026-05-19): The original test called vi.mock() inside it() blocks,
 * which Vitest hoists to file-top, causing all three hoisted calls to the same
 * module path to collapse — the last one (isAdmin: false) won for every test.
 * Fixed by using a module-level mock with a mutable `mockIsAdmin` variable,
 * reset in beforeEach, following the same pattern recommended by the Vitest docs.
 */

import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import { ManageMembersModal } from './ManageMembersModal'
import type { Board } from '../types'

// ── Module-level mocks ──────────────────────────────────────────────────────

vi.mock('../contexts/ServiceContext', () => ({
  useService: () => ({
    fetchBoardAgents: vi.fn().mockResolvedValue([]),
    toggleBoardAgent: vi.fn(),
    toggleBoardModel: vi.fn(),
    addBoardMembers: vi.fn(),
    removeBoardMembers: vi.fn(),
    createUser: vi.fn(),
  }),
}))

vi.mock('@/hooks/use-toast', () => ({
  useToast: () => ({ toast: vi.fn() }),
}))

// Mutable flag so each test can set the admin state before rendering.
let mockIsAdmin = false

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({
    user: { id: 'u1', email: 'user@example.com', displayName: 'User', isAdmin: mockIsAdmin },
    loading: false,
    authEnabled: true,
    login: vi.fn(),
    logout: vi.fn(),
    changePassword: vi.fn(),
    getIdToken: vi.fn(),
  }),
}))

// ── Fixtures ────────────────────────────────────────────────────────────────

function makeBoard(overrides: Partial<Board> = {}): Board {
  return {
    id: 'b1',
    name: 'Test Board',
    memberIds: ['u1'],
    tasks: [],
    members: [],
    lists: [],
    totalActions: 0,
    createdAt: new Date().toISOString(),
    visibility: 'PRIVATE',
    currentUserBoardRole: null,
    ...overrides,
  }
}

// ── Tests ────────────────────────────────────────────────────────────────────

describe('ManageMembersModal — F1: visibility control is admin-only', () => {
  const noop = () => {}

  beforeEach(() => {
    mockIsAdmin = false
  })

  it('renders a Visibility dropdown when the current user is an admin', () => {
    // Admin user: isAdmin=true on AuthContext
    mockIsAdmin = true

    const board = makeBoard()
    render(
      <ManageMembersModal
        board={board}
        members={[]}
        onClose={noop}
        onDataChange={noop}
      />
    )

    // SPEC: A labelled control with accessible name matching /visibility/i must exist
    // for admins. At minimum a <select>, <button>, or element with role="combobox"
    // labelled "Visibility" should appear.
    expect(
      screen.getByLabelText(/visibility/i)
    ).toBeInTheDocument()
  })

  it('does NOT render a Visibility dropdown for a non-admin board MEMBER', () => {
    mockIsAdmin = false

    const board = makeBoard({
      currentUserBoardRole: 'MEMBER',
    })
    render(
      <ManageMembersModal
        board={board}
        members={[]}
        onClose={noop}
        onDataChange={noop}
      />
    )

    expect(
      screen.queryByLabelText(/visibility/i)
    ).not.toBeInTheDocument()
  })

  it('does NOT render a Visibility dropdown for a board OWNER (PM) who is not admin', () => {
    mockIsAdmin = false

    const board = makeBoard({
      currentUserBoardRole: 'OWNER',
    })
    render(
      <ManageMembersModal
        board={board}
        members={[]}
        onClose={noop}
        onDataChange={noop}
      />
    )

    expect(
      screen.queryByLabelText(/visibility/i)
    ).not.toBeInTheDocument()
  })
})

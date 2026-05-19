/**
 * F2 — Add Member controls are gated by board role.
 *
 * SPEC: ManageMembersModal will accept `currentUserBoardRole` (read from the
 * board object: board.currentUserBoardRole — type 'OWNER'|'MEMBER'|'VIEWER'|null)
 * and will consult AuthContext.user.isAdmin.
 *
 * Visibility rules:
 *   - "Add member" button (and user-search/checklist section): visible for
 *     admin OR board OWNER; hidden for MEMBER/VIEWER.
 *   - Board-role dropdown per-row (to set a member's role): visible for
 *     admin OR board OWNER; hidden for MEMBER/VIEWER.
 *   - "Create new member" button: same gate — admin or OWNER only.
 *
 * TEST FIX (2026-05-19): The original test mixed vi.doMock + vi.resetModules()
 * with render() calls that used the already-cached ManageMembersModal module.
 * Because ManageMembersModal's useAuth reference is bound at import time, calling
 * vi.doMock after the module is cached has no effect unless the component is also
 * re-imported after resetModules(). Fixed by using a module-level mock with a
 * mutable `mockIsAdmin` variable (same pattern as BoardSettings.permissions.test.tsx).
 */

import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import { ManageMembersModal } from './ManageMembersModal'
import type { Board, Member } from '../types'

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

// Mutable flag — set before each render to control admin state.
let mockIsAdmin = false

vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({
    user: {
      id: 'u1',
      email: 'user@example.com',
      displayName: 'User',
      isAdmin: mockIsAdmin,
    },
    loading: false,
    authEnabled: true,
    login: vi.fn(),
    logout: vi.fn(),
    changePassword: vi.fn(),
    getIdToken: vi.fn(),
  }),
}))

// ── Helpers ─────────────────────────────────────────────────────────────────

function makeHumanMember(overrides: Partial<Member> = {}): Member {
  return {
    id: 'm1',
    fullName: 'Alice Dev',
    username: 'alice',
    initials: 'AD',
    avatarUrl: null,
    color: '#3b82f6',
    email: 'alice@example.com',
    role: 'HUMAN',
    taskCount: 0,
    totalTimeSpentMs: 0,
    availableModels: [],
    ...overrides,
  }
}

function makeBoard(boardRoleOverride: string | null, extra: Partial<Board> = {}): Board {
  const alice = makeHumanMember()
  return {
    id: 'b1',
    name: 'Test Board',
    memberIds: [alice.id],
    tasks: [],
    members: [alice],
    lists: [],
    totalActions: 0,
    createdAt: new Date().toISOString(),
    currentUserBoardRole: boardRoleOverride as Board['currentUserBoardRole'],
    ...extra,
  }
}

// ── Tests ────────────────────────────────────────────────────────────────────

describe('ManageMembersModal — F2: add-member UI gated by role', () => {
  const noop = () => {}

  beforeEach(() => {
    mockIsAdmin = false
  })

  describe('board OWNER (project manager)', () => {
    it('sees "Add member" button / section', () => {
      // OWNER is not admin
      mockIsAdmin = false

      const board = makeBoard('OWNER')
      render(
        <ManageMembersModal
          board={board}
          members={[makeHumanMember({ id: 'u-new', email: 'new@example.com', fullName: 'New User' })]}
          onClose={noop}
          onDataChange={noop}
        />
      )

      // SPEC: at least one of: a button labelled "Add member(s)", or
      // the "Create new member" button, or a user checklist for adding.
      expect(
        screen.getByRole('button', { name: /create new member/i })
      ).toBeInTheDocument()
    })

    it('sees a role dropdown on existing members', () => {
      mockIsAdmin = false
      const board = makeBoard('OWNER')
      render(
        <ManageMembersModal
          board={board}
          members={[]}
          onClose={noop}
          onDataChange={noop}
        />
      )

      // SPEC: each member row has a role selector
      // The selector's accessible name/label should match /role/i
      // OR appear as a <select> with values OWNER, MEMBER, VIEWER.
      expect(
        screen.getByRole('combobox', { name: /board role/i })
      ).toBeInTheDocument()
    })
  })

  describe('board MEMBER (developer)', () => {
    it('does NOT see "Create new member" button', () => {
      mockIsAdmin = false
      const board = makeBoard('MEMBER')
      render(
        <ManageMembersModal
          board={board}
          members={[makeHumanMember({ id: 'u-new', email: 'new@example.com', fullName: 'New User' })]}
          onClose={noop}
          onDataChange={noop}
        />
      )

      expect(
        screen.queryByRole('button', { name: /create new member/i })
      ).not.toBeInTheDocument()
    })

    it('does NOT see the "Add existing users" section', () => {
      mockIsAdmin = false
      const board = makeBoard('MEMBER')
      render(
        <ManageMembersModal
          board={board}
          members={[makeHumanMember({ id: 'u-new', email: 'new@example.com', fullName: 'New User' })]}
          onClose={noop}
          onDataChange={noop}
        />
      )

      // The "Add existing users" heading text should be absent
      expect(
        screen.queryByText(/add existing users/i)
      ).not.toBeInTheDocument()
    })

    it('does NOT see a role dropdown on existing members', () => {
      mockIsAdmin = false
      const board = makeBoard('MEMBER')
      render(
        <ManageMembersModal
          board={board}
          members={[]}
          onClose={noop}
          onDataChange={noop}
        />
      )

      expect(
        screen.queryByRole('combobox', { name: /board role/i })
      ).not.toBeInTheDocument()
    })
  })

  describe('board VIEWER (read-only)', () => {
    it('does NOT see any member-mutation controls', () => {
      mockIsAdmin = false
      const board = makeBoard('VIEWER')
      render(
        <ManageMembersModal
          board={board}
          members={[makeHumanMember({ id: 'u-new', email: 'new@example.com', fullName: 'New User' })]}
          onClose={noop}
          onDataChange={noop}
        />
      )

      expect(screen.queryByRole('button', { name: /create new member/i })).not.toBeInTheDocument()
      expect(screen.queryByText(/add existing users/i)).not.toBeInTheDocument()
    })
  })

  describe('admin user', () => {
    it('always sees "Create new member" regardless of board role', () => {
      mockIsAdmin = true
      // Admin may have no explicit board role
      const board = makeBoard(null)
      render(
        <ManageMembersModal
          board={board}
          members={[makeHumanMember({ id: 'u-new', email: 'new@example.com', fullName: 'New User' })]}
          onClose={noop}
          onDataChange={noop}
        />
      )

      expect(
        screen.getByRole('button', { name: /create new member/i })
      ).toBeInTheDocument()
    })
  })
})

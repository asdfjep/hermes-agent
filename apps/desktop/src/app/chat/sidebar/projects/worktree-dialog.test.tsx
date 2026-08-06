import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { HermesGitBranch } from '@/global'
import type * as ProjectsStore from '@/store/projects'
import { $projectTree, $worktreeDialog, listRepoBranches } from '@/store/projects'

import { WorktreeDialog } from './worktree-dialog'

vi.mock('@/i18n', () => ({
  useI18n: () => ({
    t: {
      common: { cancel: 'Cancel' },
      sidebar: {
        projects: {
          branchCreateWorktree: 'Create worktree',
          branchOpenExisting: 'Open existing worktree',
          branchPlaceholder: 'Branch name',
          branchSwitchHome: 'Switch primary checkout',
          branchTrackRemote: 'Track remote branch',
          branchesLoading: 'Loading branches',
          convertBranchDesc: 'Choose an existing branch',
          convertBranchInstead: 'Convert a branch instead',
          convertBranchPlaceholder: 'Find a branch',
          convertBranchTitle: 'Convert branch',
          newWorktreeDesc: 'Create a worktree',
          newWorktreeTitle: 'New worktree',
          noBranches: 'No branches',
          startWork: 'Start work',
          startWorkFailed: 'Could not start worktree',
          worktreeProjectLabel: 'Project',
          worktreeProjectNone: 'No project',
          worktreeProjectPlaceholder: 'Find a project'
        }
      }
    }
  })
}))

// Keep the real store atoms ($worktreeDialog drives the dialog) and stub only
// the Git operations.
vi.mock('@/store/projects', async importOriginal => {
  const actual = await importOriginal<typeof ProjectsStore>()

  return {
    ...actual,
    listRepoBranches: vi.fn(),
    startWorkInRepo: vi.fn(),
    switchBranchInRepo: vi.fn()
  }
})

vi.mock('./base-branch-picker', () => ({
  BaseBranchPicker: ({ value }: { value: string }) => <output data-testid="base-branch">{value}</output>
}))

beforeEach(() => {
  vi.stubGlobal(
    'ResizeObserver',
    class {
      disconnect() {}
      observe() {}
      unobserve() {}
    }
  )
  $worktreeDialog.set(null)
  $projectTree.set([])
})

afterEach(() => {
  cleanup()
  $worktreeDialog.set(null)
  $projectTree.set([])
  vi.clearAllMocks()
  vi.unstubAllGlobals()
})

describe('WorktreeDialog', () => {
  it('drops a late branch list after the dialog is retargeted to a new repository', async () => {
    let resolveBranchesA: (branches: HermesGitBranch[]) => void = () => undefined
    let resolveBranchesB: (branches: HermesGitBranch[]) => void = () => undefined

    const branchesA = new Promise<HermesGitBranch[]>(resolve => {
      resolveBranchesA = resolve
    })

    const branchesB = new Promise<HermesGitBranch[]>(resolve => {
      resolveBranchesB = resolve
    })

    vi.mocked(listRepoBranches).mockReturnValueOnce(branchesA).mockReturnValueOnce(branchesB)

    render(<WorktreeDialog />)

    act(() => {
      $worktreeDialog.set({ repoPath: '/repo-a' })
    })
    fireEvent.click(screen.getByRole('button', { name: 'Convert a branch instead' }))
    expect(listRepoBranches).toHaveBeenCalledWith('/repo-a')

    // Retarget while /repo-a's branch list is still in flight: the request
    // belongs to the old context and must never paint into the new one.
    act(() => {
      $worktreeDialog.set({ repoPath: '/repo-b' })
    })
    fireEvent.click(screen.getByRole('button', { name: 'Convert a branch instead' }))
    expect(listRepoBranches).toHaveBeenLastCalledWith('/repo-b')

    resolveBranchesA([{ checkedOut: false, isDefault: false, isRemote: false, name: 'feature/a', worktreePath: null }])

    await waitFor(() => expect(screen.queryByText('feature/a')).toBeNull())

    resolveBranchesB([{ checkedOut: false, isDefault: false, isRemote: false, name: 'feature/b', worktreePath: null }])

    await screen.findByText('feature/b')
  })
})

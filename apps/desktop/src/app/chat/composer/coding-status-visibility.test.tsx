import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { $newWorktreeRequest, requestNewWorktree } from '@/store/projects'

import { CodingStatusVisibility, shouldShowCodingStatus } from './coding-status-visibility'
import { WorktreeRequestController } from './worktree-request-controller'

const originalHermesDesktop = window.hermesDesktop

afterEach(() => {
  cleanup()
  window.hermesDesktop = originalHermesDesktop
})

beforeEach(() => {
  $newWorktreeRequest.set(0)
  window.hermesDesktop = {
    git: {
      baseBranchList: async () => [{ isDefault: true, isRemote: false, name: 'main' }]
    }
  } as unknown as Window['hermesDesktop']
})

describe('shouldShowCodingStatus', () => {
  it('keeps the row visible when config is unavailable or unset', () => {
    expect(shouldShowCodingStatus(undefined)).toBe(true)
    expect(shouldShowCodingStatus({})).toBe(true)
    expect(shouldShowCodingStatus({ display: {} })).toBe(true)
  })

  it('hides the row only when the setting is explicitly false', () => {
    expect(shouldShowCodingStatus({ display: { show_coding_status: false } })).toBe(false)
    expect(shouldShowCodingStatus({ display: { show_coding_status: true } })).toBe(true)
  })
})

describe('CodingStatusVisibility', () => {
  it('does not mount its row when the setting is explicitly off', () => {
    render(
      <CodingStatusVisibility config={{ display: { show_coding_status: false } }}>
        <div data-testid="coding-status-row" />
      </CodingStatusVisibility>
    )

    expect(screen.queryByTestId('coding-status-row')).toBeNull()
  })

  it('mounts its row by default and when explicitly on', () => {
    const { rerender } = render(
      <CodingStatusVisibility config={undefined}>
        <div data-testid="coding-status-row" />
      </CodingStatusVisibility>
    )

    expect(screen.getByTestId('coding-status-row')).not.toBeNull()

    rerender(
      <CodingStatusVisibility config={{ display: { show_coding_status: true } }}>
        <div data-testid="coding-status-row" />
      </CodingStatusVisibility>
    )

    expect(screen.getByTestId('coding-status-row')).not.toBeNull()
  })
})

describe('WorktreeRequestController', () => {
  it('keeps workspace.newWorktree reachable while the status row is hidden', async () => {
    const props = {
      config: { display: { show_coding_status: false } },
      onOpenWorktree: () => {},
      repoPath: '/repo'
    }

    const { rerender } = render(<WorktreeRequestController {...props} />)

    await act(async () => {
      requestNewWorktree()
      await Promise.resolve()
    })

    expect(await screen.findByRole('dialog')).not.toBeNull()
    expect(screen.getAllByRole('dialog')).toHaveLength(1)

    rerender(<WorktreeRequestController {...props} config={{ display: { show_coding_status: true } }} />)

    expect(screen.getAllByRole('dialog')).toHaveLength(1)
  })
})

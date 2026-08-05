import { useStore } from '@nanostores/react'
import { memo, useCallback, useEffect, useRef, useState } from 'react'

import { WorktreeDialog } from '@/app/chat/sidebar/projects/worktree-dialog'
import { registerRepoStatusCwd } from '@/store/coding-status'
import { $newWorktreeRequest } from '@/store/projects'
import type { HermesConfigRecord } from '@/types/hermes'

import { CodingStatusVisibility } from './coding-status-visibility'
import { CodingStatusRow, type CodingStatusRowProps } from './status-stack/coding-row'

interface WorktreeRequestControllerProps extends Omit<CodingStatusRowProps, 'onStartBranch'> {
  config: HermesConfigRecord | undefined
}

/**
 * Owns the worktree request listener and dialog independently of the optional
 * coding-status strip. Visibility changes must never disable the global
 * workspace.newWorktree action or remove this cwd from status refreshes.
 */
export const WorktreeRequestController = memo(function WorktreeRequestController({
  config,
  onBranchOff,
  onConvertBranch,
  onListBranches,
  onOpen,
  onOpenWorktree,
  onSwitchBranch,
  repoPath
}: WorktreeRequestControllerProps) {
  const resolvedRepoPath = repoPath?.trim() || undefined
  const [worktreeOpen, setWorktreeOpen] = useState(false)
  const [worktreeBase, setWorktreeBase] = useState<string | undefined>(undefined)
  const worktreeReq = useStore($newWorktreeRequest)
  const lastWorktreeReqRef = useRef(worktreeReq)

  // Keep every mounted composer surface in the refresh set even when its
  // visual status strip is hidden.
  useEffect(() => registerRepoStatusCwd(resolvedRepoPath), [resolvedRepoPath])

  // eslint-disable-next-line no-restricted-syntax -- legitimate non-atom ref write (see eslint rule comment)
  useEffect(() => {
    if (worktreeReq === lastWorktreeReqRef.current) {
      return
    }

    lastWorktreeReqRef.current = worktreeReq

    if (!resolvedRepoPath || !onOpenWorktree) {
      return
    }

    setWorktreeBase(undefined)
    setWorktreeOpen(true)
  }, [onOpenWorktree, resolvedRepoPath, worktreeReq])

  const startBranch = useCallback((base?: string) => {
    setWorktreeBase(base)
    setTimeout(() => setWorktreeOpen(true), 0)
  }, [])

  return (
    <>
      <CodingStatusVisibility config={config}>
        <CodingStatusRow
          onBranchOff={onBranchOff}
          onConvertBranch={onConvertBranch}
          onListBranches={onListBranches}
          onOpen={onOpen}
          onOpenWorktree={onOpenWorktree}
          onStartBranch={startBranch}
          onSwitchBranch={onSwitchBranch}
          repoPath={repoPath}
        />
      </CodingStatusVisibility>

      {resolvedRepoPath && onOpenWorktree && (
        <WorktreeDialog
          initialBase={worktreeBase}
          onOpenChange={setWorktreeOpen}
          onStarted={onOpenWorktree}
          open={worktreeOpen}
          repoPath={resolvedRepoPath}
        />
      )}
    </>
  )
})

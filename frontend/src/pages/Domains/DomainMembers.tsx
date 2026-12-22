import { useState } from 'react'
import { useRemoveDomainMember, useUpdateDomainMember } from '../../hooks/useDomainMembers'
import type { DomainMember, DomainWithMembers } from '../../types'
import Badge from '../../components/ui/Badge'
import ConfirmDialog from '../../components/ui/ConfirmDialog'
import { Avatar } from '../../components/ui/Glyphs'
import { CloseIcon, UserPlusIcon } from '../../components/icons'
import AddMemberModal from './AddMemberModal'

const ROLES = {
  maintainer: { label: 'Maintainer', variant: 'yellow' },
  member: { label: 'Member', variant: 'green' },
} as const

/** Who belongs to a domain. Those who manage it add, change and remove members here. */
export default function DomainMembers({ domain, canManage }: { domain: DomainWithMembers; canManage: boolean }) {
  const [addOpen, setAddOpen] = useState(false)
  const [removing, setRemoving] = useState<DomainMember | null>(null)
  // One at a time: a second change would hide how the first one ended.
  const updateRole = useUpdateDomainMember(domain.id)
  const removeMember = useRemoveDomainMember(domain.id)

  function closeRemove() {
    setRemoving(null)
    removeMember.reset()
  }

  return (
    <div className="flex-1 min-h-0">
      <div className="flex items-center justify-between mb-2">
        <p className="text-[10px] font-semibold uppercase tracking-wider text-tx3">
          {`Members (${domain.members.length})`}
        </p>
        {canManage && (
          <button
            type="button"
            onClick={() => setAddOpen(true)}
            className="flex items-center gap-1 text-[10px] font-medium text-accent-fg hover:text-tx dark:text-accent-fg"
          >
            <UserPlusIcon size={11} />
            Add
          </button>
        )}
      </div>

      {domain.members.length === 0 ? (
        <p className="text-xs text-tx3">No members yet.</p>
      ) : (
        <ul className="space-y-2 overflow-y-auto max-h-48">
          {domain.members.map((m) => (
            <li key={m.user_id} className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 min-w-0">
                <Avatar name={m.username} size={20} />
                <span className="text-xs text-tx2 truncate">{m.username}</span>
              </div>
              <div className="flex items-center gap-1.5 shrink-0">
                {canManage ? (
                  <>
                    <select
                      aria-label={`Role of ${m.username}`}
                      value={m.role}
                      disabled={updateRole.isPending}
                      onChange={(e) =>
                        updateRole.mutate({ userId: m.user_id, role: e.target.value as DomainMember['role'] })
                      }
                      className="h-6 rounded-md border border-line bg-panel px-1 text-[11px] text-tx2 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent-fg disabled:opacity-50"
                    >
                      {Object.entries(ROLES).map(([role, { label }]) => (
                        <option key={role} value={role}>
                          {label}
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      onClick={() => setRemoving(m)}
                      className="text-tx3 hover:text-bad transition-colors text-xs leading-none"
                      aria-label={`Remove ${m.username}`}
                    >
                      <CloseIcon size={12} />
                    </button>
                  </>
                ) : (
                  <Badge variant={ROLES[m.role].variant} className="text-[9px]">
                    {ROLES[m.role].label}
                  </Badge>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {updateRole.error && (
        <p role="alert" className="mt-2 text-xs text-bad">
          {updateRole.error.message}
        </p>
      )}

      <AddMemberModal domain={domain} open={addOpen} onClose={() => setAddOpen(false)} />
      {removing && (
        <ConfirmDialog
          open
          title="Remove member"
          confirmLabel="Remove"
          busy={removeMember.isPending}
          error={removeMember.error?.message}
          onConfirm={() => removeMember.mutate(removing.user_id, { onSuccess: closeRemove })}
          onClose={closeRemove}
        >
          <p>
            <span className="font-medium text-tx">{removing.username}</span>
            {` will no longer be a member of ${domain.name}, nor read its products' tables through it.`}
            {' Access requests already approved for them stay.'}
          </p>
        </ConfirmDialog>
      )}
    </div>
  )
}

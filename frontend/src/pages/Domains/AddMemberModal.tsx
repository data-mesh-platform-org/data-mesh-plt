import { useState, useMemo } from 'react'
import { useUsers } from '../../hooks/useUsers'
import { useAddDomainMember } from '../../hooks/useDomainMembers'
import type { DomainWithMembers } from '../../types'
import Modal from '../../components/ui/Modal'
import Badge from '../../components/ui/Badge'
import Button from '../../components/ui/Button'
import { Input } from '../../components/ui/Input'

interface AddMemberModalProps {
  domain: DomainWithMembers
  open: boolean
  onClose: () => void
}

export default function AddMemberModal({ domain, open, onClose }: AddMemberModalProps) {
  const [search, setSearch] = useState('')
  const [selectedUserId, setSelectedUserId] = useState<string | null>(null)
  const [role, setRole] = useState<'member' | 'maintainer'>('member')

  const { data: users = [], isLoading: usersLoading, isError: usersError } = useUsers()
  const addMember = useAddDomainMember(domain.id)

  // The registered owner is offered too: owning a domain does not make them a
  // member, and only members read its tables.
  const filtered = useMemo(() => {
    const members = new Set(domain.members.map((m) => m.user_id))
    const needle = search.trim().toLowerCase()
    return users.filter(
      (u) => !members.has(u.id) && [u.username, u.email].some((text) => text.toLowerCase().includes(needle)),
    )
  }, [users, domain.members, search])
  const picked = filtered.find((u) => u.id === selectedUserId)

  function handleClose() {
    setSearch('')
    setSelectedUserId(null)
    setRole('member')
    addMember.reset()
    onClose()
  }

  function handleSubmit() {
    if (!picked) return
    // Closing resets the mutation, which drops this callback: an add cancelled
    // halfway never closes the dialog opened after it.
    addMember.mutate({ user_id: picked.id, role }, { onSuccess: handleClose })
  }

  return (
    <Modal open={open} onClose={handleClose} title="Add Member" size="sm">
      <div className="space-y-4">
        <Input
          label="Search users"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value)
            setSelectedUserId(null)
          }}
          placeholder="Type a name or an email…"
        />

        <div
          role="listbox"
          aria-label="Available users"
          className="max-h-40 overflow-y-auto border border-line rounded-lg divide-y divide-line"
        >
          {usersLoading ? (
            <p className="text-sm text-tx3 text-center py-6">Loading users…</p>
          ) : usersError ? (
            <p className="text-sm text-bad text-center py-6">Failed to load users.</p>
          ) : filtered.length === 0 ? (
            <p className="text-sm text-tx3 text-center py-6">No users found.</p>
          ) : (
            filtered.map((u) => (
              <button
                key={u.id}
                type="button"
                role="option"
                aria-selected={selectedUserId === u.id}
                onClick={() => setSelectedUserId(u.id)}
                className={`w-full text-left px-3 py-2.5 text-sm transition-colors ${
                  selectedUserId === u.id
                    ? 'bg-accent text-accent-ink'
                    : 'text-tx2 hover:bg-hover'
                }`}
              >
                <span className="flex items-center gap-2">
                  <span className="truncate">{u.username}</span>
                  {u.id === domain.owner_id && <Badge>Owner</Badge>}
                </span>
                <span className={`block truncate text-xs ${selectedUserId === u.id ? '' : 'text-tx3'}`}>{u.email}</span>
              </button>
            ))
          )}
        </div>

        <div>
          <p className="text-xs font-medium text-tx2 mb-1.5">Role</p>
          <div className="flex gap-2">
            {(['member', 'maintainer'] as const).map((r) => (
              <button
                key={r}
                type="button"
                aria-pressed={role === r}
                onClick={() => setRole(r)}
                className={`flex-1 py-2 rounded-lg text-xs font-medium border transition-colors ${
                  role === r
                    ? 'bg-accent text-accent-ink border-accent'
                    : 'border-line text-tx2 hover:bg-hover'
                }`}
              >
                {r.charAt(0).toUpperCase() + r.slice(1)}
              </button>
            ))}
          </div>
        </div>

        {addMember.error && (
          <p role="alert" className="text-xs text-bad">
            {addMember.error.message}
          </p>
        )}

        <div className="flex gap-2 pt-1">
          <Button variant="secondary" onClick={handleClose} className="flex-1">
            Cancel
          </Button>
          <Button
            onClick={handleSubmit}
            disabled={!picked}
            loading={addMember.isPending}
            className="flex-1"
          >
            Add Member
          </Button>
        </div>
      </div>
    </Modal>
  )
}

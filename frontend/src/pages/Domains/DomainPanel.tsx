import { useState } from 'react'
import { useUpdateDomain } from '../../hooks/useDomains'
import { governs, ownersOf } from '../../lib/domains'
import type { DomainWithMembers, DomainAccess } from '../../types'
import AccessBadge from '../../components/AccessBadge'
import LayerSchemas from '../../components/LayerSchemas'
import Button from '../../components/ui/Button'
import Modal from '../../components/ui/Modal'
import { Input, Textarea } from '../../components/ui/Input'
import DomainMembers from './DomainMembers'
import { Avatar } from '../../components/ui/Glyphs'
import { CloseIcon, EditIcon } from '../../components/icons'

interface DomainPanelProps {
  domain: DomainWithMembers
  access: DomainAccess
  onClose: () => void
}

function EditDomainModal({
  domain,
  open,
  onClose,
}: {
  domain: DomainWithMembers
  open: boolean
  onClose: () => void
}) {
  const [name, setName] = useState(domain.name)
  const [description, setDescription] = useState(domain.description)
  const update = useUpdateDomain()

  function handleClose() {
    setName(domain.name)
    setDescription(domain.description)
    onClose()
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    try {
      await update.mutateAsync({ id: domain.id, name, description })
      onClose()
    } catch {
      // error surfaced via update.error
    }
  }

  return (
    <Modal open={open} onClose={handleClose} title="Edit Domain" size="sm">
      <form onSubmit={handleSubmit} className="space-y-4">
        <Input
          label="Name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          required
        />
        <Textarea
          label="Description"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          rows={3}
          required
        />
        {update.error && (
          <p className="text-xs text-bad">
            {update.error.message}
          </p>
        )}
        <div className="flex gap-2 pt-1">
          <Button variant="secondary" onClick={handleClose} className="flex-1">
            Cancel
          </Button>
          <Button type="submit" loading={update.isPending} className="flex-1">
            Save
          </Button>
        </div>
      </form>
    </Modal>
  )
}

function Owners({ domain }: { domain: DomainWithMembers }) {
  const owners = ownersOf(domain)
  const title = owners.length > 1 ? 'Owners' : 'Owner'
  return (
    <div>
      <p className="text-[10px] font-semibold uppercase tracking-wider text-tx3 mb-2">{title}</p>
      {owners.length === 0 ? (
        <p className="text-xs text-tx3">No owner</p>
      ) : (
        <ul aria-label={title} className="flex flex-col gap-1.5">
          {owners.map((o) => (
            <li key={o.user_id} className="flex min-w-0 items-center gap-2">
              <Avatar name={o.username} size={20} />
              <span className="truncate text-xs text-tx2">{o.username}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function PanelContent({ domain, access, onClose }: DomainPanelProps) {
  const [editOpen, setEditOpen] = useState(false)
  const canGovern = governs(access)

  return (
    <div className="flex flex-col gap-4 h-full">
      {/* Header */}
      <div className="flex items-start justify-between">
        <div className="min-w-0">
          <h2 className="font-bold text-base text-tx truncate">
            {domain.name}
          </h2>
          <AccessBadge access={access} className="mt-1 text-[10px]" />
        </div>
        <button
          type="button"
          onClick={onClose}
          className="p-1 rounded-lg text-tx3 hover:text-tx hover:bg-hover transition-colors shrink-0"
          aria-label="Close panel"
        >
          <CloseIcon size={15} />
        </button>
      </div>

      {/* Description */}
      <p className="text-xs text-tx3 leading-relaxed">
        {domain.description}
      </p>

      <Owners domain={domain} />

      <div>
        <p className="text-[10px] font-semibold uppercase tracking-wider text-tx3 mb-2">Databricks schemas</p>
        <LayerSchemas schemaName={domain.schema_name} />
      </div>

      {/* Keyed by domain, so nothing typed or refused in one shows in the next. The
          prefixes keep the two siblings' keys apart: equal keys leave old rows behind. */}
      {access !== 'none' && (
        <DomainMembers key={`members-${domain.id}`} domain={domain} canManage={canGovern} />
      )}

      {canGovern && (
        <div className="border-t border-line pt-3 mt-auto">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => setEditOpen(true)}
            className="w-full flex items-center justify-center gap-1.5"
          >
            <EditIcon size={12} />
            Edit Domain Info
          </Button>
        </div>
      )}

      <EditDomainModal key={`edit-${domain.id}`} domain={domain} open={editOpen} onClose={() => setEditOpen(false)} />
    </div>
  )
}

export default function DomainPanel(props: DomainPanelProps) {
  return (
    <>
      {/* Desktop: side panel */}
      <div className="hidden md:flex flex-col w-72 shrink-0 border-l border-line bg-panel p-4 overflow-y-auto">
        <PanelContent {...props} />
      </div>

      {/* Mobile: bottom sheet overlay */}
      <div className="md:hidden fixed inset-0 z-40">
        <div
          className="absolute inset-0 bg-black/40"
          onClick={props.onClose}
          aria-hidden="true"
        />
        <div className="absolute bottom-0 left-0 right-0 bg-panel rounded-t-2xl max-h-[75vh] flex flex-col p-4 pb-8">
          <div className="w-8 h-1 bg-line2 rounded-full mx-auto mb-4 shrink-0" />
          <div className="flex-1 overflow-y-auto">
            <PanelContent {...props} />
          </div>
        </div>
      </div>
    </>
  )
}

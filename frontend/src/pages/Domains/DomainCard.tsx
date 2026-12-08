import { ContractIcon, UsersIcon } from '../../components/icons'
import { DomainChip } from '../../components/ui/Glyphs'
import Badge from '../../components/ui/Badge'
import Button from '../../components/ui/Button'
import type { DomainWithMembers, DomainAccess, IdentityStatus } from '../../types'

const ACCESS_CARD_CLASSES: Record<DomainAccess, string> = {
  admin: 'border-line bg-panel hover:border-line2 hover:bg-raised',
  owner: 'border-line bg-panel hover:border-line2 hover:bg-raised',
  maintainer: 'border-line bg-panel hover:border-line2 hover:bg-raised',
  member: 'border-line bg-panel hover:border-line2 hover:bg-raised',
  none: 'border-dashed border-line bg-transparent opacity-75 hover:opacity-100',
}

const ACCESS_BADGE_VARIANT: Record<DomainAccess, 'blue' | 'purple' | 'yellow' | 'green' | 'gray'> = {
  admin: 'blue',
  owner: 'purple',
  maintainer: 'yellow',
  member: 'green',
  none: 'gray',
}

const ACCESS_LABELS: Record<DomainAccess, string> = {
  admin: 'Admin',
  owner: 'Owner',
  maintainer: 'Maintainer',
  member: 'Member',
  none: 'No Access',
}

// The domain's Databricks principal, which its products deploy as.
const IDENTITY: Partial<Record<IdentityStatus, { label: string; variant: 'green' | 'yellow' | 'red'; title: string }>> = {
  ready: { label: 'Identity ready', variant: 'green', title: "The domain's products can deploy to Databricks" },
  pending: { label: 'Identity pending', variant: 'yellow', title: "The domain's Databricks principal is being created" },
  failed: { label: 'Identity failed', variant: 'red', title: "No Databricks principal was reported within an hour" },
}

interface DomainCardProps {
  domain: DomainWithMembers
  access: DomainAccess
  isSelected: boolean
  onClick: () => void
  /** Starts the identity workflow again; offered to admins when it failed. */
  onRetryIdentity?: () => void
  retrying?: boolean
}

export default function DomainCard({
  domain,
  access,
  isSelected,
  onClick,
  onRetryIdentity,
  retrying = false,
}: DomainCardProps) {
  const identity = IDENTITY[domain.identity_status ?? 'none']
  const canRetry = access === 'admin' && domain.identity_status === 'failed' && !!onRetryIdentity
  return (
    <div
      className={`rounded-[10px] border transition-[border-color,background-color,opacity] duration-150 ${ACCESS_CARD_CLASSES[access]} ${isSelected ? '!border-accent-fg ring-[3px] ring-accent/20' : ''}`}
    >
      <button
        type="button"
        onClick={onClick}
        data-testid="domain-card"
        data-access={access}
        className="w-full rounded-[10px] p-3.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-fg"
      >
        <div className="mb-2 flex items-start justify-between gap-2">
          <DomainChip name={domain.name} className="min-w-0 truncate !text-[13.5px] font-semibold !text-tx" />
          <Badge variant={ACCESS_BADGE_VARIANT[access]} className="shrink-0 !text-[10.5px]">
            {ACCESS_LABELS[access]}
          </Badge>
        </div>
        <p className="mb-3 line-clamp-2 text-xs text-tx2">{domain.description}</p>
        <div className="flex gap-3.5 text-[11.5px] text-tx3">
          <span className="flex items-center gap-1.5" title="Members">
            <UsersIcon size={13} />
            {domain.members.length}
          </span>
          <span className="flex items-center gap-1.5" title="Contracts">
            <ContractIcon size={13} />
            {domain.contract_count}
          </span>
          {identity && (
            <Badge variant={identity.variant} className="ml-auto !text-[10.5px]">
              <span title={identity.title}>{identity.label}</span>
            </Badge>
          )}
        </div>
      </button>
      {canRetry && (
        <div className="-mt-1.5 flex justify-end px-3.5 pb-3">
          <Button size="sm" variant="secondary" onClick={onRetryIdentity} loading={retrying}>
            Retry
          </Button>
        </div>
      )}
    </div>
  )
}

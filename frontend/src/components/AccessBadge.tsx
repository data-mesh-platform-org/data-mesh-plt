import Badge from './ui/Badge'
import { ACCESS_LABELS } from '../lib/domains'
import type { DomainAccess } from '../types'

const VARIANT: Record<DomainAccess, 'blue' | 'purple' | 'yellow' | 'green' | 'gray'> = {
  admin: 'blue',
  owner: 'purple',
  steward: 'yellow',
  member: 'green',
  none: 'gray',
}

/** What someone is in a domain. */
export default function AccessBadge({ access, className }: { access: DomainAccess; className?: string }) {
  return (
    <Badge variant={VARIANT[access]} className={className}>
      {ACCESS_LABELS[access]}
    </Badge>
  )
}

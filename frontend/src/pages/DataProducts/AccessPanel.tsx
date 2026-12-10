import { useState } from 'react'
import Button from '../../components/ui/Button'
import ConfirmDialog from '../../components/ui/ConfirmDialog'
import Spinner from '../../components/ui/Spinner'
import { useAuth } from '../../contexts/AuthContext'
import { useDecideAccessRequest, useProductAccess } from '../../hooks/useAccess'
import { useUserDomains } from '../../hooks/useProfile'
import { stateLine } from '../../lib/access'
import { expiresIn, inRenewalWindow } from './accessDates'
import type { AccessRequest, DataProduct, UnmanagedGrant } from '../../types'

function label(grant: AccessRequest) {
  return grant.grantee_domain_id ? `${grant.grantee_label} (domain)` : grant.grantee_label
}

function until(grant: AccessRequest) {
  if (!grant.expires_at) return 'No expiry'
  if (inRenewalWindow(grant.expires_at)) return expiresIn(grant.expires_at)
  return `until ${grant.expires_at.slice(0, 10)}`
}

function Grant({ grant, busy, onRevoke }: { grant: AccessRequest; busy: boolean; onRevoke: () => void }) {
  const since = grant.decided_at ? `since ${grant.decided_at.slice(0, 10)} · ` : ''
  return (
    <li aria-label={label(grant)} className="flex flex-col gap-1 border-b border-line py-2.5 last:border-b-0">
      <div className="flex items-center gap-2">
        <span className="min-w-0 truncate font-medium text-tx">{label(grant)}</span>
        <span className="font-mono text-[11.5px] text-tx3">{grant.port_name}</span>
        <Button size="sm" variant="ghost" className="ml-auto" disabled={busy} onClick={onRevoke}>
          Revoke
        </Button>
      </div>
      <p className="text-tx2">{`${since}approved by ${grant.decided_by_name || 'someone who left'}`}</p>
      <p className="text-tx3">{until(grant)}</p>
      {grant.states.map((s) => (
        <p key={`${s.environment}-${s.securable}-${s.principal}`} className="font-mono text-[11.5px] text-tx2">
          {stateLine(s)}
        </p>
      ))}
    </li>
  )
}

function Outside({ grants }: { grants: UnmanagedGrant[] }) {
  return (
    <section aria-label="Outside the platform" className="border-t border-line pt-2.5">
      <h3 className="mb-1 text-[11px] font-semibold uppercase tracking-[0.06em] text-tx3">Outside the platform</h3>
      <ul className="font-mono text-[11.5px] text-tx2">
        {grants.map((g) => (
          <li key={`${g.securable}-${g.principal}-${g.privilege}`}>{`${g.principal} · ${g.privilege} on ${g.securable}`}</li>
        ))}
      </ul>
    </section>
  )
}

/** Whether the caller is a member of the domain that produces the product, or an admin. */
export function useProducing(product: DataProduct) {
  const { user } = useAuth()
  const domains = useUserDomains(user?.id)
  return user?.role === 'PLATFORM_ADMIN' || !!domains.data?.some((d) => d.id === product.domain_id)
}

/**
 * Who reads the product, for its producing domain: each approved grant with its
 * per-table state, Revoke, and the grants the platform does not manage.
 */
export default function AccessPanel({ product }: { product: DataProduct }) {
  const producing = useProducing(product)
  const access = useProductAccess(product.id, producing)
  const decide = useDecideAccessRequest()
  const [error, setError] = useState<string | null>(null)
  const [revoking, setRevoking] = useState<AccessRequest | null>(null)

  if (!producing) return null
  if (access.isLoading) return <Spinner size="sm" />
  const data = access.data
  if (!data) return null

  async function revoke(grant: AccessRequest) {
    setError(null)
    try {
      await decide.mutateAsync({ id: grant.id, action: 'revoke' })
      setRevoking(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  function closeDialog() {
    setRevoking(null)
    setError(null)
  }

  const grants = [...data.grants].sort((a, b) => a.port_name.localeCompare(b.port_name))
  return (
    <div className="flex flex-col gap-2 px-4 py-1 text-[12.5px]">
      {grants.length === 0 ? (
        <p className="py-2.5 text-tx3">No one reads this product through a request yet</p>
      ) : (
        <ul>
          {grants.map((g) => (
            <Grant key={g.id} grant={g} busy={decide.isPending} onRevoke={() => setRevoking(g)} />
          ))}
        </ul>
      )}
      {data.outside_platform.length > 0 && <Outside grants={data.outside_platform} />}
      <ConfirmDialog
        open={!!revoking}
        title="Revoke access"
        confirmLabel="Revoke"
        busy={decide.isPending}
        error={error}
        onConfirm={() => revoking && revoke(revoking)}
        onClose={closeDialog}
      >
        {revoking && (
          <>
            <p>
              <span className="font-medium text-tx">{label(revoking)}</span> will no longer read{' '}
              <span className="font-mono text-tx">{`${product.name} · ${revoking.port_name}`}</span>.
            </p>
            <p className="text-xs text-tx3">The access ends right away. They can ask again with a new request.</p>
          </>
        )}
      </ConfirmDialog>
    </div>
  )
}

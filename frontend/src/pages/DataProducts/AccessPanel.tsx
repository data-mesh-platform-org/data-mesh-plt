import { useState, type ReactNode } from 'react'
import { ChevronRightIcon } from '../../components/icons'
import Button from '../../components/ui/Button'
import ConfirmDialog from '../../components/ui/ConfirmDialog'
import Spinner from '../../components/ui/Spinner'
import { useAuth } from '../../contexts/AuthContext'
import { useDecideAccessRequest, useProductAccess } from '../../hooks/useAccess'
import { useUserDomains } from '../../hooks/useProfile'
import { accessSummary, outsideByPrincipal, revokesGrant, stateLines } from '../../lib/access'
import { expiresIn, inRenewalWindow } from './accessDates'
import type { AccessRequest, DataProduct, UnmanagedGrant } from '../../types'

// Beyond this many readers a port's list scrolls and gets a search.
const LONG_LIST = 8

function label(grant: AccessRequest) {
  return grant.grantee_domain_id ? `${grant.grantee_label} (domain)` : grant.grantee_label
}

function until(grant: AccessRequest) {
  return grant.expires_at ? `until ${grant.expires_at.slice(0, 10)}` : 'No expiry'
}

/** A name cut to its row while the row is closed, and whole once it is open. */
function Name({ children, className }: { children: string; className: string }) {
  return (
    <span
      title={children}
      className={`min-w-0 truncate group-aria-expanded:whitespace-normal group-aria-expanded:[overflow-wrap:anywhere] ${className}`}
    >
      {children}
    </span>
  )
}

function byName(a: AccessRequest, b: AccessRequest) {
  return label(a).localeCompare(label(b))
}

function has(grant: AccessRequest, result: AccessRequest['states'][number]['result']) {
  return grant.states.some((s) => s.result === result)
}

function needsAttention(grant: AccessRequest) {
  return inRenewalWindow(grant.expires_at) || has(grant, 'error') || has(grant, 'no_databricks_principal')
}

/** What of a port's grants asks for someone to act, in a few words. */
function attention(grants: AccessRequest[]) {
  const count = (test: (g: AccessRequest) => boolean, what: string) => {
    const n = grants.filter(test).length
    return n > 0 && `${n} ${what}`
  }
  return [
    count((g) => has(g, 'error'), 'failed'),
    count((g) => inRenewalWindow(g.expires_at), 'expiring soon'),
    count((g) => has(g, 'no_databricks_principal'), 'without account'),
  ]
    .filter(Boolean)
    .join(' · ')
}

/** Who needs attention first, then the domains, then the people. */
function inOrder(grants: AccessRequest[]) {
  const rank = (g: AccessRequest) => (needsAttention(g) ? 0 : g.grantee_domain_id ? 1 : 2)
  return [...grants].sort((a, b) => rank(a) - rank(b) || byName(a, b))
}

function Disclosure({
  summary,
  startsOpen = false,
  children,
}: {
  summary: ReactNode
  startsOpen?: boolean
  children: ReactNode
}) {
  const [open, setOpen] = useState(startsOpen)
  return (
    <>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="group flex w-full items-start gap-1.5 py-1.5 text-left"
      >
        <ChevronRightIcon
          size={12}
          className={`mt-[3px] shrink-0 text-tx3 transition-transform duration-150 group-hover:text-tx ${open ? 'rotate-90' : ''}`}
        />
        {summary}
      </button>
      {open && <div className="flex flex-col gap-1 pb-2.5 pl-[18px]">{children}</div>}
    </>
  )
}

function Grant({ grant, busy, onRevoke }: { grant: AccessRequest; busy: boolean; onRevoke?: () => void }) {
  const since = grant.decided_at ? `since ${grant.decided_at.slice(0, 10)} · ` : ''
  const failed = has(grant, 'error')
  return (
    <li aria-label={label(grant)}>
      <Disclosure
        summary={
          <span className="flex min-w-0 flex-1 flex-wrap items-baseline justify-between gap-x-2">
            <Name className="font-medium text-tx">{label(grant)}</Name>
            <span className={failed ? 'text-bad' : 'text-tx3'}>{accessSummary(grant.states)}</span>
            {inRenewalWindow(grant.expires_at) && (
              <span className="w-full text-warn">{expiresIn(grant.expires_at)}</span>
            )}
          </span>
        }
      >
        <p className="text-tx2">{`${since}approved by ${grant.decided_by_name || 'someone who left'}`}</p>
        {!inRenewalWindow(grant.expires_at) && <p className="text-tx3">{until(grant)}</p>}
        <ul aria-label="Tables" className="break-words font-mono text-[11.5px] text-tx2">
          {stateLines(grant.states).map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
        {onRevoke && (
          <Button size="sm" variant="ghost" className="self-start" disabled={busy} onClick={onRevoke}>
            Revoke
          </Button>
        )}
      </Disclosure>
    </li>
  )
}

/** The readers of one port; a long list scrolls and can be searched by name. */
function Readers({
  grants,
  busy,
  revokes,
  onRevoke,
}: {
  grants: AccessRequest[]
  busy: boolean
  revokes: (g: AccessRequest) => boolean
  onRevoke: (g: AccessRequest) => void
}) {
  const [search, setSearch] = useState('')
  const long = grants.length > LONG_LIST
  // Without the field, a search left in it would hide readers with no way back.
  const wanted = long ? search.trim().toLowerCase() : ''
  const found = inOrder(grants).filter((g) => label(g).toLowerCase().includes(wanted))
  return (
    // Back over the indent of an open row: the panel is too narrow for two.
    <div className="-ml-[18px]">
      {long && (
        <input
          type="search"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Find a person or domain"
          aria-label="Find a person or domain"
          className="h-8 w-full rounded-md border border-line2 bg-raised/40 px-2 text-[12.5px] text-tx placeholder:text-tx3"
        />
      )}
      {found.length === 0 && <p className="py-1.5 text-tx3">No one by that name</p>}
      <ul className={long ? 'max-h-[260px] overflow-y-auto pr-1.5' : ''}>
        {found.map((g) => (
          <Grant key={g.id} grant={g} busy={busy} onRevoke={revokes(g) ? () => onRevoke(g) : undefined} />
        ))}
      </ul>
    </div>
  )
}

function Outside({ grants }: { grants: UnmanagedGrant[] }) {
  const holders = outsideByPrincipal(grants)
  return (
    <section aria-label="Outside the platform" className="border-t border-line pt-1">
      <Disclosure
        summary={
          <span className="flex flex-1 justify-between text-[11px] font-semibold uppercase tracking-[0.06em] text-tx3">
            Outside the platform <span>{holders.length}</span>
          </span>
        }
      >
        <p className="text-tx3">
          They reach this product&apos;s data without a request approved here. The platform shows this access and never
          changes it.
        </p>
        <ul className="flex flex-col gap-1.5 pt-1 font-mono text-[11.5px] text-tx2">
          {holders.map(({ principal, lines }) => (
            <li key={principal} className="break-words">
              <span className="text-tx">{principal}</span>
              {lines.map((line) => (
                <p key={line}>{line}</p>
              ))}
            </li>
          ))}
        </ul>
      </Disclosure>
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
 * Who reads the product, for its producing domain: one row per port, with how
 * many read it and what needs attention, which opens to its readers; each opens to
 * its per-table state and, for who may end it, Revoke. Then who else reaches the data.
 */
export default function AccessPanel({ product }: { product: DataProduct }) {
  const { user } = useAuth()
  const { data: mine = [] } = useUserDomains(user?.id)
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

  const { grants } = data
  const ports = [...new Set(grants.map((g) => g.port_name))].sort((a, b) => a.localeCompare(b))
  return (
    <div className="flex flex-col px-4 py-1 text-[12.5px]">
      {ports.length === 0 && <p className="py-2.5 text-tx3">No one reads this product through a request yet</p>}
      {ports.map((port) => {
        const own = grants.filter((g) => g.port_name === port)
        const alert = attention(own)
        return (
          <section key={port} aria-label={port} className="border-t border-line py-0.5 first:border-0">
            <Disclosure
              startsOpen={ports.length === 1}
              summary={
                <span className="flex min-w-0 flex-1 flex-wrap items-baseline justify-between gap-x-2">
                  <Name className="font-mono text-[12px] text-tx">{port}</Name>{' '}
                  <span className="text-tx3">{own.length}</span>{' '}
                  {alert && <span className="w-full text-warn">{alert}</span>}
                </span>
              }
            >
              <Readers
                grants={own}
                busy={decide.isPending}
                revokes={(g) => revokesGrant(g, user, mine)}
                onRevoke={setRevoking}
              />
            </Disclosure>
          </section>
        )
      })}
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

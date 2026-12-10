import { useState } from 'react'
import PageHeader from '../../components/PageHeader'
import Badge from '../../components/ui/Badge'
import Button from '../../components/ui/Button'
import Spinner from '../../components/ui/Spinner'
import { useAuth } from '../../contexts/AuthContext'
import { useAccessRequests, useDecideAccessRequest } from '../../hooks/useAccess'
import { useAllDomains } from '../../hooks/useDomains'
import { decides, stateLine } from '../../lib/access'
import { expiresIn, inRenewalWindow } from '../DataProducts/accessDates'
import RelinquishDialog from '../DataProducts/RelinquishDialog'
import RequestAccessModal from '../DataProducts/RequestAccessModal'
import DecideButtons from './DecideButtons'
import type { AccessRequest, AccessRequestStatus } from '../../types'

type Tab = 'inbox' | 'mine'

const STATUS_VARIANT: Record<AccessRequestStatus, 'yellow' | 'green' | 'red' | 'gray'> = {
  pending: 'yellow',
  approved: 'green',
  rejected: 'red',
  cancelled: 'gray',
  revoked: 'gray',
  expired: 'gray',
}

const ROW = 'flex flex-col gap-1.5 rounded-lg border border-line bg-raised/40 px-4 py-3 text-[12.5px]'

function title(request: AccessRequest) {
  return `${request.product_name} · ${request.port_name}`
}

function grantee(request: AccessRequest) {
  return request.grantee_domain_id ? `For ${request.grantee_label} (domain)` : `For ${request.grantee_label}`
}

function InboxRow({ request, isAdmin }: { request: AccessRequest; isAdmin: boolean }) {
  return (
    <li className={ROW}>
      <p className="font-mono font-medium text-tx">{title(request)}</p>
      <p className="text-tx2">{grantee(request)}</p>
      {request.reason && <p className="text-tx">{request.reason}</p>}
      <p className="text-tx3">
        {request.terms_version ? `Terms of v${request.terms_version} accepted` : 'No terms to accept'}
      </p>
      <p className="text-tx3">{`Requested by ${request.requested_by_name || 'someone who left'}`}</p>
      <DecideButtons request={request} isAdmin={isAdmin} />
    </li>
  )
}

function MineActions({
  request,
  userId,
  onRenew,
}: {
  request: AccessRequest
  userId: string | undefined
  onRenew: () => void
}) {
  const decide = useDecideAccessRequest()
  const [error, setError] = useState<string | null>(null)
  const [relinquishing, setRelinquishing] = useState(false)

  async function run(action: 'cancel' | 'revoke') {
    setError(null)
    try {
      await decide.mutateAsync({ id: request.id, action })
      return true
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      return false
    }
  }

  function closeDialog() {
    setRelinquishing(false)
    setError(null)
  }

  const pending = request.status === 'pending' && request.requested_by === userId
  const approved = request.status === 'approved'
  return (
    <div className="flex flex-wrap items-center gap-2">
      {pending && (
        <Button size="sm" variant="secondary" disabled={decide.isPending} onClick={() => run('cancel')}>
          Cancel
        </Button>
      )}
      {approved && inRenewalWindow(request.expires_at) && (
        <Button size="sm" variant="secondary" onClick={onRenew}>
          Renew
        </Button>
      )}
      {approved && (
        <Button size="sm" variant="ghost" disabled={decide.isPending} onClick={() => setRelinquishing(true)}>
          Relinquish
        </Button>
      )}
      {error && !relinquishing && (
        <p role="alert" className="w-full text-bad">
          {error}
        </p>
      )}
      <RelinquishDialog
        request={request}
        open={relinquishing}
        busy={decide.isPending}
        error={error}
        onConfirm={async () => {
          if (await run('revoke')) setRelinquishing(false)
        }}
        onClose={closeDialog}
      />
    </div>
  )
}

function MineRow({
  request,
  userId,
  onRenew,
}: {
  request: AccessRequest
  userId: string | undefined
  onRenew: () => void
}) {
  return (
    <li className={ROW}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono font-medium text-tx">{title(request)}</span>
        <Badge variant={STATUS_VARIANT[request.status]}>{request.status}</Badge>
        {request.status === 'approved' && <span className="text-tx3">{expiresIn(request.expires_at)}</span>}
      </div>
      <p className="text-tx2">{grantee(request)}</p>
      {request.decision_note && <p className="text-tx">{request.decision_note}</p>}
      {request.states.length > 0 && (
        <ul className="font-mono text-[11.5px] text-tx2">
          {request.states.map((s) => (
            <li key={`${s.environment}-${s.securable}-${s.principal}`}>{stateLine(s)}</li>
          ))}
        </ul>
      )}
      <MineActions request={request} userId={userId} onRenew={onRenew} />
    </li>
  )
}

function Listing({ loading, empty, children }: { loading: boolean; empty: string; children: JSX.Element[] }) {
  if (loading) return <Spinner />
  if (children.length === 0) return <p className="text-[13px] text-tx3">{empty}</p>
  return <ul className="flex flex-col gap-2.5">{children}</ul>
}

/** Pending requests to decide on (deciders), and the caller's own requests. */
export default function AccessRequestsPage() {
  const { user } = useAuth()
  const decider = decides(user?.role)
  const isAdmin = user?.role === 'PLATFORM_ADMIN'
  const [tab, setTab] = useState<Tab>(decider ? 'inbox' : 'mine')
  const [renewing, setRenewing] = useState<AccessRequest | null>(null)
  const inbox = useAccessRequests('inbox', decider)
  const mine = useAccessRequests('mine')
  const domains = useAllDomains()
  const domainName = (id: string | null) => domains.data?.find((d) => d.id === id)?.name ?? ''
  const pending = inbox.data ?? []

  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="Access requests" subtitle="Read access to output ports, asked for and decided" />
      {decider && (
        <div role="tablist" className="flex gap-1 border-b border-line">
          {(['inbox', 'mine'] as Tab[]).map((t) => (
            <button
              key={t}
              type="button"
              role="tab"
              aria-selected={tab === t}
              onClick={() => setTab(t)}
              className={`-mb-px border-b-2 px-3 py-2 text-[13px] ${tab === t ? 'border-accent-fg text-tx' : 'border-transparent text-tx2'}`}
            >
              {t === 'inbox' ? `Inbox${pending.length ? ` ${pending.length}` : ''}` : 'Mine'}
            </button>
          ))}
        </div>
      )}
      {tab === 'inbox' ? (
        <Listing loading={inbox.isLoading} empty="Nothing waits for your decision">
          {pending.map((r) => (
            <InboxRow key={r.id} request={r} isAdmin={isAdmin} />
          ))}
        </Listing>
      ) : (
        <Listing loading={mine.isLoading} empty="You have no access requests">
          {(mine.data ?? []).map((r) => (
            <MineRow key={r.id} request={r} userId={user?.id} onRenew={() => setRenewing(r)} />
          ))}
        </Listing>
      )}
      {renewing && (
        <RequestAccessModal
          open
          onClose={() => setRenewing(null)}
          productId={renewing.product_id}
          productName={renewing.product_name}
          producingDomain={domainName(renewing.producing_domain_id)}
          port={renewing.port_name}
          presetDomainId={renewing.grantee_domain_id ?? undefined}
          renews={renewing}
        />
      )}
    </div>
  )
}

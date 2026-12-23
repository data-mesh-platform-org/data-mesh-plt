import { useState } from 'react'
import Badge from '../../components/ui/Badge'
import Button from '../../components/ui/Button'
import { useAccessRequests, useDecideAccessRequest } from '../../hooks/useAccess'
import { useAuth } from '../../contexts/AuthContext'
import { useUserDomains } from '../../hooks/useProfile'
import { holdsGrant } from '../../lib/access'
import { domainAccessOf, writesIn } from '../../lib/domains'
import { expiresIn, inRenewalWindow } from './accessDates'
import RelinquishDialog from './RelinquishDialog'
import RequestAccessModal from './RequestAccessModal'
import type { AccessRequest, DataProduct, InputPort, OutputPort, PortAccessState } from '../../types'

interface Props {
  product: DataProduct
  port: OutputPort | InputPort
  /** An input port shows its product's domain's access to the port that produces it. */
  kind: 'output' | 'input'
}

interface Target {
  productId: string
  port: string
  productName: string
  producingDomain: string
}

type Opened = { presetDomainId?: string; renews?: AccessRequest }

function Chip({ access, role }: { access: PortAccessState; role: string }) {
  if (access === 'own_domain') return <Badge variant="green">Your domain</Badge>
  if (access === 'approved') return <Badge variant="green">{`Approved · ${role}`}</Badge>
  if (access === 'pending') return <Badge variant="yellow">Pending</Badge>
  return <Badge>No access</Badge>
}

/** The port a request goes to: the output itself, or the producer's port of an input. */
function targetOf(product: DataProduct, port: OutputPort | InputPort, kind: Props['kind']): Target | null {
  if (kind === 'output') {
    return { productId: product.id, port: port.name, productName: product.name, producingDomain: product.domain }
  }
  const target = (port as InputPort).access_target
  if (!target) return null
  const producer = (port as InputPort).produced_by?.find((p) => p.id === target.product_id)
  return {
    productId: target.product_id,
    port: target.port_name,
    productName: producer?.name ?? '',
    producingDomain: producer?.domain ?? '',
  }
}

/** Why no one can ask to read the port here. */
function refusal(port: OutputPort | InputPort): string {
  if (!port.contract_id) return 'No contract: cannot be requested'
  const platforms = port.platforms ?? []
  if (platforms.length > 0 && !platforms.includes('databricks')) return 'Access is not managed here'
  return 'Contract not approved yet: cannot be requested'
}

/** Nobody new reads a retired product, so a request to it would only be refused. */
function offersRequest(access: PortAccessState, target: Target | null, product: DataProduct, kind: Props['kind']) {
  if (kind === 'output' && product.status === 'retired') return false
  return access === 'none' && target !== null
}

/**
 * Renew inside the renewal window, and Relinquish, for the caller's approved
 * access. Relinquishing asks first: the access ends at once, and reading again
 * takes a new approval.
 */
function GranteeActions({ current, onRenew }: { current: AccessRequest; onRenew: () => void }) {
  const decide = useDecideAccessRequest()
  const [relinquishing, setRelinquishing] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function relinquish() {
    setError(null)
    try {
      await decide.mutateAsync({ id: current.id, action: 'revoke' })
      setRelinquishing(false)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  function closeDialog() {
    setRelinquishing(false)
    setError(null)
  }

  return (
    <>
      {inRenewalWindow(current.expires_at) && (
        <>
          <span className="text-xs text-warn">{expiresIn(current.expires_at)}</span>
          <Button size="sm" variant="secondary" onClick={onRenew}>
            Renew
          </Button>
        </>
      )}
      <Button size="sm" variant="ghost" disabled={decide.isPending} onClick={() => setRelinquishing(true)}>
        Relinquish
      </Button>
      <RelinquishDialog
        request={current}
        open={relinquishing}
        busy={decide.isPending}
        error={error}
        onConfirm={relinquish}
        onClose={closeDialog}
      />
    </>
  )
}

/** The caller's approved access to an output port, and the one they may renew or give up. */
function useApproved(product: DataProduct, port: OutputPort | InputPort, kind: Props['kind']) {
  const { user } = useAuth()
  const { data: domains = [] } = useUserDomains(user?.id)
  const { data: mine = [] } = useAccessRequests('mine')
  const approved =
    kind === 'output'
      ? mine.filter((r) => r.product_id === product.id && r.port_name === port.name && r.status === 'approved')
      : []
  // A Member also reads through their domain's access, which is not theirs to renew or give up.
  const held = approved.find((r) => holdsGrant(r, user, domains))
  return {
    held,
    role: (held ?? approved[0])?.role ?? 'read',
    // What is asked for from an input port is for the product's domain.
    mayRequest: kind === 'output' || writesIn(domainAccessOf(user, domains, product.domain_id)),
  }
}

/**
 * Who reads a port, from the reader's side: an output port shows the caller's
 * access (Request, Renew, Relinquish), an input port its domain's access to the
 * port that produces it.
 */
export default function PortAccess({ product, port, kind }: Props) {
  const { held, role, mayRequest } = useApproved(product, port, kind)
  const [opened, setOpened] = useState<Opened | null>(null)
  const access = port.access ?? 'none'

  if (access === 'not_requestable') {
    return <p className="text-tx3">{refusal(port)}</p>
  }

  const output = kind === 'output'
  const target = targetOf(product, port, kind)

  return (
    <div className="flex flex-wrap items-center gap-2">
      <Chip access={access} role={role} />
      {held && (
        <GranteeActions
          current={held}
          onRenew={() => setOpened({ renews: held, presetDomainId: held.grantee_domain_id ?? undefined })}
        />
      )}
      {mayRequest && offersRequest(access, target, product, kind) && (
        <Button size="sm" variant="secondary" onClick={() => setOpened(output ? {} : { presetDomainId: product.domain_id })}>
          {output ? 'Request access' : `Request access for ${product.domain}`}
        </Button>
      )}
      {target && (
        <RequestAccessModal
          open={opened !== null}
          onClose={() => setOpened(null)}
          {...target}
          presetDomainId={opened?.presetDomainId}
          renews={opened?.renews}
        />
      )}
    </div>
  )
}

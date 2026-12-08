import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import PortAccess from './PortAccess'
import { useAccessRequests, useDecideAccessRequest } from '../../hooks/useAccess'
import { makeAccessRequest, makeInput, makeOutput, makeProduct } from '../../test/fixtures'
import type { AccessRequest, InputPort, OutputPort } from '../../types'

vi.mock('../../hooks/useAccess', () => ({ useAccessRequests: vi.fn(), useDecideAccessRequest: vi.fn() }))

// The modal has its own tests; here it only shows what it was opened with.
vi.mock('./RequestAccessModal', () => ({
  default: (props: { open: boolean; productId: string; port: string; presetDomainId?: string; renews?: AccessRequest }) =>
    props.open ? (
      <div data-testid="modal">{`${props.productId}/${props.port} domain=${props.presetDomainId ?? ''} renews=${props.renews?.id ?? ''}`}</div>
    ) : null,
}))

const DAY = 24 * 60 * 60 * 1000
const product = makeProduct({ id: 'p1', domain: 'Risco', domain_id: 'd1' })
let mutateAsync: ReturnType<typeof vi.fn>

function inDays(days: number) {
  return new Date(Date.now() + days * DAY - 1000).toISOString()
}

function setup(port: OutputPort | InputPort, { mine = [] as AccessRequest[], kind = 'output' as 'output' | 'input' } = {}) {
  mutateAsync = vi.fn().mockResolvedValue({})
  vi.mocked(useAccessRequests).mockReturnValue({ data: mine } as never)
  vi.mocked(useDecideAccessRequest).mockReturnValue({ mutateAsync, isPending: false } as never)
  render(<PortAccess product={product} port={port} kind={kind} />)
}

beforeEach(() => vi.clearAllMocks())

describe('PortAccess on an output port', () => {
  it('shows approved access with its role and lets the grantee relinquish it', async () => {
    const mine = [makeAccessRequest({ id: 'r1', status: 'approved', role: 'analyst', expires_at: inDays(40) })]
    setup(makeOutput({ name: 'exposicao', access: 'approved' }), { mine })
    expect(screen.getByText('Approved · analyst')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Renew' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Relinquish' }))
    await waitFor(() => expect(mutateAsync).toHaveBeenCalledWith({ id: 'r1', action: 'revoke' }))
  })

  it('offers Renew inside the renewal window', () => {
    const mine = [makeAccessRequest({ id: 'r1', status: 'approved', expires_at: inDays(9) })]
    setup(makeOutput({ name: 'exposicao', access: 'approved' }), { mine })
    expect(screen.getByText('Expires in 9 days')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Renew' }))
    expect(screen.getByTestId('modal')).toHaveTextContent('p1/exposicao domain= renews=r1')
  })

  it('keeps the grantee domain when renewing a domain grant', () => {
    const mine = [
      makeAccessRequest({ id: 'r2', status: 'approved', grantee_user_id: null, grantee_domain_id: 'd9', expires_at: inDays(3) }),
    ]
    setup(makeOutput({ name: 'exposicao', access: 'approved' }), { mine })
    fireEvent.click(screen.getByRole('button', { name: 'Renew' }))
    expect(screen.getByTestId('modal')).toHaveTextContent('domain=d9 renews=r2')
  })

  it('shows a pending request', () => {
    setup(makeOutput({ name: 'exposicao', access: 'pending' }))
    expect(screen.getByText('Pending')).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('offers a request when there is no access', () => {
    setup(makeOutput({ name: 'exposicao', access: 'none' }))
    expect(screen.getByText('No access')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Request access' }))
    expect(screen.getByTestId('modal')).toHaveTextContent('p1/exposicao domain= renews=')
  })

  it("says the caller's domain reads it, with no button", () => {
    setup(makeOutput({ name: 'exposicao', access: 'own_domain' }))
    expect(screen.getByText('Your domain')).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('says a port without a contract cannot be requested', () => {
    setup(makeOutput({ name: 'exposicao', contract_id: null, access: 'not_requestable' }))
    expect(screen.getByText('No contract: cannot be requested')).toBeInTheDocument()
  })
})

describe('PortAccess on an input port', () => {
  it("requests the producer's port for the consuming domain", () => {
    setup(makeInput({ name: 'cad', access: 'none', access_target: { product_id: 'p9', port_name: 'exposicao' } }), {
      kind: 'input',
    })
    expect(screen.getByText('No access')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Request access for Risco' }))
    expect(screen.getByTestId('modal')).toHaveTextContent('p9/exposicao domain=d1 renews=')
  })

  it("shows the domain's approved access without relinquishing it from here", () => {
    setup(makeInput({ name: 'cad', access: 'approved', access_target: { product_id: 'p9', port_name: 'x' } }), {
      kind: 'input',
    })
    expect(screen.getByText('Approved · read')).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('offers nothing when no product produces the contract', () => {
    setup(makeInput({ name: 'cad', access: 'none', access_target: null }), { kind: 'input' })
    expect(screen.getByText('No access')).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })
})

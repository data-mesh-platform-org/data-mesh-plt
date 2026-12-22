import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import PortAccess from './PortAccess'
import { useAccessRequests, useDecideAccessRequest } from '../../hooks/useAccess'
import { makeAccessRequest, makeInput, makeOutput, makeProduct, makeUser, makeUserDomain } from '../../test/fixtures'
import type { AccessRequest, InputPort, OutputPort, UserDomain } from '../../types'

vi.mock('../../hooks/useAccess', () => ({ useAccessRequests: vi.fn(), useDecideAccessRequest: vi.fn() }))
let domains: UserDomain[] = []
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ user: makeUser() }) }))
vi.mock('../../hooks/useProfile', () => ({ useUserDomains: () => ({ data: domains }) }))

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

function setup(
  port: OutputPort | InputPort,
  { mine = [] as AccessRequest[], kind = 'output' as 'output' | 'input', of = product } = {},
) {
  mutateAsync = vi.fn().mockResolvedValue({})
  vi.mocked(useAccessRequests).mockReturnValue({ data: mine } as never)
  vi.mocked(useDecideAccessRequest).mockReturnValue({ mutateAsync, isPending: false } as never)
  render(<PortAccess product={of} port={port} kind={kind} />)
}

beforeEach(() => {
  vi.clearAllMocks()
  domains = [makeUserDomain('steward', { id: 'd9' })]
})

describe('PortAccess on an output port', () => {
  const approved = (over: Partial<AccessRequest> = {}) => [
    makeAccessRequest({ id: 'r1', status: 'approved', role: 'analyst', expires_at: inDays(40), ...over }),
  ]

  it('shows approved access with its role and relinquishes it once confirmed', async () => {
    setup(makeOutput({ name: 'exposicao', access: 'approved' }), { mine: approved() })
    expect(screen.getByText('Approved · analyst')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Renew' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Relinquish' }))
    const dialog = screen.getByRole('dialog')
    expect(dialog).toHaveTextContent('You will no longer read')
    expect(mutateAsync).not.toHaveBeenCalled()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Relinquish' }))
    await waitFor(() => expect(mutateAsync).toHaveBeenCalledWith({ id: 'r1', action: 'revoke' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('keeps the access when relinquishing is cancelled', () => {
    setup(makeOutput({ name: 'exposicao', access: 'approved' }), { mine: approved() })
    fireEvent.click(screen.getByRole('button', { name: 'Relinquish' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(mutateAsync).not.toHaveBeenCalled()
  })

  it('names the domain when its grant is relinquished, since every member loses it', () => {
    const mine = approved({ grantee_user_id: null, grantee_domain_id: 'd9', grantee_label: 'Cobranca' })
    setup(makeOutput({ name: 'exposicao', access: 'approved' }), { mine })
    fireEvent.click(screen.getByRole('button', { name: 'Relinquish' }))
    expect(screen.getByRole('dialog')).toHaveTextContent('Cobranca (domain) will no longer read')
  })

  it('shows why relinquishing failed, in the dialog', async () => {
    setup(makeOutput({ name: 'exposicao', access: 'approved' }), { mine: approved() })
    mutateAsync.mockRejectedValue(new Error('This access already ended'))
    fireEvent.click(screen.getByRole('button', { name: 'Relinquish' }))
    const dialog = screen.getByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Relinquish' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('This access already ended')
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

  it('shows the access of a domain to its Members, without giving it up or renewing it', () => {
    domains = [makeUserDomain('member', { id: 'd9' })]
    const mine = approved({ grantee_user_id: null, grantee_domain_id: 'd9', expires_at: inDays(3) })
    setup(makeOutput({ name: 'exposicao', access: 'approved' }), { mine })
    expect(screen.getByText('Approved · analyst')).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it("acts on the person's own access when their domain also has one", () => {
    domains = [makeUserDomain('member', { id: 'd9' })]
    const mine = [
      ...approved({ id: 'r2', grantee_user_id: null, grantee_domain_id: 'd9', role: 'read' }),
      ...approved(),
    ]
    setup(makeOutput({ name: 'exposicao', access: 'approved' }), { mine })
    expect(screen.getByText('Approved · analyst')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Relinquish' }))
    expect(screen.getByRole('dialog')).toHaveTextContent('You will no longer read')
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

  it('offers no request to a retired product, which would be refused', () => {
    setup(makeOutput({ name: 'exposicao', access: 'none' }), { of: makeProduct({ status: 'retired' }) })
    expect(screen.getByText('No access')).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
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

  it('says a port whose contract no one approved cannot be requested', () => {
    setup(makeOutput({ name: 'exposicao', platforms: ['databricks'], access: 'not_requestable' }))
    expect(screen.getByText('Contract not approved yet: cannot be requested')).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('says a port outside Databricks has its access managed elsewhere', () => {
    setup(makeOutput({ name: 'exposicao', platforms: ['postgres'], access: 'not_requestable' }))
    expect(screen.getByText('Access is not managed here')).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })
})

describe('PortAccess on an input port', () => {
  it("requests the producer's port for the consuming domain", () => {
    domains = [makeUserDomain('steward', { id: 'd1' })]
    setup(makeInput({ name: 'cad', access: 'none', access_target: { product_id: 'p9', port_name: 'exposicao' } }), {
      kind: 'input',
    })
    expect(screen.getByText('No access')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Request access for Risco' }))
    expect(screen.getByTestId('modal')).toHaveTextContent('p9/exposicao domain=d1 renews=')
  })

  it('offers no request for a domain the caller is only a Member of', () => {
    domains = [makeUserDomain('member', { id: 'd1' })]
    setup(makeInput({ name: 'cad', access: 'none', access_target: { product_id: 'p9', port_name: 'exposicao' } }), {
      kind: 'input',
    })
    expect(screen.getByText('No access')).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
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

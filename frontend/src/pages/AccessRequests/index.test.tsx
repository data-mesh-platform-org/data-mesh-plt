import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import AccessRequestsPage from './index'
import { useAccessRequests, useDecideAccessRequest } from '../../hooks/useAccess'
import { useAllDomains } from '../../hooks/useDomains'
import { useAuth } from '../../contexts/AuthContext'
import { useUserDomains } from '../../hooks/useProfile'
import { makeAccessRequest, makeUser, makeUserDomain } from '../../test/fixtures'
import type { AccessRequest, GrantState, User, UserDomain } from '../../types'

vi.mock('../../hooks/useAccess', () => ({ useAccessRequests: vi.fn(), useDecideAccessRequest: vi.fn() }))
vi.mock('../../hooks/useDomains', () => ({ useAllDomains: vi.fn() }))
vi.mock('../../hooks/useProfile', () => ({ useUserDomains: vi.fn() }))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }))
// Both have their own tests.
vi.mock('./DecideButtons', () => ({ default: ({ request }: { request: AccessRequest }) => <span>{`decide ${request.id}`}</span> }))
vi.mock('../DataProducts/RequestAccessModal', () => ({
  default: (props: { open: boolean; renews?: AccessRequest; producingDomain: string }) =>
    props.open ? <div data-testid="renew">{`renew ${props.renews?.id} from ${props.producingDomain}`}</div> : null,
}))

const DAY = 24 * 60 * 60 * 1000
let mutateAsync: ReturnType<typeof vi.fn>

function state(over: Partial<GrantState>): GrantState {
  return {
    product_id: 'p1',
    port_name: 'exposicao',
    environment: 'dev',
    securable: 'dev.risco_exposicao.exposicao',
    principal: 'ana@x.io',
    result: 'applied',
    detail: '',
    updated_at: null,
    ...over,
  }
}

const page = () => (
  <MemoryRouter>
    <AccessRequestsPage />
  </MemoryRouter>
)

function setup({
  inbox = [] as AccessRequest[],
  mine = [] as AccessRequest[],
  role = 'USER' as User['role'],
  domains = [makeUserDomain('owner')] as UserDomain[] | undefined,
} = {}) {
  mutateAsync = vi.fn().mockResolvedValue({})
  vi.mocked(useAccessRequests).mockImplementation(((kind: 'inbox' | 'mine') => ({
    data: kind === 'inbox' ? inbox : mine,
    isLoading: false,
  })) as never)
  vi.mocked(useDecideAccessRequest).mockReturnValue({ mutateAsync, isPending: false } as never)
  vi.mocked(useAllDomains).mockReturnValue({ data: [{ id: 'd1', name: 'Risco' }] } as never)
  vi.mocked(useUserDomains).mockReturnValue({ data: domains, isLoading: false } as never)
  vi.mocked(useAuth).mockReturnValue({ user: makeUser({ role }) } as never)
  return render(page())
}

beforeEach(() => vi.clearAllMocks())

describe('Access requests — inbox', () => {
  it('lists pending requests with what the decider needs', () => {
    setup({
      inbox: [
        makeAccessRequest({
          id: 'r1',
          product_name: 'Exposicao',
          port_name: 'exposicao',
          grantee_label: 'Cobranca',
          grantee_user_id: null,
          grantee_domain_id: 'd2',
          reason: 'Monthly report',
          terms_version: '1.2.0',
          requested_by_name: 'olga',
        }),
      ],
    })
    const row = screen.getByRole('listitem')
    expect(within(row).getByText('Exposicao · exposicao')).toBeInTheDocument()
    expect(within(row).getByText('For Cobranca (domain)')).toBeInTheDocument()
    expect(within(row).getByText('Monthly report')).toBeInTheDocument()
    expect(within(row).getByText('Terms of v1.2.0 accepted')).toBeInTheDocument()
    expect(within(row).getByText('Requested by olga')).toBeInTheDocument()
    expect(within(row).getByText('decide r1')).toBeInTheDocument()
  })

  it('says when there is nothing to decide', () => {
    setup()
    expect(screen.getByText('Nothing waits for your decision')).toBeInTheDocument()
  })

  it('opens on Mine for someone who decides nothing', () => {
    setup({ domains: [makeUserDomain('steward')], mine: [makeAccessRequest({ product_name: 'Exposicao' })] })
    expect(screen.queryByRole('tab', { name: /Inbox/ })).not.toBeInTheDocument()
    expect(screen.getByText('Exposicao · exposicao')).toBeInTheDocument()
  })

  it('leaves the inbox when the caller stops deciding', () => {
    const { rerender } = setup({ inbox: [makeAccessRequest({ id: 'r1' })] })
    fireEvent.click(screen.getByRole('tab', { name: /Inbox/ }))
    vi.mocked(useUserDomains).mockReturnValue({ data: [makeUserDomain('member')], isLoading: false } as never)
    rerender(page())
    expect(screen.queryByText('decide r1')).not.toBeInTheDocument()
    expect(screen.getByText('You have no access requests')).toBeInTheDocument()
  })

  it('opens on the inbox for a platform admin with no domain', () => {
    setup({ role: 'PLATFORM_ADMIN', domains: [] })
    expect(screen.getByRole('tab', { name: 'Inbox' })).toHaveAttribute('aria-selected', 'true')
  })

  it("waits for the caller's roles, then opens on the inbox of an Owner", () => {
    const { rerender } = setup({ mine: [makeAccessRequest({ product_name: 'Exposicao' })] })
    vi.mocked(useUserDomains).mockReturnValue({ data: undefined, isLoading: true } as never)
    rerender(page())
    expect(screen.getByLabelText('Loading')).toBeInTheDocument()
    expect(screen.queryByText('Exposicao · exposicao')).not.toBeInTheDocument()
    vi.mocked(useUserDomains).mockReturnValue({ data: [makeUserDomain('owner')], isLoading: false } as never)
    rerender(page())
    expect(screen.getByRole('tab', { name: 'Inbox' })).toHaveAttribute('aria-selected', 'true')
  })
})

describe('Access requests — mine', () => {
  function openMine(mine: AccessRequest[], domains = [makeUserDomain('owner')]) {
    setup({ mine, domains })
    fireEvent.click(screen.getByRole('tab', { name: 'Mine' }))
  }

  it('shows each status', () => {
    openMine([
      makeAccessRequest({ id: 'a', status: 'pending' }),
      makeAccessRequest({ id: 'b', status: 'rejected', decision_note: 'No business need' }),
    ])
    expect(screen.getByText('pending')).toBeInTheDocument()
    expect(screen.getByText('rejected')).toBeInTheDocument()
    expect(screen.getByText('No business need')).toBeInTheDocument()
  })

  it('shows what the platform found per table', () => {
    openMine([
      makeAccessRequest({
        status: 'approved',
        states: [
          state({ result: 'applied' }),
          state({ environment: 'pre', securable: 'pre.risco_exposicao.exposicao', result: 'waiting_for_table' }),
          state({ environment: 'pro', result: 'no_databricks_principal', principal: 'Cobranca' }),
          state({ environment: '', securable: '', result: 'error', detail: 'Not applied yet' }),
        ],
      }),
    ])
    expect(screen.getByText('reads dev.risco_exposicao.exposicao')).toBeInTheDocument()
    expect(screen.getByText('waiting for table pre.risco_exposicao.exposicao')).toBeInTheDocument()
    expect(screen.getByText('no Databricks account for Cobranca')).toBeInTheDocument()
    expect(screen.getByText('error: Not applied yet')).toBeInTheDocument()
  })

  it('cancels a pending request', async () => {
    openMine([makeAccessRequest({ id: 'a', status: 'pending' })])
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(mutateAsync).toHaveBeenCalledWith({ id: 'a', action: 'cancel' }))
  })

  const approved = () =>
    makeAccessRequest({ id: 'b', status: 'approved', expires_at: new Date(Date.now() + 60 * DAY).toISOString() })

  it('relinquishes approved access once confirmed', async () => {
    openMine([approved()])
    expect(screen.queryByRole('button', { name: 'Renew' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Relinquish' }))
    const dialog = screen.getByRole('dialog')
    expect(dialog).toHaveTextContent('You will no longer read')
    expect(mutateAsync).not.toHaveBeenCalled()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Relinquish' }))
    await waitFor(() => expect(mutateAsync).toHaveBeenCalledWith({ id: 'b', action: 'revoke' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('keeps the access when relinquishing is cancelled', () => {
    openMine([approved()])
    fireEvent.click(screen.getByRole('button', { name: 'Relinquish' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(mutateAsync).not.toHaveBeenCalled()
  })

  it('shows why relinquishing failed, in the dialog', async () => {
    openMine([approved()])
    mutateAsync.mockRejectedValue(new Error('This access already ended'))
    fireEvent.click(screen.getByRole('button', { name: 'Relinquish' }))
    const dialog = screen.getByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Relinquish' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('This access already ended')
  })

  it('renews inside the renewal window', () => {
    openMine([makeAccessRequest({ id: 'c', status: 'approved', expires_at: new Date(Date.now() + 9 * DAY - 1000).toISOString() })])
    expect(screen.getByText('Expires in 9 days')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Renew' }))
    expect(screen.getByTestId('renew')).toHaveTextContent('renew c from Risco')
  })

  describe("a domain's access", () => {
    const grant = makeAccessRequest({
      status: 'approved',
      grantee_user_id: null,
      grantee_domain_id: 'd2',
      expires_at: new Date(Date.now() + 9 * DAY).toISOString(),
    })
    const owner = makeUserDomain('owner')

    it('is renewed and relinquished by a Steward of that domain', () => {
      openMine([grant], [owner, makeUserDomain('steward', { id: 'd2' })])
      expect(screen.getByRole('button', { name: 'Renew' })).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Relinquish' })).toBeInTheDocument()
    })

    it('is only shown to its other members', () => {
      openMine([grant], [owner, makeUserDomain('member', { id: 'd2' })])
      expect(screen.getByText('approved')).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: /Renew|Relinquish/ })).not.toBeInTheDocument()
    })
  })

  it('offers nothing on a decided request', () => {
    openMine([makeAccessRequest({ status: 'revoked' })])
    expect(screen.queryByRole('button', { name: /Cancel|Relinquish|Renew/ })).not.toBeInTheDocument()
  })
})

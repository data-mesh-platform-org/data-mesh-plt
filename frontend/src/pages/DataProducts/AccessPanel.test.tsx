import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import AccessPanel from './AccessPanel'
import { useDecideAccessRequest, useProductAccess } from '../../hooks/useAccess'
import { useUserDomains } from '../../hooks/useProfile'
import { useAuth } from '../../contexts/AuthContext'
import { makeAccessRequest, makeProduct } from '../../test/fixtures'
import type { ProductAccess } from '../../types'

vi.mock('../../hooks/useAccess', () => ({ useProductAccess: vi.fn(), useDecideAccessRequest: vi.fn() }))
vi.mock('../../hooks/useProfile', () => ({ useUserDomains: vi.fn() }))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }))

const DAY = 24 * 60 * 60 * 1000
const product = makeProduct({ id: 'p1', domain_id: 'd1', domain: 'Risco' })
let mutateAsync: ReturnType<typeof vi.fn>

const ACCESS: ProductAccess = {
  grants: [
    makeAccessRequest({
      id: 'r1',
      port_name: 'exposicao',
      status: 'approved',
      grantee_label: 'ana',
      decided_at: '2026-11-02T10:00:00Z',
      decided_by_name: 'olga',
      expires_at: new Date(Date.now() + 9 * DAY - 1000).toISOString(),
      states: [
        {
          product_id: 'p1',
          port_name: 'exposicao',
          environment: 'dev',
          securable: 'dev.risco_exposicao.exposicao',
          principal: 'ana@x.io',
          result: 'waiting_for_table',
          detail: '',
          updated_at: null,
        },
      ],
    }),
    makeAccessRequest({
      id: 'r2',
      port_name: 'alerta',
      status: 'approved',
      grantee_user_id: null,
      grantee_domain_id: 'd2',
      grantee_label: 'Cobranca',
      decided_by_name: 'olga',
      expires_at: null,
    }),
  ],
  states: [],
  outside_platform: [{ securable: 'dev', principal: 'account users', privilege: 'USE_CATALOG' }],
}

function setup({ role = 'DATA_CONSUMER', memberOf = ['d1'], access = ACCESS } = {}) {
  mutateAsync = vi.fn().mockResolvedValue({})
  vi.mocked(useAuth).mockReturnValue({ user: { id: 'u9', username: 'olga', email: 'olga@x.io', role } } as never)
  vi.mocked(useUserDomains).mockReturnValue({ data: memberOf.map((id) => ({ id, name: id })) } as never)
  vi.mocked(useProductAccess).mockReturnValue({ data: access, isLoading: false } as never)
  vi.mocked(useDecideAccessRequest).mockReturnValue({ mutateAsync, isPending: false } as never)
  return render(<AccessPanel product={product} />)
}

beforeEach(() => vi.clearAllMocks())

describe('AccessPanel', () => {
  it('lists who reads each port, since when, approved by whom and until when', () => {
    setup()
    const ana = screen.getByRole('listitem', { name: 'ana' })
    expect(within(ana).getByText('exposicao')).toBeInTheDocument()
    expect(within(ana).getByText(/since 2026-11-02/)).toBeInTheDocument()
    expect(within(ana).getByText(/approved by olga/)).toBeInTheDocument()
    expect(within(ana).getByText('Expires in 9 days')).toBeInTheDocument()
    expect(within(ana).getByText('waiting for table in dev')).toBeInTheDocument()
    const cobranca = screen.getByRole('listitem', { name: 'Cobranca (domain)' })
    expect(within(cobranca).getByText('No expiry')).toBeInTheDocument()
  })

  it('revokes a grant once confirmed', async () => {
    setup()
    const ana = screen.getByRole('listitem', { name: 'ana' })
    fireEvent.click(within(ana).getByRole('button', { name: 'Revoke' }))
    const dialog = screen.getByRole('dialog')
    expect(dialog).toHaveTextContent('ana will no longer read')
    expect(mutateAsync).not.toHaveBeenCalled()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Revoke' }))
    await waitFor(() => expect(mutateAsync).toHaveBeenCalledWith({ id: 'r1', action: 'revoke' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('keeps a grant when revoking is cancelled', () => {
    setup()
    fireEvent.click(within(screen.getByRole('listitem', { name: 'ana' })).getByRole('button', { name: 'Revoke' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(mutateAsync).not.toHaveBeenCalled()
  })

  it('shows why revoking failed, in the dialog', async () => {
    setup()
    mutateAsync.mockRejectedValue(new Error('This access already ended'))
    fireEvent.click(within(screen.getByRole('listitem', { name: 'ana' })).getByRole('button', { name: 'Revoke' }))
    const dialog = screen.getByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Revoke' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('This access already ended')
  })

  it('shows access outside the platform, read-only', () => {
    setup()
    const outside = screen.getByRole('region', { name: 'Outside the platform' })
    expect(within(outside).getByText('account users · USE_CATALOG on dev')).toBeInTheDocument()
    expect(within(outside).queryByRole('button')).not.toBeInTheDocument()
  })

  it('says when nobody reads the product through a request', () => {
    setup({ access: { grants: [], states: [], outside_platform: [] } })
    expect(screen.getByText('No one reads this product through a request yet')).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Outside the platform' })).not.toBeInTheDocument()
  })

  it('is shown to a Platform Admin', () => {
    setup({ role: 'PLATFORM_ADMIN', memberOf: [] })
    expect(screen.getByRole('listitem', { name: 'ana' })).toBeInTheDocument()
  })

  it('is hidden from anyone outside the producing domain', () => {
    const { container } = setup({ memberOf: ['d2'] })
    expect(container).toBeEmptyDOMElement()
    expect(vi.mocked(useProductAccess).mock.calls[0][1]).toBe(false)
  })
})

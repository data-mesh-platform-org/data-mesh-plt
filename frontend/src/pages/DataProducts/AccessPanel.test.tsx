import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import AccessPanel from './AccessPanel'
import { useDecideAccessRequest, useProductAccess } from '../../hooks/useAccess'
import { useUserDomains } from '../../hooks/useProfile'
import { useAuth } from '../../contexts/AuthContext'
import { makeAccessRequest, makeProduct, makeUser, makeUserDomain } from '../../test/fixtures'
import type { ProductAccess, User } from '../../types'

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
  outside_platform: [
    { securable: 'dev', principal: 'dmplt-readers', privilege: 'SELECT' },
    { securable: 'pre', principal: 'dmplt-readers', privilege: 'SELECT' },
  ],
}

function setup({ role = 'USER' as User['role'], domains = [makeUserDomain('owner')], access = ACCESS } = {}) {
  mutateAsync = vi.fn().mockResolvedValue({})
  vi.mocked(useAuth).mockReturnValue({ user: makeUser({ id: 'u9', username: 'olga', role }) } as never)
  vi.mocked(useUserDomains).mockReturnValue({ data: domains } as never)
  vi.mocked(useProductAccess).mockReturnValue({ data: access, isLoading: false } as never)
  vi.mocked(useDecideAccessRequest).mockReturnValue({ mutateAsync, isPending: false } as never)
  return render(<AccessPanel product={product} />)
}

/** A port's section, opened to who reads it. */
function openPort(name: string) {
  const port = screen.getByRole('region', { name })
  fireEvent.click(within(port).getByRole('button', { expanded: false }))
  return port
}

/** The row of a grantee in an open port, opened to its details. */
function openRow(name: string) {
  const row = screen.getByRole('listitem', { name })
  fireEvent.click(within(row).getByRole('button', { expanded: false }))
  return row
}

const readers = () => screen.getAllByRole('listitem').map((row) => row.getAttribute('aria-label'))

/** One port that `count` people read, reader-0 onwards. */
function manyReaders(count: number): ProductAccess {
  const grants = Array.from({ length: count }, (_, i) =>
    makeAccessRequest({ id: `r${i}`, port_name: 'exposicao', status: 'approved', grantee_label: `reader-${i}`, expires_at: null }),
  )
  return { grants, states: [], outside_platform: [] }
}

beforeEach(() => vi.clearAllMocks())

describe('AccessPanel', () => {
  it('keeps the ports closed, each with how many read it and what needs attention', () => {
    setup()
    const exposicao = screen.getByRole('region', { name: 'exposicao' })
    expect(within(exposicao).getByRole('button', { expanded: false })).toHaveTextContent(/exposicao\s*1\s*1 expiring soon/)
    expect(screen.getByRole('region', { name: 'alerta' })).not.toHaveTextContent('expiring')
    expect(screen.queryByRole('listitem')).not.toBeInTheDocument()
  })

  it('counts who has no account and whose access failed', () => {
    const state = { ...ACCESS.grants[0].states[0], securable: 'dev.a.b' }
    const grant = (id: string, result: 'no_databricks_principal' | 'error') =>
      makeAccessRequest({ id, port_name: 'exposicao', status: 'approved', expires_at: null, states: [{ ...state, result }] })
    const grants = [grant('r1', 'error'), grant('r2', 'no_databricks_principal'), grant('r3', 'no_databricks_principal')]
    setup({ access: { grants, states: [], outside_platform: [] } })
    expect(screen.getByRole('region', { name: 'exposicao' })).toHaveTextContent('1 failed · 2 without account')
  })

  it('opens the port of a product that has only one', () => {
    setup({ access: manyReaders(2) })
    expect(readers()).toEqual(['reader-0', 'reader-1'])
  })

  it('lists who reads each port, one short row each', () => {
    setup()
    const exposicao = openPort('exposicao')
    const ana = within(exposicao).getByRole('listitem', { name: 'ana' })
    expect(ana).toHaveTextContent('Waiting for 1 table')
    expect(within(ana).queryByText(/approved by/)).not.toBeInTheDocument()
    expect(within(ana).queryByRole('button', { name: 'Revoke' })).not.toBeInTheDocument()
    const alerta = openPort('alerta')
    expect(within(alerta).getByRole('listitem', { name: 'Cobranca (domain)' })).toBeInTheDocument()
  })

  it('lists first who needs attention, then the domains, then the people', () => {
    const access = manyReaders(2)
    const [ana, cobranca] = ACCESS.grants
    access.grants.push({ ...cobranca, port_name: 'exposicao', grantee_label: 'Tesouraria' }, { ...ana, grantee_label: 'zoe' })
    setup({ access })
    expect(readers()).toEqual(['zoe', 'Tesouraria (domain)', 'reader-0', 'reader-1'])
  })

  it('warns on the row when the access is about to expire', () => {
    setup()
    openPort('exposicao')
    openPort('alerta')
    expect(screen.getByRole('listitem', { name: 'ana' })).toHaveTextContent('Expires in 9 days')
    expect(screen.getByRole('listitem', { name: 'Cobranca (domain)' })).not.toHaveTextContent('No expiry')
  })

  it('opens a row to since when, approved by whom, until when and each table', () => {
    setup()
    openPort('exposicao')
    openPort('alerta')
    const ana = openRow('ana')
    expect(within(ana).getByText(/since 2026-11-02/)).toBeInTheDocument()
    expect(within(ana).getByText(/approved by olga/)).toBeInTheDocument()
    expect(within(ana).getByText('waiting for table dev.risco_exposicao.exposicao')).toBeInTheDocument()
    expect(within(openRow('Cobranca (domain)')).getByText('No expiry')).toBeInTheDocument()
    fireEvent.click(within(ana).getByRole('button', { expanded: true }))
    expect(within(ana).queryByText(/approved by olga/)).not.toBeInTheDocument()
  })

  it('offers a search only in a long list', () => {
    const { unmount } = setup({ access: manyReaders(8) })
    expect(screen.queryByRole('searchbox')).not.toBeInTheDocument()
    unmount()
    setup({ access: manyReaders(9) })
    expect(screen.getByRole('searchbox', { name: 'Find a person or domain' })).toBeInTheDocument()
  })

  it('finds a reader by part of the name', () => {
    setup({ access: manyReaders(12) })
    const search = screen.getByRole('searchbox')
    fireEvent.change(search, { target: { value: 'READER-1' } })
    expect(readers()).toEqual(['reader-1', 'reader-10', 'reader-11'])
    fireEvent.change(search, { target: { value: 'zeca' } })
    expect(screen.queryByRole('listitem')).not.toBeInTheDocument()
    expect(screen.getByText('No one by that name')).toBeInTheDocument()
  })

  it('shows everyone again when a searched list becomes short', () => {
    const { rerender } = setup({ access: manyReaders(9) })
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'reader-8' } })
    vi.mocked(useProductAccess).mockReturnValue({ data: manyReaders(8), isLoading: false } as never)
    rerender(<AccessPanel product={product} />)
    expect(readers()).toHaveLength(8)
  })

  it('gives the whole of a name too long for its row', () => {
    const name = 'maria.fernanda.albuquerque.vasconcelos@consultoria.parceira.exemplo.com'
    const access = manyReaders(1)
    access.grants[0].grantee_label = name
    setup({ access })
    // Cut while the row is closed: on hover, and in full once it is open.
    expect(screen.getByText(name)).toHaveAttribute('title', name)
    expect(screen.getByText(name)).toHaveClass('truncate', 'group-aria-expanded:whitespace-normal')
  })

  it('revokes a grant once confirmed', async () => {
    setup()
    openPort('exposicao')
    const ana = openRow('ana')
    fireEvent.click(within(ana).getByRole('button', { name: 'Revoke' }))
    const dialog = screen.getByRole('dialog')
    expect(dialog).toHaveTextContent('ana will no longer read')
    expect(mutateAsync).not.toHaveBeenCalled()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Revoke' }))
    await waitFor(() => expect(mutateAsync).toHaveBeenCalledWith({ id: 'r1', action: 'revoke' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it.each(['steward', 'member'] as const)('shows a %s who reads it, without Revoke', (role) => {
    setup({ domains: [makeUserDomain(role)] })
    openPort('exposicao')
    const ana = openRow('ana')
    expect(within(ana).getByText(/approved by olga/)).toBeInTheDocument()
    expect(within(ana).queryByRole('button', { name: 'Revoke' })).not.toBeInTheDocument()
  })

  it('keeps a grant when revoking is cancelled', () => {
    setup()
    openPort('exposicao')
    fireEvent.click(within(openRow('ana')).getByRole('button', { name: 'Revoke' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(mutateAsync).not.toHaveBeenCalled()
  })

  it('shows why revoking failed, in the dialog', async () => {
    setup()
    mutateAsync.mockRejectedValue(new Error('This access already ended'))
    openPort('exposicao')
    fireEvent.click(within(openRow('ana')).getByRole('button', { name: 'Revoke' }))
    const dialog = screen.getByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Revoke' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('This access already ended')
  })

  it('keeps access outside the platform closed, with how many hold it', () => {
    setup()
    const outside = screen.getByRole('region', { name: 'Outside the platform' })
    expect(within(outside).getByRole('button', { expanded: false })).toHaveTextContent('1')
    expect(outside).not.toHaveTextContent('dmplt-readers')
  })

  it('opens access outside the platform, one entry per principal, read-only', () => {
    setup()
    const outside = screen.getByRole('region', { name: 'Outside the platform' })
    fireEvent.click(within(outside).getByRole('button'))
    expect(within(outside).getAllByRole('listitem')).toHaveLength(1)
    expect(outside).toHaveTextContent('dmplt-readers')
    expect(outside).toHaveTextContent('SELECT on dev, pre')
    expect(outside).toHaveTextContent('without a request approved here')
    expect(within(outside).queryByRole('button', { name: /Revoke/ })).not.toBeInTheDocument()
  })

  it('says when nobody reads the product through a request', () => {
    setup({ access: { grants: [], states: [], outside_platform: [] } })
    expect(screen.getByText('No one reads this product through a request yet')).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Outside the platform' })).not.toBeInTheDocument()
  })

  it('is shown to a Platform Admin', () => {
    setup({ role: 'PLATFORM_ADMIN', domains: [] })
    openPort('exposicao')
    expect(within(openRow('ana')).getByRole('button', { name: 'Revoke' })).toBeInTheDocument()
  })

  it('is hidden from anyone outside the producing domain', () => {
    const { container } = setup({ domains: [makeUserDomain('owner', { id: 'd2' })] })
    expect(container).toBeEmptyDOMElement()
    expect(vi.mocked(useProductAccess).mock.calls[0][1]).toBe(false)
  })
})

import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import RequestAccessModal from './RequestAccessModal'
import { useAccessTerms, useRequestAccess } from '../../hooks/useAccess'
import { useUserDomains } from '../../hooks/useProfile'
import { useAuth } from '../../contexts/AuthContext'
import { makeAccessRequest, makeDomain, makeMember, makeUser, makeUserDomain } from '../../test/fixtures'
import type { AccessTerms, DomainWithMembers, User } from '../../types'

let catalog: DomainWithMembers[] = []
vi.mock('../../hooks/useDomains', () => ({ useAllDomains: () => ({ data: catalog }) }))

vi.mock('../../hooks/useAccess', () => ({ useAccessTerms: vi.fn(), useRequestAccess: vi.fn() }))
vi.mock('../../hooks/useProfile', () => ({ useUserDomains: vi.fn() }))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }))

const TERMS: AccessTerms = {
  roles: [
    { name: 'analyst', access: 'read', requestable: true, first_level_approvers: 'CRO' },
    { name: 'loader', access: 'write', requestable: false, first_level_approvers: '' },
  ],
  terms: { usage: 'Credit risk reporting only.', limitations: 'No export outside the bank.', version: '1.2.0' },
  tables: ['dev.risco_exposicao.exposicao', 'pre.risco_exposicao.exposicao', 'pro.risco_exposicao.exposicao'],
}
const DOMAINS = [
  makeUserDomain('owner', { id: 'd2', name: 'Cobranca' }),
  makeUserDomain('steward', { id: 'd3', name: 'Vendas' }),
  makeUserDomain('member', { id: 'd4', name: 'Pessoas' }),
]

let mutateAsync: ReturnType<typeof vi.fn>

function setup({
  terms = TERMS,
  role = 'USER',
  domains = DOMAINS,
  presetDomainId,
  renews,
  error,
}: {
  terms?: AccessTerms
  role?: User['role']
  domains?: typeof DOMAINS
  presetDomainId?: string
  renews?: ReturnType<typeof makeAccessRequest>
  error?: Error
} = {}) {
  mutateAsync = error ? vi.fn().mockRejectedValue(error) : vi.fn().mockResolvedValue({})
  vi.mocked(useAccessTerms).mockReturnValue({ data: terms, isLoading: false } as never)
  vi.mocked(useRequestAccess).mockReturnValue({ mutateAsync, isPending: false } as never)
  vi.mocked(useUserDomains).mockReturnValue({ data: domains } as never)
  vi.mocked(useAuth).mockReturnValue({ user: makeUser({ role }) } as never)
  const onClose = vi.fn()
  render(
    <RequestAccessModal
      open
      onClose={onClose}
      productId="p1"
      productName="Exposicao Credito"
      producingDomain="Risco"
      port="exposicao"
      presetDomainId={presetDomainId}
      renews={renews}
    />,
  )
  return onClose
}

const request = () => screen.getByRole('button', { name: 'Request' })

beforeEach(() => {
  vi.clearAllMocks()
  catalog = [makeDomain({ name: 'Risco', members: [makeMember('owner', 'u5')] })]
})

describe('RequestAccessModal', () => {
  it('names the port and the product', () => {
    setup()
    expect(screen.getByText('exposicao · Exposicao Credito (Risco)')).toBeInTheDocument()
  })

  it('says when the port opens no table', () => {
    setup({ terms: { ...TERMS, tables: [] } })
    expect(screen.getByText('This port gives read access to no table')).toBeInTheDocument()
    expect(screen.queryByRole('list', { name: 'Read access in Databricks to' })).not.toBeInTheDocument()
  })

  it('says which tables will be read, and that they are in Databricks', () => {
    setup()
    const tables = screen.getByRole('list', { name: 'Read access in Databricks to' })
    expect(within(tables).getAllByRole('listitem')).toHaveLength(1)
    expect(tables).toHaveTextContent('risco_exposicao.exposicao')
    expect(tables).toHaveTextContent('dev, pre, pro')
    expect(screen.getByText('Read access in Databricks to').querySelector('svg')).toBeInTheDocument()
  })

  it('offers the roles of the contract, with the ones that do not read disabled', () => {
    setup()
    const options = screen.getAllByRole('option') as HTMLOptionElement[]
    const roles = options.filter((o) => ['analyst', 'loader (write)'].includes(o.textContent ?? ''))
    expect(roles.map((o) => [o.textContent, o.disabled])).toEqual([
      ['analyst', false],
      ['loader (write)', true],
    ])
  })

  it('names the approver and the approvers the contract lists', () => {
    setup()
    expect(screen.getByText('Approver: owner of Risco · contract lists "CRO"')).toBeInTheDocument()
  })

  it('names a platform admin as the approver when the domain has no Owner', () => {
    catalog = [makeDomain({ name: 'Risco', members: [] })]
    setup()
    expect(screen.getByText('Approver: a platform admin, since Risco has no owner · contract lists "CRO"')).toBeInTheDocument()
  })

  it('needs the terms accepted before it requests', async () => {
    const onClose = setup()
    expect(screen.getByText('Terms of use (contract v1.2.0)')).toBeInTheDocument()
    expect(screen.getByText('Credit risk reporting only.')).toBeInTheDocument()
    expect(screen.getByText('No export outside the bank.')).toBeInTheDocument()
    expect(request()).toBeDisabled()
    fireEvent.click(screen.getByLabelText('I accept these terms'))
    fireEvent.change(screen.getByLabelText('Reason'), { target: { value: 'Monthly report' } })
    fireEvent.click(request())
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(mutateAsync).toHaveBeenCalledWith({
      productId: 'p1',
      port: 'exposicao',
      body: { grantee: 'me', role: 'analyst', reason: 'Monthly report', accept_terms_version: '1.2.0', renews: null },
    })
  })

  it('says when the contract states no terms', async () => {
    setup({ terms: { roles: [{ name: 'read', access: 'read', requestable: true, first_level_approvers: '' }], terms: null, tables: [] } })
    expect(screen.getByText('The contract states no terms of use')).toBeInTheDocument()
    expect(screen.getByText('Approver: owner of Risco')).toBeInTheDocument()
    fireEvent.click(request())
    await waitFor(() => expect(mutateAsync).toHaveBeenCalled())
    expect(mutateAsync.mock.calls[0][0].body.accept_terms_version).toBeNull()
  })

  it('requests for one of the domains the caller is Owner or Steward of', async () => {
    setup({ terms: { ...TERMS, terms: null } })
    fireEvent.click(screen.getByLabelText('My domain'))
    const select = screen.getByLabelText('Domain') as HTMLSelectElement
    expect(Array.from(select.options).map((o) => o.textContent)).toEqual(['Cobranca', 'Vendas'])
    fireEvent.change(select, { target: { value: 'd3' } })
    fireEvent.click(request())
    await waitFor(() => expect(mutateAsync).toHaveBeenCalled())
    expect(mutateAsync.mock.calls[0][0].body.grantee).toEqual({ domain_id: 'd3' })
  })

  it('offers only "Me" to someone who is only a Member', () => {
    setup({ domains: [DOMAINS[2]] })
    expect(screen.getByLabelText('Me')).toBeChecked()
    expect(screen.queryByLabelText('My domain')).not.toBeInTheDocument()
  })

  it('offers a platform admin every domain they are in', () => {
    setup({ role: 'PLATFORM_ADMIN' })
    fireEvent.click(screen.getByLabelText('My domain'))
    const select = screen.getByLabelText('Domain') as HTMLSelectElement
    expect(Array.from(select.options).map((o) => o.textContent)).toEqual(['Cobranca', 'Vendas', 'Pessoas'])
  })

  it('starts on the preset domain, for an input port', async () => {
    setup({ terms: { ...TERMS, terms: null }, presetDomainId: 'd2' })
    expect(screen.getByLabelText('My domain')).toBeChecked()
    fireEvent.click(request())
    await waitFor(() => expect(mutateAsync).toHaveBeenCalled())
    expect(mutateAsync.mock.calls[0][0].body.grantee).toEqual({ domain_id: 'd2' })
  })

  it('links a renewal to the access it renews', async () => {
    setup({ terms: { ...TERMS, terms: null }, renews: makeAccessRequest({ id: 'r1', role: 'analyst' }) })
    fireEvent.click(request())
    await waitFor(() => expect(mutateAsync).toHaveBeenCalled())
    expect(mutateAsync.mock.calls[0][0].body.renews).toBe('r1')
  })

  it('shows why the platform refused', async () => {
    setup({ terms: { ...TERMS, terms: null }, error: new Error('A request for this port is already pending or approved') })
    fireEvent.click(request())
    expect(await screen.findByRole('alert')).toHaveTextContent('A request for this port is already pending or approved')
  })

  it('explains a contract that offers no read access, with no Request button', () => {
    setup({ terms: { ...TERMS, roles: [TERMS.roles[1]], terms: null } })
    expect(screen.getByText('This contract offers no read access')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Request' })).not.toBeInTheDocument()
  })
})

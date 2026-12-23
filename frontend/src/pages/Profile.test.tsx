import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, it, expect, vi } from 'vitest'
import Profile from './Profile'
import { useAuth } from '../contexts/AuthContext'
import { makeDomain, makeMember, makeUser, makeUserDomain } from '../test/fixtures'
import type { DomainWithMembers, User, UserDomain } from '../types'

let mine: UserDomain[] = []
let domains: DomainWithMembers[] = []
const create = vi.fn()
const update = vi.fn()

vi.mock('../contexts/AuthContext', () => ({ useAuth: vi.fn() }))
vi.mock('../hooks/useProfile', () => ({
  useUserDomains: () => ({ data: mine, isLoading: false }),
  useChangePassword: () => ({ mutateAsync: vi.fn(), isPending: false, isError: false, error: null }),
}))
vi.mock('../hooks/useDomains', () => ({
  useAllDomains: () => ({ data: domains, isLoading: false }),
  useCreateDomain: () => ({ mutateAsync: create, isPending: false }),
  useUpdateDomain: () => ({ mutateAsync: update, isPending: false }),
  useDeleteDomain: () => ({ mutateAsync: vi.fn(), isPending: false }),
}))
vi.mock('../hooks/useUsers', () => ({
  useUsers: () => ({ data: [makeUser({ id: 'u7', username: 'gil' })], isLoading: false }),
}))

function renderAs(role: User['role']) {
  vi.mocked(useAuth).mockReturnValue({ user: makeUser({ username: 'ana', role }) } as never)
  render(<Profile />)
}

function openDomains() {
  renderAs('PLATFORM_ADMIN')
  fireEvent.click(screen.getAllByRole('button', { name: 'Domains' })[0])
}

beforeEach(() => {
  mine = []
  domains = []
  create.mockReset().mockResolvedValue({})
  update.mockReset().mockResolvedValue({})
})

describe('Profile', () => {
  it('names the platform role: an admin or a user', () => {
    renderAs('PLATFORM_ADMIN')
    expect(screen.getByText('Platform admin')).toBeInTheDocument()
  })

  it('tells a user what they read, and that the rest comes from each domain', () => {
    renderAs('USER')
    expect(screen.getByText('User')).toBeInTheDocument()
    expect(screen.getByText('What else you may do depends on your role in each domain.')).toBeInTheDocument()
    expect(screen.getByText('View every published data contract')).toBeInTheDocument()
    expect(screen.getByText('View drafts you are invited to review')).toBeInTheDocument()
  })

  it.each([
    ['owner', 'Owner', 'Approves and deletes contracts, manages members and decides access requests'],
    ['steward', 'Steward', 'Creates and edits contracts and products, and submits contracts for review'],
    ['member', 'Member', 'Reads published contracts'],
  ] as const)('shows the role in each domain (%s)', (role, label, summary) => {
    mine = [makeUserDomain(role, { name: 'Sales' })]
    renderAs('USER')
    const row = within(screen.getByText('Sales').closest('li')!)
    expect(row.getByText(label)).toBeInTheDocument()
    expect(row.getByText(summary)).toBeInTheDocument()
  })
})

describe("the admin's domains", () => {
  it('lists every owner, and says when there is none', () => {
    domains = [
      makeDomain({ id: 'd1', name: 'Sales', members: [makeMember('owner', 'u1', 'alice'), makeMember('owner', 'u2', 'bob')] }),
      makeDomain({ id: 'd2', name: 'Risk', members: [makeMember('steward', 'u3', 'carl')] }),
    ]
    openDomains()
    expect(within(screen.getByRole('row', { name: /Sales/ })).getByText('alice, bob')).toBeInTheDocument()
    expect(within(screen.getByRole('row', { name: /Risk/ })).getByText('No owner')).toBeInTheDocument()
  })

  it('asks for the first owner when creating a domain', async () => {
    openDomains()
    fireEvent.click(screen.getByRole('button', { name: /New Domain/ }))
    const dialog = within(screen.getByRole('dialog'))
    fireEvent.change(dialog.getByLabelText('Name'), { target: { value: 'Risk' } })
    fireEvent.change(dialog.getByLabelText('Description'), { target: { value: 'Credit risk' } })
    expect(dialog.getByRole('button', { name: 'Create' })).toBeDisabled()
    fireEvent.change(dialog.getByLabelText('Owner'), { target: { value: 'gi' } })
    fireEvent.click(dialog.getByRole('button', { name: 'gil' }))
    fireEvent.click(dialog.getByRole('button', { name: 'Create' }))
    await waitFor(() => expect(create).toHaveBeenCalledWith({ name: 'Risk', description: 'Credit risk', owner_id: 'u7' }))
  })

  it('shows the schemas a new domain gets, and that their names stay', () => {
    openDomains()
    fireEvent.click(screen.getByRole('button', { name: /New Domain/ }))
    const dialog = within(screen.getByRole('dialog'))
    const type = (value: string) => fireEvent.change(dialog.getByLabelText('Name'), { target: { value } })
    expect(dialog.queryByRole('list', { name: 'Databricks schemas' })).not.toBeInTheDocument()
    type('???')
    expect(dialog.queryByRole('list', { name: 'Databricks schemas' })).not.toBeInTheDocument()
    type('Exposição de Crédito')
    const schemas = within(dialog.getByRole('list', { name: 'Databricks schemas' }))
    for (const layer of ['b', 's', 'g']) {
      expect(schemas.getByText(`${layer}_exposicao_de_credito`)).toBeInTheDocument()
    }
    expect(dialog.getByText(/These names do not change later/)).toBeInTheDocument()
  })

  it('changes only the name and description of a domain that exists', async () => {
    domains = [makeDomain({ members: [] })]
    openDomains()
    fireEvent.click(screen.getByRole('button', { name: /Edit/ }))
    const dialog = within(screen.getByRole('dialog'))
    expect(dialog.queryByLabelText('Owner')).not.toBeInTheDocument()
    fireEvent.change(dialog.getByLabelText('Name'), { target: { value: 'Retail' } })
    // Its schemas keep the names they have.
    expect(dialog.queryByRole('list', { name: 'Databricks schemas' })).not.toBeInTheDocument()
    fireEvent.click(dialog.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(update).toHaveBeenCalledWith({ id: 'd1', name: 'Retail', description: 'Sales domain' }))
  })
})

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import DataContractsList from './index'
import { makeContract, makeUser, makeUserDomain } from '../../test/fixtures'
import type { DataContract, User, UserDomain } from '../../types'

let role: User['role'] = 'USER'
let mine: UserDomain[] = []
let contracts: DataContract[] = []
const remove = vi.fn()

vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ user: makeUser({ role }) }) }))
vi.mock('../../hooks/useProfile', () => ({ useUserDomains: () => ({ data: mine }) }))
vi.mock('../../hooks/useDataContracts', () => ({
  useDataContracts: () => ({ data: contracts, isLoading: false, error: null }),
  useDeleteDataContract: () => ({ mutateAsync: remove, isPending: false, isError: false }),
}))

function renderList() {
  render(
    <MemoryRouter>
      <DataContractsList />
    </MemoryRouter>,
  )
}

function row(title: string) {
  return within(screen.getAllByText(title)[0].closest('tr')!)
}

beforeEach(() => {
  role = 'USER'
  mine = []
  remove.mockReset().mockResolvedValue(undefined)
  contracts = [
    makeContract({ id: 'c1', title: 'orders', domain_id: 'd1' }),
    makeContract({ id: 'c2', title: 'scores', domain_id: 'd2', domain: 'Risk' }),
  ]
})

describe('DataContractsList', () => {
  it.each(['owner', 'steward'] as const)('offers a new contract to the %s of some domain', (held) => {
    mine = [makeUserDomain(held)]
    renderList()
    expect(screen.getByRole('button', { name: 'New Contract' })).toBeInTheDocument()
  })

  it('offers no new contract to someone who is only a Member', () => {
    mine = [makeUserDomain('member')]
    renderList()
    expect(screen.queryByRole('button', { name: 'New Contract' })).not.toBeInTheDocument()
  })

  it('invites to create the first contract only who can', () => {
    contracts = []
    renderList()
    expect(screen.getByText('No data contracts yet')).toBeInTheDocument()
    expect(screen.queryByText('Create your first contract to get started.')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New Contract' })).not.toBeInTheDocument()
  })

  it('offers to delete a contract only to the Owners of its domain', async () => {
    mine = [makeUserDomain('owner', { id: 'd1' }), makeUserDomain('steward', { id: 'd2' })]
    renderList()
    expect(row('scores').queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument()
    fireEvent.click(row('orders').getByRole('button', { name: 'Delete' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(remove).toHaveBeenCalledWith('c1'))
  })

  it('offers a platform admin to delete any contract', () => {
    role = 'PLATFORM_ADMIN'
    renderList()
    expect(row('orders').getByRole('button', { name: 'Delete' })).toBeInTheDocument()
    expect(row('scores').getByRole('button', { name: 'Delete' })).toBeInTheDocument()
  })
})

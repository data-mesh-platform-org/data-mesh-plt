import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import DomainsList from './index'
import { useAuth } from '../../contexts/AuthContext'
import { del, get, patch } from '../../lib/api'
import { makeDomain, makeMember, makeUser } from '../../test/fixtures'
import type { User } from '../../types'

vi.mock('../../lib/api', () => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }))

beforeEach(() => {
  vi.mocked(get).mockReset().mockImplementation(async (path: string) =>
    path === '/users'
      ? []
      : [
          makeDomain({ members: [...makeDomain().members, makeMember('member', 'u5', 'dave')] }),
          makeDomain({ id: 'd2', name: 'Risco', members: [makeMember('member', 'u3', 'carol')] }),
        ],
  )
})

/** Opens Sales as this user: alice (u1) owns it, bob (u2) is a Steward, dave (u5) a Member. */
async function openSales(id: string, role: User['role'] = 'USER') {
  vi.mocked(useAuth).mockReturnValue({ user: makeUser({ id, role }) } as never)
  const client = new QueryClient({ defaultOptions: { queries: { retry: 2, retryDelay: 1 } } })
  render(
    <QueryClientProvider client={client}>
      <DomainsList />
    </QueryClientProvider>,
  )
  fireEvent.click((await screen.findAllByTestId('domain-card'))[0])
  return client
}

// The panel is in the page twice, for wide and for narrow screens.
const adds = () => screen.queryAllByRole('button', { name: 'Add' }).length > 0
const edits = () => screen.queryAllByRole('button', { name: 'Edit Domain Info' }).length > 0
const listed = () => screen.queryAllByText(/^Members \(/).length > 0

describe('DomainsList', () => {
  it.each([
    ['a platform admin', 'u9', 'PLATFORM_ADMIN', { listed: true, adds: true, edits: true }],
    ['an Owner', 'u1', 'USER', { listed: true, adds: true, edits: true }],
    ['a Steward', 'u2', 'USER', { listed: true, adds: false, edits: false }],
    ['a Member', 'u5', 'USER', { listed: true, adds: false, edits: false }],
    ['someone outside', 'u9', 'USER', { listed: false, adds: false, edits: false }],
  ] as const)('shows %s what they may do', async (_, id, role, expected) => {
    await openSales(id, role)
    expect({ listed: listed(), adds: adds(), edits: edits() }).toEqual(expected)
  })

  it("lists the domain's own schemas, whatever its name is now", async () => {
    vi.mocked(get).mockImplementation(async (path: string) =>
      path === '/users' ? [] : [makeDomain({ name: 'Sales', schema_name: 'vendas' })],
    )
    await openSales('u9')
    const schemas = within(screen.getAllByRole('list', { name: 'Databricks schemas' })[0])
    expect(schemas.getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      'Bronzeb_vendas',
      'Silvers_vendas',
      'Goldg_vendas',
    ])
  })

  it('counts and filters the domains by the role in each', async () => {
    await openSales('u2')
    const tabs = (name: string) => screen.queryAllByRole('button', { name })
    expect(tabs('Steward (1)')).not.toHaveLength(0)
    expect(tabs('Owner (0)')).toHaveLength(0)
    fireEvent.click(tabs('Steward (1)')[0])
    expect(screen.getAllByTestId('domain-card').map((card) => card.dataset.access)).toEqual(['steward'])
  })

  it('lists every Owner of the open domain', async () => {
    const members = [makeMember('owner', 'u1', 'alice'), makeMember('owner', 'u4', 'erin'), makeMember('member', 'u5', 'dave')]
    vi.mocked(get).mockResolvedValue([makeDomain({ members })])
    await openSales('u9')
    const [owners] = screen.getAllByRole('list', { name: 'Owners' })
    expect(within(owners).getAllByRole('listitem').map((row) => row.textContent)).toEqual([
      expect.stringMatching(/alice$/),
      expect.stringMatching(/erin$/),
    ])
    expect(screen.queryByText('No owner')).not.toBeInTheDocument()
  })

  it('says when the open domain has no Owner', async () => {
    vi.mocked(get).mockResolvedValue([makeDomain({ members: [makeMember('steward', 'u2', 'bob')] })])
    await openSales('u9')
    expect(screen.getAllByText('No owner')).not.toHaveLength(0)
    expect(screen.queryByRole('list', { name: 'Owners' })).not.toBeInTheDocument()
  })

  it('shows only the members of the domain that is open', async () => {
    await openSales('u9', 'PLATFORM_ADMIN')
    expect(screen.getAllByText('bob')).not.toHaveLength(0)
    fireEvent.click(screen.getAllByTestId('domain-card')[1])
    expect(screen.getAllByText('carol')).not.toHaveLength(0)
    expect(screen.queryByText('bob')).not.toBeInTheDocument()
  })

  it('keeps the page and the reason when the API goes down', async () => {
    const client = await openSales('u9', 'PLATFORM_ADMIN')
    const down = new Error('HTTP error 503')
    vi.mocked(get).mockRejectedValue(down)
    vi.mocked(del).mockRejectedValue(down)
    fireEvent.click(screen.getAllByRole('button', { name: 'Remove bob' })[0])
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Remove' }))
    // The list is read again after the failure; wait until that gave up too.
    await waitFor(() => expect(client.getQueryState(['domains'])?.status).toBe('error'))
    expect(within(screen.getByRole('dialog')).getByRole('alert')).toHaveTextContent('HTTP error 503')
    expect(screen.getAllByRole('button', { name: 'Remove bob' })).not.toHaveLength(0)
  })

  it('says when the domains could not be read at all', async () => {
    vi.mocked(get).mockRejectedValue(new Error('HTTP error 503'))
    vi.mocked(useAuth).mockReturnValue({ user: makeUser() } as never)
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <DomainsList />
      </QueryClientProvider>,
    )
    expect(await screen.findByText(/Failed to load domains/)).toHaveTextContent('HTTP error 503')
  })

  it('does not carry a refusal from one domain to the next', async () => {
    await openSales('u9', 'PLATFORM_ADMIN')
    vi.mocked(patch).mockRejectedValue(new Error('Member not found'))
    fireEvent.change(screen.getAllByRole('combobox', { name: 'Role of bob' })[0], { target: { value: 'member' } })
    expect(await screen.findByRole('alert')).toHaveTextContent('Member not found')
    fireEvent.click(screen.getAllByTestId('domain-card')[1])
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
})

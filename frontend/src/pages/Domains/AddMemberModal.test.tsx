import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AddMemberModal from './AddMemberModal'
import { get, post } from '../../lib/api'
import { makeDomain, makeMember, makeUser } from '../../test/fixtures'
import type { DomainWithMembers } from '../../types'

vi.mock('../../lib/api', () => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }))

// In Sales, alice (u1) and bob (u2) are members already; two people are called carol.
const USERS = [
  makeUser(),
  makeUser({ id: 'u2', username: 'bob', email: 'bob@example.com' }),
  makeUser({ id: 'u3', username: 'carol', email: 'carol.risco@example.com' }),
  makeUser({ id: 'u4', username: 'carol', email: 'carol.vendas@example.com' }),
]
const REFUSED = 'This person is already a member of this domain'

const onClose = vi.fn()
const client = () => new QueryClient({ defaultOptions: { queries: { retry: false } } })

beforeEach(() => {
  onClose.mockReset()
  vi.mocked(get).mockReset().mockResolvedValue(USERS)
  vi.mocked(post).mockReset().mockResolvedValue({})
})

async function setup(domain: DomainWithMembers = makeDomain()) {
  const queries = client()
  const ui = (open: boolean, shown = domain) => (
    <QueryClientProvider client={queries}>
      <AddMemberModal domain={shown} open={open} onClose={onClose} />
    </QueryClientProvider>
  )
  const { rerender } = render(ui(true))
  await screen.findAllByRole('option')
  return {
    show: (open: boolean, shown?: DomainWithMembers) => rerender(ui(open, shown)),
    invalidated: vi.spyOn(queries, 'invalidateQueries'),
  }
}

const options = () => screen.getAllByRole('option').map((o) => o.textContent)
const search = (text: string) =>
  fireEvent.change(screen.getByRole('textbox', { name: 'Search users' }), { target: { value: text } })
const pick = (name: RegExp) => fireEvent.click(screen.getByRole('option', { name }))
const submit = () => screen.getByRole('button', { name: 'Add Member' })

describe('AddMemberModal', () => {
  it('offers everyone but the current members', async () => {
    await setup()
    expect(options()).toEqual([
      'carolcarol.risco@example.com',
      'carolcarol.vendas@example.com',
    ])
  })

  it('finds a person by name or by email, whatever the case', async () => {
    await setup()
    search('CAROL')
    expect(options()).toHaveLength(2)
    search('Vendas@')
    expect(options()).toEqual(['carolcarol.vendas@example.com'])
    search('nobody')
    expect(screen.getByText('No users found.')).toBeInTheDocument()
  })

  it('starts at Member, and offers Steward and Owner', async () => {
    await setup()
    const roles = ['Member', 'Steward', 'Owner'].map((name) => screen.getByRole('button', { name }))
    expect(roles.map((r) => r.getAttribute('aria-pressed'))).toEqual(['true', 'false', 'false'])
  })

  it('sends the picked person and role, then closes', async () => {
    await setup()
    expect(submit()).toBeDisabled()
    pick(/carol\.vendas@/)
    fireEvent.click(screen.getByRole('button', { name: 'Owner' }))
    fireEvent.click(submit())
    await waitFor(() => expect(onClose).toHaveBeenCalledOnce())
    expect(post).toHaveBeenCalledExactlyOnceWith('/domains/d1/members', { user_id: 'u4', role: 'owner' })
  })

  it('stays open with the reason when refused, and reads the domains again', async () => {
    vi.mocked(post).mockRejectedValue(new Error(REFUSED))
    const { invalidated } = await setup()
    pick(/carol\.risco@/)
    fireEvent.click(submit())
    expect(await screen.findByRole('alert')).toHaveTextContent(REFUSED)
    expect(onClose).not.toHaveBeenCalled()
    expect(invalidated).toHaveBeenCalledWith({ queryKey: ['domains'] })
  })

  it('forgets the picked person once the list shows them as a member', async () => {
    const { show } = await setup()
    pick(/carol\.risco@/)
    expect(submit()).toBeEnabled()
    show(true, makeDomain({ members: [makeMember('member', 'u3', 'carol')] }))
    expect(submit()).toBeDisabled()
  })

  it('opens again without the last error, search or choice', async () => {
    vi.mocked(post).mockRejectedValue(new Error(REFUSED))
    const { show } = await setup()
    search('carol.risco')
    pick(/carol/)
    fireEvent.click(submit())
    await screen.findByRole('alert')
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(onClose).toHaveBeenCalledOnce()
    show(false)
    show(true)
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument())
    expect(options()).toHaveLength(2)
    expect(submit()).toBeDisabled()
  })

  it('keeps a new choice when an add that was cancelled ends later', async () => {
    let finish: (value: unknown) => void = () => {}
    vi.mocked(post).mockReturnValue(new Promise((resolve) => { finish = resolve }))
    const { show, invalidated } = await setup()
    pick(/carol\.risco@/)
    fireEvent.click(submit())
    await waitFor(() => expect(post).toHaveBeenCalledOnce())
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    show(false)
    show(true)
    pick(/carol\.vendas@/)
    finish({})
    await waitFor(() => expect(invalidated).toHaveBeenCalledWith({ queryKey: ['domains'] }))
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(onClose).toHaveBeenCalledOnce() // the Cancel, and nothing else
    expect(screen.getByRole('option', { name: /carol\.vendas@/ })).toHaveAttribute('aria-selected', 'true')
  })

  it('says when the users could not be read', async () => {
    vi.mocked(get).mockRejectedValue(new Error('down'))
    render(
      <QueryClientProvider client={client()}>
        <AddMemberModal domain={makeDomain()} open onClose={onClose} />
      </QueryClientProvider>,
    )
    expect(await screen.findByText('Failed to load users.')).toBeInTheDocument()
  })
})

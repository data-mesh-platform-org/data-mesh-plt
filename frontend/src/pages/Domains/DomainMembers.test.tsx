import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import DomainMembers from './DomainMembers'
import { useAllDomains } from '../../hooks/useDomains'
import { del, get, patch, post } from '../../lib/api'
import { makeDomain, makeUser } from '../../test/fixtures'
import type { DomainMember } from '../../types'

vi.mock('../../lib/api', () => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn() }))

const BOB: DomainMember = { user_id: 'u2', username: 'bob', role: 'member' }
const CAROL: DomainMember = { user_id: 'u3', username: 'carol', role: 'owner' }

// What the API holds: the mocked calls change it, and the list reads it back.
let stored: DomainMember[]

beforeEach(() => {
  stored = [BOB, CAROL]
  vi.mocked(get).mockReset().mockImplementation(async (path: string) =>
    path === '/users'
      ? [makeUser(), makeUser({ id: 'u4', username: 'dave', email: 'dave@example.com' })]
      : [makeDomain({ name: 'Risco', members: stored })],
  )
  vi.mocked(post).mockReset()
  vi.mocked(patch).mockReset()
  vi.mocked(del).mockReset()
})

function Host({ canManage }: { canManage: boolean }) {
  const { data = [] } = useAllDomains()
  return data[0] ? <DomainMembers domain={data[0]} canManage={canManage} /> : null
}

async function setup(canManage = true) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <Host canManage={canManage} />
    </QueryClientProvider>,
  )
  await screen.findByText('bob')
}

const roleOf = (name: string) => screen.getByRole('combobox', { name: `Role of ${name}` })

async function askToRemoveBob() {
  fireEvent.click(screen.getByRole('button', { name: 'Remove bob' }))
  return screen.findByRole('dialog', { name: 'Remove member' })
}

describe('DomainMembers', () => {
  it('lists each member once with their role', async () => {
    await setup(false)
    expect(screen.getByText('Members (2)')).toBeInTheDocument()
    expect(screen.getAllByRole('listitem').map((row) => row.textContent)).toEqual([
      expect.stringMatching(/bobMember$/),
      expect.stringMatching(/carolOwner$/),
    ])
  })

  it('says when a domain has no members', async () => {
    vi.mocked(get).mockResolvedValue([makeDomain({ members: [] })])
    render(
      <QueryClientProvider client={new QueryClient()}>
        <Host canManage={false} />
      </QueryClientProvider>,
    )
    expect(await screen.findByText('No members yet.')).toBeInTheDocument()
  })

  it('offers no add, role or remove control to a reader', async () => {
    await setup(false)
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument()
  })

  it('shows someone just added, once', async () => {
    vi.mocked(post).mockImplementation(async () => {
      stored = [...stored, { user_id: 'u4', username: 'dave', role: 'member' }]
    })
    await setup()
    fireEvent.click(screen.getByRole('button', { name: 'Add' }))
    fireEvent.click(await screen.findByRole('option', { name: /dave/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Add Member' }))
    expect(await screen.findByText('Members (3)')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(screen.getAllByText('dave')).toHaveLength(1)
  })

  it('offers Member, Steward and Owner', async () => {
    await setup()
    const options = within(roleOf('bob')).getAllByRole('option')
    expect(options.map((o) => o.textContent)).toEqual(['Member', 'Steward', 'Owner'])
  })

  it('changes a role', async () => {
    vi.mocked(patch).mockImplementation(async () => {
      stored = [{ ...BOB, role: 'steward' }, CAROL]
    })
    await setup()
    expect(roleOf('bob')).toHaveValue('member')
    fireEvent.change(roleOf('bob'), { target: { value: 'steward' } })
    await waitFor(() => expect(roleOf('bob')).toHaveValue('steward'))
    expect(patch).toHaveBeenCalledExactlyOnceWith('/domains/d1/members/u2', { role: 'steward' })
    expect(roleOf('carol')).toHaveValue('owner')
  })

  it('locks every role while one is being saved, so no failure goes unseen', async () => {
    let fail: (reason: Error) => void = () => {}
    vi.mocked(patch).mockReturnValue(new Promise((_, reject) => { fail = reject }))
    await setup()
    fireEvent.change(roleOf('bob'), { target: { value: 'steward' } })
    await waitFor(() => expect(roleOf('bob')).toBeDisabled())
    expect(roleOf('carol')).toBeDisabled()
    fail(new Error('HTTP error 503'))
    expect(await screen.findByRole('alert')).toHaveTextContent('HTTP error 503')
    expect(roleOf('carol')).toBeEnabled()
  })

  it('shows why a role change failed, and reads the list again', async () => {
    vi.mocked(patch).mockImplementation(async () => {
      stored = [CAROL]
      throw new Error('Member not found')
    })
    await setup()
    fireEvent.change(roleOf('bob'), { target: { value: 'steward' } })
    expect(await screen.findByRole('alert')).toHaveTextContent('Member not found')
    await waitFor(() => expect(screen.queryByText('bob')).not.toBeInTheDocument())
  })

  it('asks before removing, and says what they lose', async () => {
    await setup()
    const dialog = await askToRemoveBob()
    expect(dialog).toHaveTextContent(
      "bob will no longer be a member of Risco, nor read its products' tables through it." +
        ' Access requests already approved for them stay.',
    )
    expect(del).not.toHaveBeenCalled()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(del).not.toHaveBeenCalled()
  })

  it('takes a removed member off the list', async () => {
    vi.mocked(del).mockImplementation(async () => {
      stored = [CAROL]
    })
    await setup()
    fireEvent.click(within(await askToRemoveBob()).getByRole('button', { name: 'Remove' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(del).toHaveBeenCalledExactlyOnceWith('/domains/d1/members/u2')
    expect(screen.getByText('Members (1)')).toBeInTheDocument()
    expect(screen.queryByText('bob')).not.toBeInTheDocument()
  })

  it('keeps the only Owner, and says why', async () => {
    const refused = "This is the domain's only Owner. Name another one first."
    vi.mocked(del).mockRejectedValue(new Error(refused))
    await setup()
    fireEvent.click(screen.getByRole('button', { name: 'Remove carol' }))
    const dialog = await screen.findByRole('dialog', { name: 'Remove member' })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Remove' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(refused)
    expect(roleOf('carol')).toHaveValue('owner')
  })

  it('keeps the dialog open when removing fails, and forgets the error once closed', async () => {
    vi.mocked(del).mockRejectedValue(new Error('HTTP error 503'))
    await setup()
    const dialog = await askToRemoveBob()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Remove' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('HTTP error 503')
    expect(screen.getByRole('button', { name: 'Remove bob' })).toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(within(await askToRemoveBob()).queryByRole('alert')).not.toBeInTheDocument()
  })
})

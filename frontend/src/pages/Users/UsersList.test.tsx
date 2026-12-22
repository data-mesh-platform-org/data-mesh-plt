import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import UsersList from './index'
import { useUsers, useCreateUser, useUpdateUser, useDeleteUser } from '../../hooks/useUsers'
import { useAuth } from '../../contexts/AuthContext'
import { makeUser } from '../../test/fixtures'

vi.mock('../../hooks/useUsers', () => ({
  useUsers: vi.fn(),
  useCreateUser: vi.fn(),
  useUpdateUser: vi.fn(),
  useDeleteUser: vi.fn(),
}))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }))

const ana = makeUser({ id: 'u1', username: 'ana', email: 'ana@example.com', role: 'USER' })
const bruno = makeUser({ id: 'u2', username: 'bruno', email: 'bruno@example.com', role: 'PLATFORM_ADMIN' })

let update: ReturnType<typeof vi.fn>

function mutation(over = {}) {
  return { mutateAsync: vi.fn().mockResolvedValue({}), isPending: false, isError: false, error: null, ...over } as never
}

function signedInAs(role: string) {
  vi.mocked(useAuth).mockReturnValue({ user: { ...ana, role } } as never)
  render(
    <MemoryRouter>
      <UsersList />
    </MemoryRouter>,
  )
  return within(screen.getByRole('table'))
}

beforeEach(() => {
  update = vi.fn().mockResolvedValue({})
  vi.mocked(useUsers).mockReturnValue({ data: [ana, bruno], isLoading: false, error: null } as never)
  vi.mocked(useCreateUser).mockReturnValue(mutation())
  vi.mocked(useUpdateUser).mockReturnValue(mutation({ mutateAsync: update }))
  vi.mocked(useDeleteUser).mockReturnValue(mutation())
})

describe('UsersList', () => {
  it('says who is an admin, and nothing of the roles in the domains', () => {
    const table = signedInAs('USER')
    expect(within(table.getByRole('row', { name: /ana@example.com/ })).getByText('User')).toBeInTheDocument()
    expect(within(table.getByRole('row', { name: /bruno@example.com/ })).getByText('Admin')).toBeInTheDocument()
  })

  it('lets an admin edit and delete everyone', () => {
    const table = signedInAs('PLATFORM_ADMIN')
    expect(table.getAllByRole('button', { name: 'Edit' })).toHaveLength(2)
    expect(table.getAllByRole('button', { name: /Delete/ })).toHaveLength(2)
  })

  it('lets anyone else edit only their own account, and delete no one', () => {
    const table = signedInAs('USER')
    expect(table.getAllByRole('button', { name: 'Edit' })).toHaveLength(1)
    expect(within(table.getByRole('row', { name: /ana@example.com/ })).getByRole('button', { name: 'Edit' })).toBeInTheDocument()
    expect(table.queryByRole('button', { name: /Delete/ })).not.toBeInTheDocument()
  })

  it('keeps their own email read-only, since grants go to it', async () => {
    const table = signedInAs('USER')
    fireEvent.click(table.getByRole('button', { name: 'Edit' }))
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByLabelText('Email')).toHaveAttribute('readonly')
    expect(dialog).toHaveTextContent('Only an admin can change an email')
    fireEvent.change(within(dialog).getByLabelText('Username'), { target: { value: 'ana ribeiro' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save Changes' }))
    await waitFor(() => expect(update).toHaveBeenCalledWith({ id: 'u1', username: 'ana ribeiro', email: 'ana@example.com' }))
  })

  it("lets an admin change someone's email", async () => {
    const table = signedInAs('PLATFORM_ADMIN')
    fireEvent.click(within(table.getByRole('row', { name: /bruno@example.com/ })).getByRole('button', { name: 'Edit' }))
    const email = within(screen.getByRole('dialog')).getByLabelText('Email')
    expect(email).not.toHaveAttribute('readonly')
    fireEvent.change(email, { target: { value: 'bruno.s@example.com' } })
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Save Changes' }))
    await waitFor(() => expect(update).toHaveBeenCalledWith({ id: 'u2', username: 'bruno', email: 'bruno.s@example.com' }))
  })
})

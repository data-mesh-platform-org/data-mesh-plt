import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import Sidebar from './Sidebar'
import { makeContract, makeDomain, makeProduct, makeUser, makeUserDomain } from '../test/fixtures'
import type { User, UserDomain } from '../types'

const toggle = vi.fn()
const logout = vi.fn()
let theme: 'light' | 'dark' = 'dark'

vi.mock('../contexts/ThemeContext', () => ({ useTheme: () => ({ theme, toggle }) }))
let role: User['role'] = 'USER'
let mine: UserDomain[] = []
vi.mock('../contexts/AuthContext', () => ({
  useAuth: () => ({ user: makeUser({ username: 'ana.ribeiro', role }), logout }),
}))
vi.mock('../lib/api', () => ({ post: vi.fn().mockResolvedValue(undefined) }))
vi.mock('../lib/auth', () => ({ getRefreshToken: () => 'refresh' }))
vi.mock('../hooks/useDataProducts', () => ({ useDataProducts: () => ({ data: [makeProduct(), makeProduct({ id: 'p2' })] }) }))
vi.mock('../hooks/useDataContracts', () => ({ useDataContracts: () => ({ data: [makeContract()] }) }))
vi.mock('../hooks/useDomains', () => ({ useAllDomains: () => ({ data: [makeDomain()] }) }))
vi.mock('../hooks/useUsers', () => ({ useUsers: () => ({ data: undefined }) }))
vi.mock('../hooks/useProfile', () => ({ useUserDomains: () => ({ data: mine }) }))
// A disabled query keeps what it read before, as when the user has just stopped deciding.
const useAccessRequests = vi.fn<(kind: string, enabled: boolean) => object>(() => ({ data: [{ id: 'r1' }, { id: 'r2' }] }))
vi.mock('../hooks/useAccess', () => ({ useAccessRequests: (kind: string, enabled: boolean) => useAccessRequests(kind, enabled) }))

function Where() {
  const { pathname, search } = useLocation()
  return <p data-testid="where">{pathname + search}</p>
}

function renderSidebar(path = '/dashboard') {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route
          path="*"
          element={
            <>
              <Sidebar />
              <Where />
            </>
          }
        />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  role = 'USER'
  mine = []
  useAccessRequests.mockClear()
  theme = 'dark'
  toggle.mockClear()
  logout.mockClear()
})

describe('Sidebar', () => {
  it('links every section with its count, and none for a query without data', () => {
    renderSidebar()
    expect(screen.getByRole('link', { name: /^Marketplace\s*2$/ })).toHaveAttribute('href', '/data-products')
    expect(screen.getByRole('link', { name: /^Data contracts\s*1$/ })).toHaveAttribute('href', '/data-contracts')
    expect(screen.getByRole('link', { name: /^Domains\s*1$/ })).toHaveAttribute('href', '/domains')
    expect(screen.getByRole('link', { name: 'Users' })).toHaveAttribute('href', '/users')
  })

  it('links the access requests, with no count for someone who decides nothing', () => {
    mine = [makeUserDomain('steward')]
    renderSidebar()
    expect(screen.getByRole('link', { name: 'Access requests' })).toHaveAttribute('href', '/access-requests')
    expect(useAccessRequests).toHaveBeenCalledWith('inbox', false)
  })

  it('links the reconcile page for admins only', () => {
    renderSidebar()
    expect(screen.queryByRole('link', { name: 'Access reconciliation' })).not.toBeInTheDocument()
  })

  it('links the reconcile page for a Platform Admin', () => {
    role = 'PLATFORM_ADMIN'
    renderSidebar()
    expect(screen.getByRole('link', { name: 'Access reconciliation' })).toHaveAttribute('href', '/admin/access')
  })

  it('counts the inbox of an Owner', () => {
    mine = [makeUserDomain('member'), makeUserDomain('owner', { id: 'd2' })]
    renderSidebar()
    expect(screen.getByRole('link', { name: /^Access requests\s*2$/ })).toBeInTheDocument()
  })

  it('counts the inbox of a platform admin', () => {
    role = 'PLATFORM_ADMIN'
    renderSidebar()
    expect(screen.getByRole('link', { name: /^Access requests\s*2$/ })).toBeInTheDocument()
  })

  it('marks the current section', () => {
    renderSidebar('/data-products')
    expect(screen.getByRole('link', { name: /^Marketplace\s*2$/ })).toHaveAttribute('aria-current', 'page')
  })

  it('creates a contract or a product from the New menu', () => {
    mine = [makeUserDomain('steward')]
    renderSidebar()
    fireEvent.click(screen.getByRole('button', { name: 'New' }))
    fireEvent.click(screen.getByRole('menuitem', { name: 'Data contract' }))
    expect(screen.getByTestId('where')).toHaveTextContent('/data-contracts/new')

    fireEvent.click(screen.getByRole('button', { name: 'New' }))
    fireEvent.click(screen.getByRole('menuitem', { name: 'Data product' }))
    expect(screen.getByTestId('where')).toHaveTextContent('/data-products?new=1')
  })

  it('offers nothing new to someone who is only a Member', () => {
    mine = [makeUserDomain('member')]
    renderSidebar()
    expect(screen.queryByRole('button', { name: 'New' })).not.toBeInTheDocument()
  })

  it('closes the New menu on Escape and on an outside click', () => {
    mine = [makeUserDomain('owner')]
    renderSidebar()
    fireEvent.click(screen.getByRole('button', { name: 'New' }))
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('menu')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'New' }))
    fireEvent.mouseDown(document.body)
    expect(screen.queryByRole('menu')).toBeNull()
  })

  it('names the platform role of the signed-in user', () => {
    renderSidebar()
    expect(screen.getByRole('link', { name: /ana\.ribeiro\s*User$/ })).toHaveAttribute('href', '/profile')
  })

  it('names a platform admin', () => {
    role = 'PLATFORM_ADMIN'
    renderSidebar()
    expect(screen.getByRole('link', { name: /ana\.ribeiro\s*Platform admin$/ })).toBeInTheDocument()
  })

  it('toggles the theme', () => {
    renderSidebar()
    fireEvent.click(screen.getByRole('button', { name: 'Switch to light mode' }))
    expect(toggle).toHaveBeenCalledOnce()
  })

  it('offers dark mode from the light theme', () => {
    theme = 'light'
    renderSidebar()
    expect(screen.getByRole('button', { name: 'Switch to dark mode' })).toBeInTheDocument()
  })

  it('signs out', async () => {
    renderSidebar()
    fireEvent.click(screen.getByRole('button', { name: 'Sign out' }))
    await waitFor(() => expect(logout).toHaveBeenCalledOnce())
  })
})

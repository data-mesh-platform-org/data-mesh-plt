import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import RepositoryPanel from './RepositoryPanel'
import { useAuth } from '../../contexts/AuthContext'
import { useAllDomains } from '../../hooks/useDomains'
import { useMoveToDomainIdentity } from '../../hooks/useDataProducts'
import { makeDomain, makeMember, makeProduct, makeUser } from '../../test/fixtures'
import type { DataProduct } from '../../types'

vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }))
vi.mock('../../hooks/useDomains', () => ({ useAllDomains: vi.fn() }))
vi.mock('../../hooks/useDataProducts', () => ({ useMoveToDomainIdentity: vi.fn() }))
// The modal has its own tests; here it only shows which way it was opened.
vi.mock('./CreateRepositoryModal', () => ({
  default: ({ open, mode }: { open: boolean; mode: string }) => (open ? <div>modal:{mode}</div> : null),
}))

const PYTHON = { language: 'python', engine: 'pyspark', template: 'pipeline', scaffold_ref: 'v2.0.0' } as const

function renderPanel(over: Partial<DataProduct> = {}, user = makeUser()) {
  vi.mocked(useAuth).mockReturnValue({ user } as never)
  return render(<RepositoryPanel product={makeProduct({ domain_id: 'd1', ...over })} />)
}

// Whoever renderPanel signs in by default is a Steward of the product's domain.
const members = [makeMember('steward')]
let mutateAsync: ReturnType<typeof vi.fn>

beforeEach(() => {
  vi.mocked(useAllDomains).mockReturnValue({ data: [makeDomain({ id: 'd1', members })] } as never)
  mutateAsync = vi.fn().mockResolvedValue({})
  vi.mocked(useMoveToDomainIdentity).mockReturnValue({ mutateAsync, isPending: false } as never)
})

describe('RepositoryPanel', () => {
  it('offers to create a repository when the product has none', () => {
    renderPanel({ repo_url: null })
    expect(screen.getByText('No repository yet.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Create repository' }))
    expect(screen.getByText('modal:create')).toBeInTheDocument()
  })

  it('offers to apply the scaffold to a repository without code', () => {
    renderPanel({ repo_url: 'https://github.com/org/dp-sales-orders', implementation: null })
    expect(screen.getByRole('link', { name: /open repository/i })).toHaveAttribute('href', 'https://github.com/org/dp-sales-orders')
    expect(screen.getByText('No code yet.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Apply scaffold' }))
    expect(screen.getByText('modal:apply')).toBeInTheDocument()
  })

  it('describes a scaffolded Python repository and offers nothing more', () => {
    renderPanel({ repo_url: 'https://github.com/org/dp-sales-orders', implementation: PYTHON })
    expect(screen.getByText('Python · PySpark · Pipeline · scaffold v2.0.0')).toBeInTheDocument()
    expect(screen.getByText('Deploys to dev on every push to main')).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('describes a scaffolded Scala repository', () => {
    renderPanel({
      repo_url: 'https://github.com/org/dp-sales-orders',
      implementation: { language: 'scala', engine: null, template: null, scaffold_ref: 'v2.0.0' },
    })
    expect(screen.getByText('Scala · scaffold v2.0.0')).toBeInTheDocument()
  })

  it('shortens a scaffold pinned by commit', () => {
    renderPanel({
      repo_url: 'https://github.com/org/dp-sales-orders',
      implementation: { language: 'scala', engine: null, template: null, scaffold_ref: '1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b' },
    })
    expect(screen.getByText('Scala · scaffold 1a2b3c4')).toBeInTheDocument()
  })

  it('shows no action on a retired product', () => {
    renderPanel({ repo_url: null, status: 'retired' })
    expect(screen.getByText('No repository yet.')).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('shows no action to someone outside the domain', () => {
    renderPanel({ repo_url: null }, makeUser({ id: 'u9' }))
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('shows no action to a Member of the domain', () => {
    vi.mocked(useAllDomains).mockReturnValue({ data: [makeDomain({ members: [makeMember('member')] })] } as never)
    renderPanel({ repo_url: null })
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  describe('domain identity', () => {
    const ADMIN = makeUser({ id: 'admin-1', role: 'PLATFORM_ADMIN' })
    const SCAFFOLDED = 'https://github.com/org/dp-sales-orders'

    it('waits for the domain identity before a repository can be created', () => {
      vi.mocked(useAllDomains).mockReturnValue({
        data: [makeDomain({ id: 'd1', members, identity_status: 'pending' })],
      } as never)
      renderPanel({ repo_url: null })
      expect(screen.getByRole('button', { name: 'Create repository' })).toBeDisabled()
      expect(screen.getByText("Waiting for the domain's Databricks identity")).toBeInTheDocument()
    })

    it('offers an admin to move an organization repository to its domain', async () => {
      renderPanel({ repo_url: SCAFFOLDED, implementation: PYTHON }, ADMIN)
      fireEvent.click(screen.getByRole('button', { name: 'Move to domain identity' }))
      expect(screen.getByText('Transfers its dev schemas to the domain principal')).toBeInTheDocument()
      fireEvent.click(screen.getByRole('button', { name: 'Move' }))
      await waitFor(() => expect(mutateAsync).toHaveBeenCalledWith('p1'))
    })

    it('shows the error when the move fails', async () => {
      mutateAsync.mockRejectedValue(new Error('Could not transfer ownership of dev.x: denied'))
      renderPanel({ repo_url: SCAFFOLDED, implementation: PYTHON }, ADMIN)
      fireEvent.click(screen.getByRole('button', { name: 'Move to domain identity' }))
      fireEvent.click(screen.getByRole('button', { name: 'Move' }))
      expect(await screen.findByRole('alert')).toHaveTextContent('Could not transfer ownership of dev.x: denied')
    })

    it('offers the move to admins only', () => {
      renderPanel({ repo_url: SCAFFOLDED, implementation: PYTHON })
      expect(screen.queryByRole('button', { name: 'Move to domain identity' })).not.toBeInTheDocument()
    })

    it('names the domain principal once the repository deploys as its domain', () => {
      renderPanel({ repo_url: SCAFFOLDED, implementation: { ...PYTHON, identity: 'domain' } }, ADMIN)
      expect(screen.getByText('Deploys as dmplt-sales-dev')).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Move to domain identity' })).not.toBeInTheDocument()
    })
  })
})

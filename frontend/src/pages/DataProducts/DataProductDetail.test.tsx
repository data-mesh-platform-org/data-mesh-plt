import { render, screen } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import DataProductDetail from './DataProductDetail'
import {
  useDataProduct,
  useUpdateDataProduct,
  useDeleteDataProduct,
} from '../../hooks/useDataProducts'
import { makeInput, makeOutput, makeProduct } from '../../test/fixtures'

// The repository panel has its own tests.
vi.mock('./RepositoryPanel', () => ({ default: () => null }))
// The access panel has its own tests.
let producing = false
vi.mock('./AccessPanel', () => ({ default: () => <span>access panel</span>, useProducing: () => producing }))
// Port access has its own tests; here it only says where it rendered.
vi.mock('./PortAccess', () => ({
  default: ({ kind, port }: { kind: string; port: { name: string } }) => <span>{`access:${kind}:${port.name}`}</span>,
}))

// Who may change the product; each test that cares narrows it.
type Judge = (product: { id: string; domain_id: string }) => boolean
const rights: { creates: boolean; edits: Judge; deletes: Judge } = { creates: true, edits: () => true, deletes: () => true }
vi.mock('../../hooks/useProductRights', () => ({ useProductRights: () => rights }))
vi.mock('../../hooks/useDataProducts', () => ({
  useDataProduct: vi.fn(),
  useUpdateDataProduct: vi.fn(),
  useDeleteDataProduct: vi.fn(),
  useDataProductOdps: vi.fn(() => ({ data: undefined, isFetching: false })),
}))

const baseProduct = makeProduct({ id: 'prod-123', name: 'My Product', description: { purpose: 'A test product', usage: '', limitations: '' }, repo_url: null })

function renderDetail() {
  return render(
    <MemoryRouter initialEntries={['/data-products/prod-123']}>
      <Routes>
        <Route path="/data-products/:id" element={<DataProductDetail />} />
      </Routes>
    </MemoryRouter>
  )
}

describe('DataProductDetail — GitHub button', () => {
  beforeEach(() => {
    vi.mocked(useUpdateDataProduct).mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
      isError: false,
      error: null,
    } as never)
    vi.mocked(useDeleteDataProduct).mockReturnValue({
      mutateAsync: vi.fn(),
      isPending: false,
      isError: false,
      error: null,
    } as never)
  })

  it('renders a GitHub link when repo_url is a non-empty string', () => {
    vi.mocked(useDataProduct).mockReturnValue({
      data: { ...baseProduct, repo_url: 'https://github.com/org/dp-test' },
      isLoading: false,
      error: null,
    } as never)

    renderDetail()

    const link = screen.getByRole('link', { name: /github/i })
    expect(link).toHaveAttribute('href', 'https://github.com/org/dp-test')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
  })

  it('does not render a GitHub link when repo_url is null', () => {
    vi.mocked(useDataProduct).mockReturnValue({
      data: { ...baseProduct, repo_url: null },
      isLoading: false,
      error: null,
    } as never)

    renderDetail()

    expect(screen.queryByRole('link', { name: /github/i })).not.toBeInTheDocument()
  })

  it('does not render a GitHub link when repo_url is undefined', () => {
    vi.mocked(useDataProduct).mockReturnValue({
      data: { ...baseProduct },
      isLoading: false,
      error: null,
    } as never)

    renderDetail()

    expect(screen.queryByRole('link', { name: /github/i })).not.toBeInTheDocument()
  })

  it('does not render a GitHub link when repo_url is an empty string', () => {
    vi.mocked(useDataProduct).mockReturnValue({
      data: { ...baseProduct, repo_url: '' },
      isLoading: false,
      error: null,
    } as never)

    renderDetail()

    expect(screen.queryByRole('link', { name: /github/i })).not.toBeInTheDocument()
  })
})


describe('DataProductDetail — access', () => {
  beforeEach(() => {
    const mutation = { mutateAsync: vi.fn(), isPending: false, isError: false, error: null }
    vi.mocked(useUpdateDataProduct).mockReturnValue(mutation as never)
    vi.mocked(useDeleteDataProduct).mockReturnValue(mutation as never)
  })

  it('shows the access of every input and output port', () => {
    const product = {
      ...baseProduct,
      input_ports: [makeInput({ name: 'cad' })],
      output_ports: [makeOutput({ name: 'exposicao' }), makeOutput({ id: 'o2', name: 'alerta' })],
    }
    vi.mocked(useDataProduct).mockReturnValue({ data: product, isLoading: false, error: null } as never)
    renderDetail()
    expect(screen.getByText('access:input:cad')).toBeInTheDocument()
    expect(screen.getByText('access:output:exposicao')).toBeInTheDocument()
    expect(screen.getByText('access:output:alerta')).toBeInTheDocument()
  })

  it('shows who reads the product to its producing domain only', () => {
    vi.mocked(useDataProduct).mockReturnValue({ data: baseProduct, isLoading: false, error: null } as never)
    producing = false
    const { unmount } = renderDetail()
    expect(screen.queryByText('access panel')).not.toBeInTheDocument()
    unmount()
    producing = true
    renderDetail()
    expect(screen.getByText('access panel')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Access in Databricks' })).toBeInTheDocument()
    producing = false
  })
})

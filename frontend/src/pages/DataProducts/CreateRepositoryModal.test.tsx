import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import CreateRepositoryModal from './CreateRepositoryModal'
import { useCreateRepository, useRepositoryPreview } from '../../hooks/useDataProducts'
import { makeProduct } from '../../test/fixtures'

vi.mock('../../hooks/useDataProducts', () => ({ useRepositoryPreview: vi.fn(), useCreateRepository: vi.fn() }))

const PREVIEW = {
  repo_name: 'dp-sales-orders-product',
  tier: 2,
  outputs: 2,
  inputs: 1,
  conventions: [{ port: 'orders', location: 'dev.sales_orders_product.orders' }],
  identity_ready: true,
}

let mutateAsync: ReturnType<typeof vi.fn>

function setup({ isPending = false, mode = 'create' as 'create' | 'apply', identityReady = true } = {}) {
  mutateAsync = vi.fn().mockResolvedValue({})
  vi.mocked(useRepositoryPreview).mockReturnValue({
    data: { ...PREVIEW, identity_ready: identityReady },
    isLoading: false,
  } as never)
  vi.mocked(useCreateRepository).mockReturnValue({ mutateAsync, isPending } as never)
  const onClose = vi.fn()
  render(<CreateRepositoryModal product={makeProduct({ id: 'p1' })} mode={mode} open onClose={onClose} />)
  return onClose
}

beforeEach(() => vi.clearAllMocks())

describe('CreateRepositoryModal', () => {
  it('shows what the platform knows from the product', () => {
    setup()
    expect(screen.getByText('dp-sales-orders-product')).toBeInTheDocument()
    expect(screen.getByText('From the product: 2 outputs, 1 input, tier 2')).toBeInTheDocument()
    expect(
      screen.getByText('orders: the contract declares no Databricks server for dev; using dev.sales_orders_product.orders'),
    ).toBeInTheDocument()
  })

  it('asks for engine and template for Python only', () => {
    setup()
    expect(screen.getByLabelText('Engine')).toBeInTheDocument()
    expect(screen.getByLabelText('Template')).toBeInTheDocument()
    fireEvent.click(screen.getByLabelText('Scala'))
    expect(screen.queryByLabelText('Engine')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Template')).not.toBeInTheDocument()
  })

  it('creates a Python repository with the chosen engine and template', async () => {
    const onClose = setup()
    fireEvent.change(screen.getByLabelText('Engine'), { target: { value: 'polars' } })
    fireEvent.change(screen.getByLabelText('Template'), { target: { value: 'ml-model' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create' }))
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(mutateAsync).toHaveBeenCalledWith({ id: 'p1', language: 'python', engine: 'polars', template: 'ml-model' })
  })

  it('creates a Scala repository without engine or template', async () => {
    setup()
    fireEvent.click(screen.getByLabelText('Scala'))
    fireEvent.click(screen.getByRole('button', { name: 'Create' }))
    await waitFor(() =>
      expect(mutateAsync).toHaveBeenCalledWith({ id: 'p1', language: 'scala', engine: null, template: null }),
    )
  })

  it('disables the action while the request runs', () => {
    setup({ isPending: true })
    expect(screen.getByRole('button', { name: 'Creating…' })).toBeDisabled()
  })

  it('keeps the modal open and shows why the platform refused', async () => {
    const onClose = setup()
    mutateAsync.mockRejectedValueOnce(new Error('This repository already has code; the scaffold can only be applied by hand.'))
    fireEvent.click(screen.getByRole('button', { name: 'Create' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('This repository already has code')
    expect(onClose).not.toHaveBeenCalled()
  })

  it('names the action after the mode', () => {
    setup({ mode: 'apply' })
    expect(screen.getByRole('heading', { name: 'Apply scaffold' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Apply' })).toBeInTheDocument()
  })

  it('cannot create while the domain identity is pending', () => {
    setup({ identityReady: false })
    expect(screen.getByRole('button', { name: 'Create' })).toBeDisabled()
    expect(screen.getByText("Waiting for the domain's Databricks identity")).toBeInTheDocument()
  })
})

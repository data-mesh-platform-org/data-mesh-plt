import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import DecideButtons from './DecideButtons'
import { useDecideAccessRequest } from '../../hooks/useAccess'
import { makeAccessRequest } from '../../test/fixtures'

vi.mock('../../hooks/useAccess', () => ({ useDecideAccessRequest: vi.fn() }))

let mutateAsync: ReturnType<typeof vi.fn>

function setup({ isAdmin = false, error }: { isAdmin?: boolean; error?: Error } = {}) {
  mutateAsync = error ? vi.fn().mockRejectedValue(error) : vi.fn().mockResolvedValue({})
  vi.mocked(useDecideAccessRequest).mockReturnValue({ mutateAsync, isPending: false } as never)
  render(<DecideButtons request={makeAccessRequest({ id: 'r1' })} isAdmin={isAdmin} />)
}

beforeEach(() => vi.clearAllMocks())

describe('DecideButtons', () => {
  it('approves for 90 days unless another validity is chosen', async () => {
    setup()
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    expect(screen.getByLabelText('90 days')).toBeChecked()
    expect(screen.getByLabelText('30 days')).not.toBeChecked()
    expect(screen.getByLabelText('180 days')).not.toBeChecked()
    expect(screen.queryByLabelText('No expiry')).not.toBeInTheDocument()
    fireEvent.click(screen.getByLabelText('180 days'))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm approval' }))
    await waitFor(() => expect(mutateAsync).toHaveBeenCalledWith({ id: 'r1', action: 'approve', valid_days: 180 }))
  })

  it('lets an admin approve with no expiry', async () => {
    setup({ isAdmin: true })
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    fireEvent.click(screen.getByLabelText('No expiry'))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm approval' }))
    await waitFor(() => expect(mutateAsync).toHaveBeenCalledWith({ id: 'r1', action: 'approve', valid_days: null }))
  })

  it('needs a note to reject', async () => {
    setup()
    fireEvent.click(screen.getByRole('button', { name: 'Reject' }))
    const confirm = screen.getByRole('button', { name: 'Confirm rejection' })
    expect(confirm).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Why'), { target: { value: '   ' } })
    expect(confirm).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Why'), { target: { value: 'No business need' } })
    fireEvent.click(confirm)
    await waitFor(() =>
      expect(mutateAsync).toHaveBeenCalledWith({ id: 'r1', action: 'reject', note: 'No business need' }),
    )
  })

  it('shows why a decision was refused', async () => {
    setup({ error: new Error('This request changed meanwhile; reload it') })
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm approval' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('This request changed meanwhile; reload it')
  })

  it('swaps the buttons for the open panel, and Cancel brings them back', () => {
    setup()
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('button', { name: 'Confirm approval' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Reject' }))
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument()
    expect(mutateAsync).not.toHaveBeenCalled()
  })

  it('keeps the validity of each request apart', () => {
    mutateAsync = vi.fn().mockResolvedValue({})
    vi.mocked(useDecideAccessRequest).mockReturnValue({ mutateAsync, isPending: false } as never)
    render(
      <>
        <DecideButtons request={makeAccessRequest({ id: 'r1' })} isAdmin={false} />
        <DecideButtons request={makeAccessRequest({ id: 'r2' })} isAdmin={false} />
      </>,
    )
    for (const approve of screen.getAllByRole('button', { name: 'Approve' })) fireEvent.click(approve)
    const [first, second] = screen.getAllByRole('group', { name: 'Valid for' })
    fireEvent.click(within(first).getByLabelText('30 days'))
    expect(within(first).getByLabelText('30 days')).toBeChecked()
    expect(within(second).getByLabelText('90 days')).toBeChecked()
  })
})

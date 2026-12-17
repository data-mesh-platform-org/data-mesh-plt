import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import AccessReconcile from './AccessReconcile'
import { useLatestReconcile, useReconcile } from '../../hooks/useAccess'
import type { RunSummary } from '../../types'

vi.mock('../../hooks/useAccess', () => ({ useLatestReconcile: vi.fn(), useReconcile: vi.fn() }))

function summary(over: Partial<RunSummary> = {}): RunSummary {
  return {
    started_at: '2026-12-08T10:23:00Z',
    finished_at: '2026-12-08T10:23:04Z',
    dry_run: false,
    forced: false,
    stopped: false,
    stop_reason: '',
    added: 3,
    removed: 1,
    waiting: 2,
    errors: 0,
    unmanaged: {},
    changes: [],
    ...over,
  }
}

let mutateAsync: ReturnType<typeof vi.fn>

function setup(latest: RunSummary | null, result: RunSummary = summary({ dry_run: true })) {
  mutateAsync = vi.fn().mockResolvedValue(result)
  vi.mocked(useLatestReconcile).mockReturnValue({ data: latest, isLoading: false } as never)
  vi.mocked(useReconcile).mockReturnValue({ mutateAsync, isPending: false, data: undefined } as never)
  render(
    <MemoryRouter>
      <AccessReconcile />
    </MemoryRouter>,
  )
}

beforeEach(() => vi.clearAllMocks())

describe('AccessReconcile', () => {
  it('shows the latest pass', () => {
    setup(summary())
    const last = screen.getByRole('region', { name: 'Latest pass' })
    expect(within(last).getByText(/2026-12-08/)).toBeInTheDocument()
    expect(within(last).getByText('3')).toBeInTheDocument()
    expect(within(last).getByText('Added')).toBeInTheDocument()
    expect(within(last).getByText('Removed')).toBeInTheDocument()
    expect(within(last).getByText('Waiting')).toBeInTheDocument()
    expect(within(last).getByText('Errors')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Force' })).not.toBeInTheDocument()
  })

  it('says when no pass ran yet', () => {
    setup(null)
    expect(screen.getByText('No pass has run yet')).toBeInTheDocument()
  })

  it('lists the changes of a dry run without applying them', async () => {
    setup(
      summary(),
      summary({
        dry_run: true,
        changes: [
          { action: 'add', securable: 'dev.s.t', principal: 'ana@x.io', privilege: 'SELECT' },
          { action: 'remove', securable: 'dev.s', principal: 'bob@x.io', privilege: 'USE_SCHEMA' },
        ],
      }),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Dry run' }))
    await waitFor(() => expect(mutateAsync).toHaveBeenCalledWith({ dry_run: true }))
    expect(await screen.findByText('add SELECT on dev.s.t to ana@x.io')).toBeInTheDocument()
    expect(screen.getByText('remove USE_SCHEMA on dev.s from bob@x.io')).toBeInTheDocument()
  })

  it('says a dry run would change nothing', async () => {
    setup(summary())
    fireEvent.click(screen.getByRole('button', { name: 'Dry run' }))
    expect(await screen.findByText('Nothing would change')).toBeInTheDocument()
  })

  it('offers Force after a stopped pass, and asks first', async () => {
    setup(summary({ stopped: true, stop_reason: 'Would remove 60 of 100 managed grants' }), summary({ forced: true }))
    expect(screen.getByText('Stopped: Would remove 60 of 100 managed grants')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Force' }))
    expect(mutateAsync).not.toHaveBeenCalled()
    const dialog = screen.getByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Force the pass' }))
    await waitFor(() => expect(mutateAsync).toHaveBeenCalledWith({ dry_run: false, force: true }))
  })

  it('shows why a pass failed', async () => {
    setup(summary())
    mutateAsync.mockRejectedValue(new Error('Insufficient permissions'))
    fireEvent.click(screen.getByRole('button', { name: 'Dry run' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Insufficient permissions')
  })
})

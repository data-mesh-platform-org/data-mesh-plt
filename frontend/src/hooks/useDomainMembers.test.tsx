import type { ReactNode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { del, get, patch } from '../lib/api'
import { useRemoveDomainMember, useUpdateDomainMember } from './useDomainMembers'
import { useUserDomains } from './useProfile'

vi.mock('../lib/api', () => ({ del: vi.fn(), get: vi.fn(), patch: vi.fn(), post: vi.fn() }))

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity, retry: false } } })
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  const hook = renderHook(
    () => ({ mine: useUserDomains('u1'), change: useUpdateDomainMember('d1'), remove: useRemoveDomainMember('d1') }),
    { wrapper },
  )
  return { client, ...hook }
}

const roleOf = (role: string) => [{ id: 'd1', name: 'Sales', role }]

beforeEach(() => vi.clearAllMocks())

// Buttons follow the caller's own roles, which a change here may have moved.
describe('changing the members of a domain', () => {
  it("reads the caller's own roles again", async () => {
    vi.mocked(get).mockResolvedValueOnce(roleOf('owner')).mockResolvedValue(roleOf('member'))
    vi.mocked(patch).mockResolvedValue({})
    const { result } = setup()
    await waitFor(() => expect(result.current.mine.data).toEqual(roleOf('owner')))
    result.current.change.mutate({ userId: 'u1', role: 'member' })
    await waitFor(() => expect(result.current.mine.data).toEqual(roleOf('member')))
  })

  it.each([['data-contracts', 'c1'], ['data-products', 'p1'], ['access-requests', 'inbox']])(
    'reads again what the API answered for the old role (%s)',
    async (...key) => {
      vi.mocked(get).mockResolvedValue(roleOf('owner'))
      vi.mocked(patch).mockResolvedValue({})
      const { client, result } = setup()
      client.setQueryData(key, {})
      result.current.change.mutate({ userId: 'u1', role: 'member' })
      await waitFor(() => expect(client.getQueryState(key)?.isInvalidated).toBe(true))
    },
  )

  it('does so when the change is refused too: someone else may have come first', async () => {
    vi.mocked(get).mockResolvedValueOnce(roleOf('owner')).mockResolvedValue(roleOf('steward'))
    vi.mocked(del).mockRejectedValue(new Error('refused'))
    const { result } = setup()
    await waitFor(() => expect(result.current.mine.data).toEqual(roleOf('owner')))
    result.current.remove.mutate('u2')
    await waitFor(() => expect(result.current.mine.data).toEqual(roleOf('steward')))
  })
})

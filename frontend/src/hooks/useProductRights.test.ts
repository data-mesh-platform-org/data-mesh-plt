import { renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useProductRights } from './useProductRights'
import { useAuth } from '../contexts/AuthContext'
import { useUserDomains } from './useProfile'
import { makeUser, makeUserDomain } from '../test/fixtures'
import type { UserDomain } from '../types'

vi.mock('../contexts/AuthContext', () => ({ useAuth: vi.fn() }))
vi.mock('./useProfile', () => ({ useUserDomains: vi.fn() }))

function signedIn(domains: UserDomain[] | undefined, isLoading = false) {
  vi.mocked(useAuth).mockReturnValue({ user: makeUser({ id: 'u1' }) } as never)
  vi.mocked(useUserDomains).mockReturnValue({ data: domains, isLoading } as never)
}

const rights = () => renderHook(() => useProductRights()).result.current

beforeEach(() => vi.clearAllMocks())

describe('useProductRights', () => {
  it("judges each product by the caller's role in its domain", () => {
    signedIn([makeUserDomain('owner', { id: 'd1' }), makeUserDomain('steward', { id: 'd2' })])
    const { creates, edits, deletes, isLoading } = rights()
    expect(useUserDomains).toHaveBeenCalledWith('u1')
    expect([creates, isLoading]).toEqual([true, false])
    expect(['d1', 'd2', 'd3'].map((domain_id) => edits({ domain_id }))).toEqual([true, true, false])
    expect(['d1', 'd2', 'd3'].map((domain_id) => deletes({ domain_id }))).toEqual([true, false, false])
  })

  it('grants nothing while the domains load, and says so', () => {
    signedIn(undefined, true)
    const { creates, edits, isLoading } = rights()
    expect([creates, edits({ domain_id: 'd1' }), isLoading]).toEqual([false, false, true])
  })

  it('grants nothing to a Member', () => {
    signedIn([makeUserDomain('member', { id: 'd1' })])
    const { creates, edits } = rights()
    expect([creates, edits({ domain_id: 'd1' })]).toEqual([false, false])
  })
})

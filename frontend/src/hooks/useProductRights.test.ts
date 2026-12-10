import { renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useProductRights } from './useProductRights'
import { useAuth } from '../contexts/AuthContext'
import { useUserDomains } from './useProfile'
import { makeUser } from '../test/fixtures'

vi.mock('../contexts/AuthContext', () => ({ useAuth: vi.fn() }))
vi.mock('./useProfile', () => ({ useUserDomains: vi.fn() }))

function signedIn(role: string, memberOf: string[] | undefined) {
  vi.mocked(useAuth).mockReturnValue({ user: makeUser({ id: 'u1', role }) } as never)
  vi.mocked(useUserDomains).mockReturnValue({ data: memberOf?.map((id) => ({ id })) } as never)
}

beforeEach(() => vi.clearAllMocks())

describe('useProductRights', () => {
  it("reads the caller's domains and judges each product by its domain", () => {
    signedIn('DATA_OWNER', ['d1'])
    const { result } = renderHook(() => useProductRights())
    expect(useUserDomains).toHaveBeenCalledWith('u1')
    expect(result.current.creates).toBe(true)
    expect(result.current.edits({ domain_id: 'd1' })).toBe(true)
    expect(result.current.deletes({ domain_id: 'd1' })).toBe(true)
    expect(result.current.edits({ domain_id: 'd2' })).toBe(false)
    expect(result.current.deletes({ domain_id: 'd2' })).toBe(false)
  })

  it('grants nothing while the domains load, and nothing to a consumer', () => {
    signedIn('DATA_STEWARD', undefined)
    expect(renderHook(() => useProductRights()).result.current.edits({ domain_id: 'd1' })).toBe(false)
    signedIn('DATA_CONSUMER', ['d1'])
    const { result } = renderHook(() => useProductRights())
    expect(result.current.creates).toBe(false)
    expect(result.current.edits({ domain_id: 'd1' })).toBe(false)
  })
})

import { describe, it, expect } from 'vitest'
import {
  domainAccessOf,
  getDomainAccess,
  governs,
  ownersOf,
  selectableContracts,
  selectableDomains,
  writesIn,
  writesSomewhere,
} from './domains'
import { makeContract, makeDomain, makeMember } from '../test/fixtures'
import type { DomainRole } from '../types'

const ADMIN = { id: 'u-admin', role: 'PLATFORM_ADMIN' } as const
const as = (id: string) => ({ id, role: 'USER' }) as const

const domain = makeDomain({
  members: [makeMember('owner', 'u-owner'), makeMember('steward', 'u-steward'), makeMember('member', 'u-member')],
})

describe('getDomainAccess', () => {
  it.each([
    ['u-owner', 'owner'],
    ['u-steward', 'steward'],
    ['u-member', 'member'],
    ['u-outsider', 'none'],
  ])('%s: %s', (id, expected) => {
    expect(getDomainAccess(domain, as(id))).toBe(expected)
  })

  it('is admin for a platform admin, whatever their role in the domain', () => {
    expect(getDomainAccess(domain, ADMIN)).toBe('admin')
    expect(getDomainAccess(domain, { ...ADMIN, id: 'u-member' })).toBe('admin')
  })

  it('is none when signed out', () => {
    expect(getDomainAccess(domain, null)).toBe('none')
  })
})

describe('domainAccessOf', () => {
  const mine = [
    { id: 'd1', name: 'Sales', role: 'steward' as DomainRole },
    { id: 'd2', name: 'Risk', role: 'member' as DomainRole },
  ]

  it("reads the caller's own list of domains", () => {
    expect(domainAccessOf(as('u1'), mine, 'd1')).toBe('steward')
    expect(domainAccessOf(as('u1'), mine, 'd2')).toBe('member')
    expect(domainAccessOf(as('u1'), mine, 'd3')).toBe('none')
    expect(domainAccessOf(ADMIN, [], 'd3')).toBe('admin')
    expect(domainAccessOf(null, mine, 'd1')).toBe('none')
  })
})

describe('what each access allows', () => {
  it.each([
    ['admin', true, true],
    ['owner', true, true],
    ['steward', true, false],
    ['member', false, false],
    ['none', false, false],
  ] as const)('%s: writes %s, governs %s', (access, writes, rules) => {
    expect(writesIn(access)).toBe(writes)
    expect(governs(access)).toBe(rules)
  })
})

describe('writesSomewhere', () => {
  const inDomain = (role: DomainRole) => [{ id: 'd1', name: 'Sales', role }]

  it('takes an Owner or a Steward of some domain, or an admin', () => {
    expect(writesSomewhere(as('u1'), inDomain('owner'))).toBe(true)
    expect(writesSomewhere(as('u1'), inDomain('steward'))).toBe(true)
    expect(writesSomewhere(ADMIN, [])).toBe(true)
  })

  it('leaves out who is only a Member everywhere, and who is signed out', () => {
    expect(writesSomewhere(as('u1'), [...inDomain('member'), { id: 'd2', name: 'Risk', role: 'member' }])).toBe(false)
    expect(writesSomewhere(as('u1'), [])).toBe(false)
    expect(writesSomewhere(null, inDomain('owner'))).toBe(false)
  })
})

describe('ownersOf', () => {
  it('lists every Owner', () => {
    const two = makeDomain({ members: [makeMember('owner', 'a'), makeMember('steward', 'b'), makeMember('owner', 'c')] })
    expect(ownersOf(two).map((m) => m.user_id)).toEqual(['a', 'c'])
    expect(ownersOf(makeDomain({ members: [] }))).toEqual([])
  })
})

describe('selectableContracts', () => {
  const sales = makeDomain({ id: 'd-sales', name: 'Sales', members: domain.members })
  const risk = makeDomain({ id: 'd-risk', name: 'Risk', members: [makeMember('owner', 'u-other')] })
  const contracts = [
    makeContract({ id: 'c-retired', title: 'a_retired', domain_id: 'd-sales', status: 'retired' }),
    makeContract({ id: 'c-draft', title: 'b_draft', domain_id: 'd-sales', status: 'draft' }),
    makeContract({ id: 'c-active', title: 'c_active', domain_id: 'd-sales', status: 'active' }),
    makeContract({ id: 'c-risk', title: 'risk', domain_id: 'd-risk', status: 'active' }),
  ]
  const ids = (cs: { id: string }[]) => cs.map((c) => c.id)

  it('returns nothing without a signed-in user', () => {
    expect(selectableContracts(contracts, [sales, risk], null)).toEqual([])
  })

  it.each(['u-owner', 'u-steward'])('keeps only contracts of the domains %s writes in, active first', (id) => {
    expect(ids(selectableContracts(contracts, [sales, risk], as(id)))).toEqual(['c-active', 'c-draft', 'c-retired'])
  })

  it.each(['u-member', 'u-outsider'])('returns nothing to %s', (id) => {
    expect(selectableContracts(contracts, [sales, risk], as(id))).toEqual([])
  })

  it('gives a platform admin every contract, even before domains load', () => {
    expect(ids(selectableContracts(contracts, [], ADMIN))).toEqual(['c-active', 'c-risk', 'c-draft', 'c-retired'])
  })

  it('keeps the current contract, at the top, even outside the user domains', () => {
    expect(ids(selectableContracts(contracts, [sales, risk], as('u-owner'), 'c-risk'))).toEqual([
      'c-risk',
      'c-active',
      'c-draft',
      'c-retired',
    ])
  })

  it('does not mutate its input', () => {
    const before = ids(contracts)
    selectableContracts(contracts, [sales, risk], ADMIN)
    expect(ids(contracts)).toEqual(before)
  })
})

describe('selectableDomains', () => {
  const sales = makeDomain({ id: 'd1', name: 'Sales', members: [makeMember('owner', 'u1'), makeMember('member', 'u2')] })
  const risk = makeDomain({ id: 'd2', name: 'Risk', members: [makeMember('steward', 'u2')] })
  const hr = makeDomain({ id: 'd3', name: 'HR', members: [] })
  const ids = (id: string, keepId?: string) => selectableDomains([sales, risk, hr], as(id), keepId).map((d) => d.id)

  it('lists the domains a user writes in, not those where they are only a Member', () => {
    expect(ids('u1')).toEqual(['d1'])
    expect(ids('u2')).toEqual(['d2'])
  })

  it('lists every domain for a platform admin, by name', () => {
    expect(selectableDomains([sales, risk, hr], ADMIN).map((d) => d.name)).toEqual(['HR', 'Risk', 'Sales'])
  })

  it('keeps the domain a product already has', () => {
    expect(ids('u1', 'd3')).toEqual(['d3', 'd1'])
  })

  it('is empty without a user', () => {
    expect(selectableDomains([sales], null)).toEqual([])
  })
})

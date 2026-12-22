import { describe, it, expect } from 'vitest'
import { accessSummary, decides, holdsGrant, outsideByPrincipal, revokesGrant, stateLines, tablesByName } from './access'
import type { DomainRole, GrantState, UserDomain } from '../types'

function state(over: Partial<GrantState> = {}): GrantState {
  return {
    product_id: 'p1',
    port_name: 'exposicao',
    environment: 'dev',
    securable: 'dev.risco.exposicao',
    principal: 'ana@x.io',
    result: 'applied',
    detail: '',
    updated_at: null,
    ...over,
  }
}

const waiting = (environment: string, table: string) =>
  state({ environment, securable: `${environment}.risco.${table}`, result: 'waiting_for_table' })

describe('accessSummary', () => {
  it('names each environment read once, in deploy order', () => {
    const states = [
      state({ environment: 'pro', securable: 'pro.risco.exposicao' }),
      state(),
      state({ securable: 'dev.risco.limites' }),
    ]
    expect(accessSummary(states)).toBe('Reads in dev, pro')
  })

  it('counts the tables that do not exist yet', () => {
    expect(accessSummary([waiting('dev', 'exposicao')])).toBe('Waiting for 1 table')
    expect(accessSummary([waiting('dev', 'exposicao'), waiting('pre', 'exposicao')])).toBe('Waiting for 2 tables')
  })

  it('says both what is read and what is missing', () => {
    const states = [
      state(),
      waiting('pre', 'exposicao'),
      state({ environment: 'pro', result: 'no_databricks_principal', principal: 'Cobranca' }),
    ]
    expect(accessSummary(states)).toBe('Reads in dev · waiting for 1 table · no account in pro')
  })

  it('names no environment when the grantee has no account in any', () => {
    const states = ['dev', 'pre'].map((environment) => state({ environment, result: 'no_databricks_principal' }))
    expect(accessSummary(states)).toBe('No Databricks account')
  })

  it('puts an error first', () => {
    expect(accessSummary([state(), state({ environment: 'pre', result: 'error', detail: 'Timeout' })])).toBe(
      'Error · reads in dev',
    )
  })

  it('says when no pass has applied it', () => {
    expect(accessSummary([])).toBe('Not applied yet')
  })
})

describe('stateLines', () => {
  it('says which table is missing', () => {
    expect(stateLines([state(), waiting('pre', 'exposicao')])).toEqual([
      'reads dev.risco.exposicao',
      'waiting for table pre.risco.exposicao',
    ])
  })

  it('says once what is true of every table', () => {
    const missing = { result: 'no_databricks_principal' as const }
    expect(stateLines([state(missing), state({ ...missing, securable: 'dev.risco.limites' })])).toEqual([
      'no Databricks account for ana@x.io',
    ])
  })
})

describe('outsideByPrincipal', () => {
  it('gathers what each principal holds, one line per privilege', () => {
    const grant = (principal: string, privilege: string, securable: string) => ({ principal, privilege, securable })
    expect(
      outsideByPrincipal([
        grant('dmplt-readers', 'SELECT', 'dev'),
        grant('ana@x.io', 'MODIFY', 'dev.risco.exposicao'),
        grant('dmplt-readers', 'SELECT', 'pre'),
        grant('dmplt-readers', 'MODIFY', 'dev'),
      ]),
    ).toEqual([
      { principal: 'dmplt-readers', lines: ['SELECT on dev, pre', 'MODIFY on dev'] },
      { principal: 'ana@x.io', lines: ['MODIFY on dev.risco.exposicao'] },
    ])
  })
})

describe('tablesByName', () => {
  it('shows a table once, with the catalogs it is in', () => {
    expect(tablesByName(['dev.risco.saldo', 'pre.risco.saldo', 'dev.risco.atraso', 'pro_x.credito.saldo'])).toEqual([
      { name: 'risco.saldo', catalogs: ['dev', 'pre'] },
      { name: 'risco.atraso', catalogs: ['dev'] },
      { name: 'credito.saldo', catalogs: ['pro_x'] },
    ])
  })
})

const ADMIN = { id: 'u9', role: 'PLATFORM_ADMIN' } as const
const ANA = { id: 'u1', role: 'USER' } as const
const inDomain = (role: DomainRole, id = 'd1'): UserDomain => ({ id, name: id, role })

describe('decides', () => {
  it('takes the Owner of any domain, or an admin', () => {
    expect(decides(ANA, [inDomain('member'), inDomain('owner', 'd2')])).toBe(true)
    expect(decides(ADMIN, [])).toBe(true)
  })

  it('leaves out Stewards, Members, outsiders and who is signed out', () => {
    expect(decides(ANA, [inDomain('steward'), inDomain('member', 'd2')])).toBe(false)
    expect(decides(ANA, [])).toBe(false)
    expect(decides(null, [inDomain('owner')])).toBe(false)
  })
})

describe('holdsGrant', () => {
  const toDomain = { grantee_user_id: null, grantee_domain_id: 'd1' }

  it('takes the person the access was given to', () => {
    const toAna = { grantee_user_id: 'u1', grantee_domain_id: null }
    expect(holdsGrant(toAna, ANA, [])).toBe(true)
    expect(holdsGrant({ ...toAna, grantee_user_id: 'u2' }, ANA, [inDomain('owner')])).toBe(false)
    expect(holdsGrant(toAna, null, [])).toBe(false)
  })

  it('takes who writes in the domain it was given to', () => {
    expect(holdsGrant(toDomain, ANA, [inDomain('owner')])).toBe(true)
    expect(holdsGrant(toDomain, ANA, [inDomain('steward')])).toBe(true)
    expect(holdsGrant(toDomain, ADMIN, [])).toBe(true)
    expect(holdsGrant(toDomain, ANA, [inDomain('member')])).toBe(false)
    expect(holdsGrant(toDomain, ANA, [inDomain('owner', 'd2')])).toBe(false)
  })
})

describe('revokesGrant', () => {
  const grant = { grantee_user_id: 'u2', grantee_domain_id: null, producing_domain_id: 'd1', requested_by: 'u2' }

  it('takes an Owner of the producing domain, or an admin', () => {
    expect(revokesGrant(grant, ANA, [inDomain('owner')])).toBe(true)
    expect(revokesGrant(grant, ADMIN, [])).toBe(true)
  })

  it('leaves out its Stewards and Members, and the Owners of other domains', () => {
    expect(revokesGrant(grant, ANA, [inDomain('steward')])).toBe(false)
    expect(revokesGrant(grant, ANA, [inDomain('member')])).toBe(false)
    expect(revokesGrant(grant, ANA, [inDomain('owner', 'd2')])).toBe(false)
    expect(revokesGrant(grant, null, [inDomain('owner')])).toBe(false)
  })

  it('leaves out an Owner who asked for it, unless it was given to them', () => {
    const asked = { ...grant, requested_by: 'u1' }
    expect(revokesGrant(asked, ANA, [inDomain('owner')])).toBe(false)
    expect(revokesGrant({ ...asked, grantee_user_id: 'u1' }, ANA, [inDomain('owner')])).toBe(true)
    const toDomain = { ...asked, grantee_user_id: null, grantee_domain_id: 'd2' }
    expect(revokesGrant(toDomain, ANA, [inDomain('owner'), inDomain('steward', 'd2')])).toBe(true)
  })
})

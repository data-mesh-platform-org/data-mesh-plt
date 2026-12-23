import { domainAccessOf, governs, writesIn } from './domains'
import type { AccessRequest, GrantState, UnmanagedGrant, User, UserDomain } from '../types'

type Caller = Pick<User, 'id' | 'role'> | null

/** Whether requests can wait for the user: an Owner of some domain, or an admin. */
export function decides(user: Caller, domains: UserDomain[]): boolean {
  return user?.role === 'PLATFORM_ADMIN' || (!!user && domains.some((d) => governs(d.role)))
}

/**
 * Who renews approved access or gives it up: the person it was given to, or an
 * Owner or Steward of the domain it was given to. Its other members only read.
 */
export function holdsGrant(
  grant: Pick<AccessRequest, 'grantee_user_id' | 'grantee_domain_id'>,
  user: Caller,
  domains: UserDomain[],
): boolean {
  if (grant.grantee_domain_id) return writesIn(domainAccessOf(user, domains, grant.grantee_domain_id))
  return !!user && grant.grantee_user_id === user.id
}

/**
 * Who ends someone's approved access: an Owner of the domain that produces the
 * port, never on what they asked for themselves, or whoever may give it up.
 */
export function revokesGrant(
  grant: Pick<AccessRequest, 'grantee_user_id' | 'grantee_domain_id' | 'producing_domain_id' | 'requested_by'>,
  user: Caller,
  domains: UserDomain[],
): boolean {
  if (user?.role === 'PLATFORM_ADMIN' || holdsGrant(grant, user, domains)) return true
  const owns = !!grant.producing_domain_id && governs(domainAccessOf(user, domains, grant.producing_domain_id))
  return owns && grant.requested_by !== user?.id
}

const ENVIRONMENTS = ['dev', 'pre', 'pro']

function stateLine(state: GrantState): string {
  switch (state.result) {
    case 'applied':
      return `reads ${state.securable}`
    case 'waiting_for_table':
      return `waiting for table ${state.securable}`
    case 'no_databricks_principal':
      return `no Databricks account for ${state.principal}`
    default:
      return `error: ${state.detail}`
  }
}

/** What the last reconcile found, one line per table; what is true of several shows once. */
export function stateLines(states: GrantState[]): string[] {
  return [...new Set(states.map(stateLine))]
}

/** What the last reconcile found, in a few words: where it reads and what is missing. */
export function accessSummary(states: GrantState[]): string {
  if (states.length === 0) return 'Not applied yet'
  const having = (result: GrantState['result']) => states.filter((s) => s.result === result)
  const environments = (found: GrantState[]) =>
    ENVIRONMENTS.filter((env) => found.some((s) => s.environment === env)).join(', ')

  const reads = having('applied')
  const waiting = having('waiting_for_table').length
  const unknown = having('no_databricks_principal')
  if (unknown.length === states.length) return 'No Databricks account'
  const parts = [
    having('error').length > 0 && 'error',
    reads.length > 0 && `reads in ${environments(reads)}`,
    waiting > 0 && `waiting for ${waiting} table${waiting === 1 ? '' : 's'}`,
    unknown.length > 0 && `no account in ${environments(unknown)}`,
  ].filter(Boolean)
  const text = parts.join(' · ')
  return text[0].toUpperCase() + text.slice(1)
}

/** What each principal holds outside the platform, one line per privilege. */
export function outsideByPrincipal(grants: UnmanagedGrant[]): { principal: string; lines: string[] }[] {
  const held = new Map<string, Map<string, string[]>>()
  for (const { principal, privilege, securable } of grants) {
    const privileges = held.get(principal) ?? new Map<string, string[]>()
    privileges.set(privilege, [...(privileges.get(privilege) ?? []), securable])
    held.set(principal, privileges)
  }
  return [...held].map(([principal, privileges]) => ({
    principal,
    lines: [...privileges].map(([privilege, securables]) => `${privilege} on ${securables.join(', ')}`),
  }))
}

/** Each `schema.table` once, with the catalogs (the environments) it is in. */
export function tablesByName(tables: string[]): { name: string; catalogs: string[] }[] {
  const found = new Map<string, string[]>()
  for (const table of tables) {
    const dot = table.indexOf('.')
    const name = table.slice(dot + 1)
    found.set(name, [...(found.get(name) ?? []), table.slice(0, dot)])
  }
  return [...found].map(([name, catalogs]) => ({ name, catalogs }))
}

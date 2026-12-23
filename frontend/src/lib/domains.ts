import { STATUS_ORDER } from './contracts'
import type { DataContract, DomainAccess, DomainMember, DomainRole, DomainWithMembers, User, UserDomain } from '../types'

type Caller = Pick<User, 'id' | 'role'> | null

export const ACCESS_LABELS: Record<DomainAccess, string> = {
  admin: 'Admin',
  owner: 'Owner',
  steward: 'Steward',
  member: 'Member',
  none: 'No Access',
}

/** What someone is to the platform; their role in each domain is another matter. */
export const PLATFORM_ROLE_LABELS: Record<User['role'], string> = {
  PLATFORM_ADMIN: 'Platform admin',
  USER: 'User',
}

/** The roles a member may have, from the least to the most. */
export const DOMAIN_ROLES: DomainRole[] = ['member', 'steward', 'owner']

function accessWith(user: Caller, role: DomainRole | undefined): DomainAccess {
  if (!user) return 'none'
  return user.role === 'PLATFORM_ADMIN' ? 'admin' : (role ?? 'none')
}

/** What the user is in a domain, read from its members. */
export function getDomainAccess(domain: DomainWithMembers, user: Caller): DomainAccess {
  return accessWith(user, domain.members.find((m) => m.user_id === user?.id)?.role)
}

/** The same, read from the user's own list of domains. */
export function domainAccessOf(user: Caller, domains: UserDomain[], domainId: string): DomainAccess {
  return accessWith(user, domains.find((d) => d.id === domainId)?.role)
}

// The API enforces both rules; here they only hide what it would refuse.

/** Creates and edits the domain's contracts and products. */
export function writesIn(access: DomainAccess): boolean {
  return access === 'steward' || governs(access)
}

/** Edits the domain, changes its members, and decides what others ask of it. */
export function governs(access: DomainAccess): boolean {
  return access === 'admin' || access === 'owner'
}

/** Whether the user creates contracts and products in some domain. */
export function writesSomewhere(user: Caller, domains: UserDomain[]): boolean {
  return writesIn(accessWith(user, undefined)) || (!!user && domains.some((d) => writesIn(d.role)))
}

export function ownersOf(domain: DomainWithMembers): DomainMember[] {
  return domain.members.filter((m) => m.role === 'owner')
}

/**
 * The contracts a user may build a data product on: those of a domain they
 * write in, or every one for a platform admin. Active contracts come first.
 * `keepId` (the contract a product already uses) is always kept, at the top,
 * so editing a product never drops its current link from the choices.
 */
export function selectableContracts(
  contracts: DataContract[],
  domains: DomainWithMembers[],
  user: Caller,
  keepId?: string,
): DataContract[] {
  if (!user) return []
  const isAdmin = user.role === 'PLATFORM_ADMIN'
  const reachable = new Set(domains.filter((d) => writesIn(getDomainAccess(d, user))).map((d) => d.id))
  const rank = (c: DataContract) => (c.id === keepId ? -1 : STATUS_ORDER.indexOf(c.status))
  return contracts
    .filter((c) => isAdmin || c.id === keepId || reachable.has(c.domain_id))
    .sort((a, b) => rank(a) - rank(b) || a.title.localeCompare(b.title))
}

/**
 * The domains a user may give a contract or a data product: those they write in, or
 * every one for a platform admin, by name. `keepId` (its current domain) is always
 * kept, first. `allows` narrows the choice: a published contract arrives approved,
 * so it goes only where the user approves (`governs`).
 */
export function selectableDomains(
  domains: DomainWithMembers[],
  user: Caller,
  keepId?: string,
  allows: (access: DomainAccess) => boolean = writesIn,
): DomainWithMembers[] {
  if (!user) return []
  const rank = (d: DomainWithMembers) => (d.id === keepId ? 0 : 1)
  return domains
    .filter((d) => d.id === keepId || allows(getDomainAccess(d, user)))
    .sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name))
}

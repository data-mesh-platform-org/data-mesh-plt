const DAY = 24 * 60 * 60 * 1000
// From this many days before expiry, the grantee and the producer see Renew.
export const RENEWAL_DAYS = 14

/** Whole days until `expiresAt`, rounded up; null when the access never expires. */
export function daysLeft(expiresAt: string | null, now = Date.now()): number | null {
  if (!expiresAt) return null
  return Math.ceil((new Date(expiresAt).getTime() - now) / DAY)
}

export function inRenewalWindow(expiresAt: string | null, now = Date.now()): boolean {
  const left = daysLeft(expiresAt, now)
  return left !== null && left >= 0 && left <= RENEWAL_DAYS
}

export function expiresIn(expiresAt: string | null, now = Date.now()): string {
  const left = daysLeft(expiresAt, now)
  if (left === null) return 'No expiry'
  if (left <= 0) return 'Expires today'
  return `Expires in ${left} day${left === 1 ? '' : 's'}`
}

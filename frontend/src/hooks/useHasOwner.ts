import { ownersOf } from '../lib/domains'
import { useAllDomains } from './useDomains'

/**
 * Whether the domain of this name has an Owner to decide on what waits there;
 * without one only a platform admin does. Assumed until the domains are read.
 */
export function useHasOwner(domainName: string): boolean {
  const { data } = useAllDomains()
  const domain = data?.find((d) => d.name === domainName)
  return !domain || ownersOf(domain).length > 0
}

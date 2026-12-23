import { useAuth } from '../contexts/AuthContext'
import { writesSomewhere } from '../lib/domains'
import { useUserDomains } from './useProfile'

/** Whether to offer a new contract or product: false until the caller's domains are known. */
export function useWritesSomewhere(): boolean {
  const { user } = useAuth()
  const { data: domains = [] } = useUserDomains(user?.id)
  return writesSomewhere(user, domains)
}

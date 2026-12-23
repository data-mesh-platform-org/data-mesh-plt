import { useMutation, useQueryClient } from '@tanstack/react-query'
import { post, patch, del } from '../lib/api'
import { refreshDomains } from './useDomains'
import type { DomainMember, DomainRole } from '../types'

/**
 * Reads the domains again after a change. A refusal does too, since it usually
 * means someone else changed the members first; its error shows at once, without
 * waiting for the list.
 */
function useRefreshDomains() {
  const qc = useQueryClient()
  const refresh = () => refreshDomains(qc)
  return { onSuccess: refresh, onError: () => void refresh() }
}

export interface AddMemberInput {
  user_id: string
  role: DomainRole
}

export function useAddDomainMember(domainId: string) {
  const refresh = useRefreshDomains()
  return useMutation<DomainMember, Error, AddMemberInput>({
    mutationFn: (data) => post<DomainMember>(`/domains/${domainId}/members`, data),
    ...refresh,
  })
}

export function useUpdateDomainMember(domainId: string) {
  const refresh = useRefreshDomains()
  return useMutation<DomainMember, Error, { userId: string; role: DomainRole }>({
    mutationFn: ({ userId, role }) =>
      patch<DomainMember>(`/domains/${domainId}/members/${userId}`, { role }),
    ...refresh,
  })
}

export function useRemoveDomainMember(domainId: string) {
  const refresh = useRefreshDomains()
  return useMutation<void, Error, string>({
    mutationFn: (userId) => del(`/domains/${domainId}/members/${userId}`),
    ...refresh,
  })
}

import { useQuery, useMutation, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { get, post, put, del } from '../lib/api'
import type { DomainWithMembers, DomainInput } from '../types'

const KEYS = {
  all: ['domains'] as const,
  one: (id: string) => ['domains', id] as const,
}

// What the API answers from the caller's role: a contract's permissions, a port's access, the inbox.
const ANSWERED_BY_ROLE = [['data-contracts'], ['data-products'], ['access-requests']]

/** Reads the domains again, each person's role in theirs, and what depends on it. */
export function refreshDomains(qc: QueryClient) {
  for (const queryKey of ANSWERED_BY_ROLE) void qc.invalidateQueries({ queryKey })
  void qc.invalidateQueries({ predicate: ({ queryKey }) => queryKey[0] === 'users' && queryKey[2] === 'domains' })
  return qc.invalidateQueries({ queryKey: KEYS.all })
}

export function useAllDomains() {
  return useQuery<DomainWithMembers[]>({
    queryKey: KEYS.all,
    queryFn: () => get<DomainWithMembers[]>('/domains'),
  })
}

export function useCreateDomain() {
  const qc = useQueryClient()
  return useMutation<DomainWithMembers, Error, DomainInput>({
    mutationFn: (data) => post<DomainWithMembers>('/domains', data),
    onSuccess: () => refreshDomains(qc),
  })
}

export function useUpdateDomain() {
  const qc = useQueryClient()
  return useMutation<DomainWithMembers, Error, { id: string } & Partial<DomainInput>>({
    mutationFn: ({ id, ...body }) => put<DomainWithMembers>(`/domains/${id}`, body),
    onSuccess: (updated) => {
      qc.invalidateQueries({ queryKey: KEYS.all })
      qc.invalidateQueries({ queryKey: KEYS.one(updated.id) })
      qc.invalidateQueries({ queryKey: ['data-contracts'] })
    },
  })
}

/** Asks the platform to start the domain's identity workflow again (admins). */
export function useRetryDomainIdentity() {
  const qc = useQueryClient()
  return useMutation<void, Error, string>({
    mutationFn: (id) => post<void>(`/domains/${id}/identity/retry`, {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEYS.all }),
  })
}

export function useDeleteDomain() {
  const qc = useQueryClient()
  return useMutation<void, Error, string>({
    mutationFn: (id) => del(`/domains/${id}`),
    onSuccess: () => refreshDomains(qc),
  })
}

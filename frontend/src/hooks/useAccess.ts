import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { get, post } from '../lib/api'
import type { AccessRequest, AccessRequestInput, AccessTerms, ProductAccess, RunSummary } from '../types'

export type AccessDecision = 'approve' | 'reject' | 'cancel' | 'revoke'

const KEYS = {
  requests: ['access-requests'] as const,
  list: (kind: 'inbox' | 'mine') => ['access-requests', kind] as const,
  terms: (productId: string, port: string) => ['access-terms', productId, port] as const,
  product: (productId: string) => ['data-products', productId, 'access'] as const,
  latest: ['access-reconcile', 'latest'] as const,
}

function portPath(productId: string, port: string) {
  return `/data-products/${productId}/output-ports/${encodeURIComponent(port)}`
}

/** A decision changes the product's access, the request lists and who reads it. */
function invalidateAccess(qc: QueryClient) {
  qc.invalidateQueries({ queryKey: ['data-products'] })
  qc.invalidateQueries({ queryKey: KEYS.requests })
}

export function useAccessTerms(productId: string, port: string, enabled: boolean) {
  return useQuery<AccessTerms>({
    queryKey: KEYS.terms(productId, port),
    queryFn: () => get<AccessTerms>(`${portPath(productId, port)}/access-terms`),
    enabled: enabled && !!productId && !!port,
  })
}

export function useRequestAccess() {
  const qc = useQueryClient()
  return useMutation<AccessRequest, Error, { productId: string; port: string; body: AccessRequestInput }>({
    mutationFn: ({ productId, port, body }) => post<AccessRequest>(`${portPath(productId, port)}/access-requests`, body),
    onSuccess: () => invalidateAccess(qc),
  })
}

export function useAccessRequests(kind: 'inbox' | 'mine', enabled = true) {
  return useQuery<AccessRequest[]>({
    queryKey: KEYS.list(kind),
    queryFn: () => get<AccessRequest[]>(`/access-requests?${kind}=true`),
    enabled,
  })
}

export function useDecideAccessRequest() {
  const qc = useQueryClient()
  return useMutation<
    AccessRequest,
    Error,
    { id: string; action: AccessDecision; valid_days?: number | null; note?: string }
  >({
    mutationFn: ({ id, action, ...body }) => post<AccessRequest>(`/access-requests/${id}/${action}`, body),
    onSuccess: () => invalidateAccess(qc),
  })
}

export function useProductAccess(productId: string, enabled = true) {
  return useQuery<ProductAccess>({
    queryKey: KEYS.product(productId),
    queryFn: () => get<ProductAccess>(`/data-products/${productId}/access`),
    enabled: enabled && !!productId,
  })
}

export function useLatestReconcile() {
  return useQuery<RunSummary | null>({
    queryKey: KEYS.latest,
    queryFn: () => get<RunSummary | null>('/admin/access/reconcile/latest'),
  })
}

export function useReconcile() {
  const qc = useQueryClient()
  return useMutation<RunSummary, Error, { dry_run: boolean; force?: boolean }>({
    mutationFn: ({ dry_run, force = false }) =>
      post<RunSummary>(`/admin/access/reconcile?dry_run=${dry_run}&force=${force}`, {}),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: KEYS.latest })
      invalidateAccess(qc)
    },
  })
}

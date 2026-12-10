import { useAuth } from '../contexts/AuthContext'
import { createsProducts, deletesProduct, editsProduct } from '../lib/products'
import { useUserDomains } from './useProfile'
import type { DataProduct } from '../types'

type Product = Pick<DataProduct, 'domain_id'>

/** What the caller may do to data products, from their role and domain memberships. */
export function useProductRights() {
  const { user } = useAuth()
  const domains = useUserDomains(user?.id)
  const memberOf = (domains.data ?? []).map((d) => d.id)
  return {
    creates: createsProducts(user),
    edits: (product: Product) => editsProduct(user, memberOf, product.domain_id),
    deletes: (product: Product) => deletesProduct(user, memberOf, product.domain_id),
  }
}

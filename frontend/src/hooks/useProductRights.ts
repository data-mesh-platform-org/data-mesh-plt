import { useAuth } from '../contexts/AuthContext'
import { createsProducts, deletesProduct, editsProduct } from '../lib/products'
import { useUserDomains } from './useProfile'
import type { DataProduct } from '../types'

type Product = Pick<DataProduct, 'domain_id'>

/** What the caller may do to data products, from their role in each domain. */
export function useProductRights() {
  const { user } = useAuth()
  const { data: domains = [], isLoading } = useUserDomains(user?.id)
  return {
    /** Until this is false, no right is known, and none is granted. */
    isLoading,
    creates: createsProducts(user, domains),
    edits: (product: Product) => editsProduct(user, domains, product.domain_id),
    deletes: (product: Product) => deletesProduct(user, domains, product.domain_id),
  }
}

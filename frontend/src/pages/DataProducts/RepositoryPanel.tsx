import { useState } from 'react'
import Button from '../../components/ui/Button'
import { ArrowUpRightIcon } from '../../components/icons'
import { useAuth } from '../../contexts/AuthContext'
import { useAllDomains } from '../../hooks/useDomains'
import { canManageRepository } from '../../lib/products'
import CreateRepositoryModal from './CreateRepositoryModal'
import type { DataProduct, Implementation } from '../../types'

const LANGUAGE: Record<Implementation['language'], string> = { python: 'Python', scala: 'Scala' }
const ENGINE: Record<NonNullable<Implementation['engine']>, string> = { pyspark: 'PySpark', polars: 'Polars' }
const TEMPLATE: Record<NonNullable<Implementation['template']>, string> = { pipeline: 'Pipeline', 'ml-model': 'ML model' }

// The platform pins the scaffold by commit; a tag shows as it is.
const COMMIT = /^[0-9a-f]{40}$/

/** "Python · PySpark · Pipeline · scaffold v2.0.0" */
export function describeImplementation(impl: Implementation): string {
  const ref = COMMIT.test(impl.scaffold_ref) ? impl.scaffold_ref.slice(0, 7) : impl.scaffold_ref
  return [
    LANGUAGE[impl.language],
    impl.engine && ENGINE[impl.engine],
    impl.template && TEMPLATE[impl.template],
    `scaffold ${ref}`,
  ]
    .filter(Boolean)
    .join(' · ')
}

/**
 * The product's repository: created from here, with the language chosen in the
 * modal. A platform repository that holds no code yet can get the scaffold too.
 */
export default function RepositoryPanel({ product }: { product: DataProduct }) {
  const { user } = useAuth()
  const domains = useAllDomains()
  const [mode, setMode] = useState<'create' | 'apply' | null>(null)
  const impl = product.implementation
  const canManage = !impl && canManageRepository(product, domains.data ?? [], user)

  return (
    <div className="flex flex-col items-start gap-2 px-4 py-3.5 text-[12.5px]">
      {product.repo_url ? (
        <a
          href={product.repo_url}
          target="_blank"
          rel="noopener noreferrer"
          aria-label="Open repository"
          className="group inline-flex max-w-full items-center gap-1.5 break-all font-mono text-[11.5px] text-tx2 hover:text-tx"
        >
          {product.repo_url.replace(/^https?:\/\//, '')}
          <ArrowUpRightIcon size={13} className="shrink-0 text-tx3 group-hover:text-tx" />
        </a>
      ) : (
        <span className="text-tx2">No repository yet.</span>
      )}
      {impl ? (
        <>
          <span className="text-tx">{describeImplementation(impl)}</span>
          <span className="text-tx3">Deploys to dev on every push to main</span>
        </>
      ) : (
        product.repo_url && <span className="text-tx2">No code yet.</span>
      )}
      {canManage && (
        <Button variant="secondary" onClick={() => setMode(product.repo_url ? 'apply' : 'create')}>
          {product.repo_url ? 'Apply scaffold' : 'Create repository'}
        </Button>
      )}
      {mode && <CreateRepositoryModal product={product} mode={mode} open onClose={() => setMode(null)} />}
    </div>
  )
}

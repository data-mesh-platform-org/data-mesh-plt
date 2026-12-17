import { useState } from 'react'
import Button from '../../components/ui/Button'
import Modal from '../../components/ui/Modal'
import { ArrowUpRightIcon } from '../../components/icons'
import { useAuth } from '../../contexts/AuthContext'
import { useMoveToDomainIdentity } from '../../hooks/useDataProducts'
import { useAllDomains } from '../../hooks/useDomains'
import { canManageRepository, slugify } from '../../lib/products'
import CreateRepositoryModal from './CreateRepositoryModal'
import type { DataProduct, DomainWithMembers, Implementation } from '../../types'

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

const WAITING = "Waiting for the domain's Databricks identity"

/** The Databricks principal a domain's products deploy as in dev. */
export function domainPrincipal(domain: Pick<DomainWithMembers, 'name'>): string {
  return `dmplt-${slugify(domain.name)}-dev`
}

/** Admins move a repository scaffolded before domain identities to its domain. */
function MoveToDomainIdentity({ product, principal }: { product: DataProduct; principal: string }) {
  const move = useMoveToDomainIdentity()
  const [open, setOpen] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function confirm() {
    setError(null)
    try {
      await move.mutateAsync(product.id)
      setOpen(false)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  return (
    <>
      <Button variant="secondary" onClick={() => setOpen(true)}>
        Move to domain identity
      </Button>
      <Modal open={open} onClose={() => setOpen(false)} title="Move to domain identity">
        <div className="flex flex-col gap-3 text-[13px]">
          <p className="text-tx">{`The repository will deploy as ${principal}.`}</p>
          <p className="text-tx2">Transfers its dev schemas to the domain principal</p>
          {error && (
            <p role="alert" className="rounded-md border border-bad/30 bg-bad/10 px-2.5 py-1.5 text-bad">
              {error}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
            <Button onClick={confirm} loading={move.isPending}>Move</Button>
          </div>
        </div>
      </Modal>
    </>
  )
}

function RepositoryLink({ url }: { url: string | null | undefined }) {
  if (!url) return <span className="text-tx2">No repository yet.</span>
  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      aria-label="Open repository"
      className="group inline-flex max-w-full items-center gap-1.5 break-all font-mono text-[11.5px] text-tx2 hover:text-tx"
    >
      {url.replace(/^https?:\/\//, '')}
      <ArrowUpRightIcon size={13} className="shrink-0 text-tx3 group-hover:text-tx" />
    </a>
  )
}

function ImplementationLines({ impl, domain }: { impl: Implementation; domain?: DomainWithMembers }) {
  return (
    <>
      <span className="text-tx">{describeImplementation(impl)}</span>
      <span className="text-tx3">Deploys to dev on every push to main</span>
      {impl.identity === 'domain' && domain && (
        <span className="font-mono text-[11.5px] text-tx2">{`Deploys as ${domainPrincipal(domain)}`}</span>
      )}
    </>
  )
}

/** Only admins move a repository, and only once its domain has a principal. */
function canMoveToDomain(product: DataProduct, domain: DomainWithMembers | undefined, role?: string): boolean {
  const impl = product.implementation
  return (
    !!impl &&
    impl.identity !== 'domain' &&
    !!product.repo_url &&
    domain?.identity_status === 'ready' &&
    role === 'PLATFORM_ADMIN'
  )
}

/**
 * The product's repository: created from here, with the language chosen in the
 * modal. A platform repository that holds no code yet can get the scaffold too.
 * Repositories deploy as their domain's Databricks principal, so nothing is
 * created until the domain has one.
 */
export default function RepositoryPanel({ product }: { product: DataProduct }) {
  const { user } = useAuth()
  const domains = useAllDomains()
  const [mode, setMode] = useState<'create' | 'apply' | null>(null)
  const impl = product.implementation
  const domain = domains.data?.find((d) => d.id === product.domain_id)
  const identityReady = domain?.identity_status === 'ready'
  const canManage = !impl && canManageRepository(product, domains.data ?? [], user)

  return (
    <div className="flex flex-col items-start gap-2 px-4 py-3.5 text-[12.5px]">
      <RepositoryLink url={product.repo_url} />
      {impl ? (
        <ImplementationLines impl={impl} domain={domain} />
      ) : (
        product.repo_url && <span className="text-tx2">No code yet.</span>
      )}
      {canManage && (
        <>
          <Button
            variant="secondary"
            disabled={!identityReady}
            onClick={() => setMode(product.repo_url ? 'apply' : 'create')}
          >
            {product.repo_url ? 'Apply scaffold' : 'Create repository'}
          </Button>
          {!identityReady && <span className="text-tx3">{WAITING}</span>}
        </>
      )}
      {domain && canMoveToDomain(product, domain, user?.role) && (
        <MoveToDomainIdentity product={product} principal={domainPrincipal(domain)} />
      )}
      {mode && <CreateRepositoryModal product={product} mode={mode} open onClose={() => setMode(null)} />}
    </div>
  )
}

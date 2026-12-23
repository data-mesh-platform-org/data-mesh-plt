import { useId, useState } from 'react'
import Button from '../../components/ui/Button'
import Modal from '../../components/ui/Modal'
import Spinner from '../../components/ui/Spinner'
import { DatabricksIcon } from '../../components/icons'
import { ROW_INPUT_CLASS } from '../../components/rows/EditableRows'
import { useAuth } from '../../contexts/AuthContext'
import { useAccessTerms, useRequestAccess } from '../../hooks/useAccess'
import { useHasOwner } from '../../hooks/useHasOwner'
import { useUserDomains } from '../../hooks/useProfile'
import { tablesByName } from '../../lib/access'
import { domainAccessOf, writesIn } from '../../lib/domains'
import type { AccessRequest, AccessRequestInput, AccessTerms, RoleOption, UserDomain } from '../../types'

const LABEL = 'flex flex-col gap-1 text-[12px] font-medium text-tx2'

interface Props {
  open: boolean
  onClose: () => void
  productId: string
  productName: string
  /** The domain whose Owners decide. */
  producingDomain: string
  port: string
  /** Request for this domain from the start (an input port's domain, or a renewal of a domain grant). */
  presetDomainId?: string
  /** The approved access this request renews. */
  renews?: AccessRequest
}

function Grantee({
  forDomain,
  onForDomain,
  offerDomain,
  domains,
  domainId,
  onDomain,
}: {
  forDomain: boolean
  onForDomain: (value: boolean) => void
  offerDomain: boolean
  domains: UserDomain[]
  domainId: string
  onDomain: (id: string) => void
}) {
  return (
    <fieldset className="flex flex-col gap-1.5">
      <legend className="mb-1 text-[12px] font-medium text-tx2">For</legend>
      <div className="flex flex-wrap items-center gap-4">
        <label className="inline-flex items-center gap-1.5 text-tx">
          <input type="radio" name="access-grantee" checked={!forDomain} onChange={() => onForDomain(false)} />
          Me
        </label>
        {offerDomain && (
          <label className="inline-flex items-center gap-1.5 text-tx">
            <input type="radio" name="access-grantee" checked={forDomain} onChange={() => onForDomain(true)} />
            My domain
          </label>
        )}
      </div>
      {forDomain && (
        <label className={LABEL}>
          Domain
          <select className={ROW_INPUT_CLASS} value={domainId} onChange={(e) => onDomain(e.target.value)}>
            {domains.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>
        </label>
      )}
    </fieldset>
  )
}

function Roles({ roles, value, onChange }: { roles: RoleOption[]; value: string; onChange: (name: string) => void }) {
  return (
    <label className={LABEL}>
      Role
      <select className={ROW_INPUT_CLASS} value={value} onChange={(e) => onChange(e.target.value)}>
        {roles.map((r) => (
          <option key={r.name} value={r.name} disabled={!r.requestable}>
            {r.requestable ? r.name : `${r.name} (${r.access})`}
          </option>
        ))}
      </select>
    </label>
  )
}

/** What an approval gives: reading these tables, and where they are. */
function Tables({ tables }: { tables: string[] }) {
  const titleId = useId()
  if (tables.length === 0) return <p className="text-tx3">This port gives read access to no table</p>
  return (
    <div className="flex flex-col gap-1.5">
      <p id={titleId} className="text-[12px] font-medium text-tx2">
        Read access in <DatabricksIcon size={13} className="inline-block align-[-2px]" /> Databricks to
      </p>
      <ul aria-labelledby={titleId} className="max-h-40 overflow-y-auto rounded-md border border-line bg-raised/40 px-3 py-2">
        {tablesByName(tables).map(({ name, catalogs }) => (
          <li key={name} className="flex flex-wrap items-baseline justify-between gap-x-3">
            <span className="min-w-0 break-all font-mono text-[12px] text-tx">{name}</span>
            <span className="text-[12px] text-tx3">{catalogs.join(', ')}</span>
          </li>
        ))}
      </ul>
      <p className="text-[12px] text-tx3">Once approved, in each environment where the table exists.</p>
    </div>
  )
}

function Approver({ producingDomain, approvers }: { producingDomain: string; approvers: string }) {
  const listed = approvers ? ` · contract lists "${approvers}"` : ''
  const approver = useHasOwner(producingDomain)
    ? `owner of ${producingDomain}`
    : `a platform admin, since ${producingDomain} has no owner`
  return <p className="text-tx2">{`Approver: ${approver}${listed}`}</p>
}

function Terms({
  terms,
  accepted,
  onAccepted,
}: {
  terms: AccessTerms['terms']
  accepted: boolean
  onAccepted: (value: boolean) => void
}) {
  if (!terms) return <p className="text-tx3">The contract states no terms of use</p>
  const parts: [string, string][] = [
    ['Usage', terms.usage],
    ['Limitations', terms.limitations],
  ]
  return (
    <div className="flex flex-col gap-1.5 rounded-md border border-line bg-raised/40 px-3 py-2.5">
      <p className="font-medium text-tx">{`Terms of use (contract v${terms.version})`}</p>
      {parts
        .filter(([, text]) => text)
        .map(([label, text]) => (
          <div key={label}>
            <span className="text-[12px] text-tx3">{label}</span>
            <p className="text-tx">{text}</p>
          </div>
        ))}
      <label className="inline-flex items-center gap-1.5 text-tx">
        <input type="checkbox" checked={accepted} onChange={(e) => onAccepted(e.target.checked)} />
        I accept these terms
      </label>
    </div>
  )
}

/** The domains the caller may request for: those they are Owner or Steward of, or all of theirs for an admin. */
function useGranteeDomains(presetDomainId?: string) {
  const { user } = useAuth()
  const { data: mine = [] } = useUserDomains(user?.id)
  const domains = mine.filter((d) => writesIn(domainAccessOf(user, mine, d.id)))
  return { offerDomain: domains.length > 0 || !!presetDomainId, domains }
}

function requestableRoles(data: AccessTerms | undefined): RoleOption[] {
  return data ? data.roles.filter((r) => r.requestable) : []
}

function termsVersion(data: AccessTerms | undefined): string | null {
  return data?.terms ? data.terms.version : null
}

/** The first value that is set: what the person picked, else a default. */
function firstOf(...values: (string | undefined)[]): string {
  return values.find((v) => !!v) ?? ''
}

/** The form's state, with the defaults it falls back to until the person picks. */
function useAccessForm(data: AccessTerms | undefined, domains: UserDomain[], presetDomainId?: string, renews?: AccessRequest) {
  const [forDomain, setForDomain] = useState(!!presetDomainId)
  const [domainId, setDomainId] = useState(presetDomainId ?? '')
  const [role, setRole] = useState('')
  const [accepted, setAccepted] = useState(false)
  const [reason, setReason] = useState('')
  const readable = requestableRoles(data)
  const selectedRole = firstOf(role, renews?.role, readable[0]?.name)
  const selectedDomain = firstOf(domainId, domains[0]?.id)
  const body: AccessRequestInput = {
    grantee: forDomain ? { domain_id: selectedDomain } : 'me',
    role: selectedRole,
    reason,
    accept_terms_version: termsVersion(data),
    renews: renews?.id ?? null,
  }
  return {
    readable,
    forDomain,
    setForDomain,
    selectedDomain,
    setDomainId,
    selectedRole,
    setRole,
    accepted,
    setAccepted,
    reason,
    setReason,
    body,
    complete: !!selectedRole && (!data?.terms || accepted),
    reset: () => {
      setAccepted(false)
      setReason('')
    },
  }
}

type Form = ReturnType<typeof useAccessForm>

function Fields({
  data,
  form,
  offerDomain,
  domains,
  producingDomain,
}: {
  data: AccessTerms
  form: Form
  offerDomain: boolean
  domains: UserDomain[]
  producingDomain: string
}) {
  const approvers = data.roles.find((r) => r.name === form.selectedRole)?.first_level_approvers ?? ''
  return (
    <>
      <Grantee
        forDomain={form.forDomain}
        onForDomain={form.setForDomain}
        offerDomain={offerDomain}
        domains={domains}
        domainId={form.selectedDomain}
        onDomain={form.setDomainId}
      />
      <Roles roles={data.roles} value={form.selectedRole} onChange={form.setRole} />
      <Tables tables={data.tables} />
      <Approver producingDomain={producingDomain} approvers={approvers} />
      <Terms terms={data.terms} accepted={form.accepted} onAccepted={form.setAccepted} />
      <label className={LABEL}>
        Reason
        <input className={ROW_INPUT_CLASS} value={form.reason} onChange={(e) => form.setReason(e.target.value)} />
      </label>
    </>
  )
}

/**
 * Asks to read an output port: for oneself or for a domain, in one of the
 * contract's read roles, accepting the contract's terms of use.
 */
export default function RequestAccessModal({
  open,
  onClose,
  productId,
  productName,
  producingDomain,
  port,
  presetDomainId,
  renews,
}: Props) {
  const terms = useAccessTerms(productId, port, open)
  const request = useRequestAccess()
  const { offerDomain, domains } = useGranteeDomains(presetDomainId)
  const form = useAccessForm(terms.data, domains, presetDomainId, renews)
  const [error, setError] = useState<string | null>(null)
  const data = terms.data
  const requestable = !!data && form.readable.length > 0

  function close() {
    form.reset()
    setError(null)
    onClose()
  }

  async function submit() {
    setError(null)
    try {
      await request.mutateAsync({ productId, port, body: form.body })
      close()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  return (
    <Modal open={open} onClose={close} title={renews ? 'Renew access' : 'Request access'}>
      <div className="flex flex-col gap-4 text-[13px]">
        <p className="font-mono text-[12px] text-tx">{`${port} · ${productName} (${producingDomain})`}</p>
        {terms.isLoading && <Spinner size="sm" />}
        {data && !requestable && (
          <p className="rounded-md border border-warn/30 bg-warn/10 px-2.5 py-1.5 text-warn">
            This contract offers no read access
          </p>
        )}
        {data && requestable && (
          <Fields data={data} form={form} offerDomain={offerDomain} domains={domains} producingDomain={producingDomain} />
        )}
        {error && (
          <p role="alert" className="rounded-md border border-bad/30 bg-bad/10 px-2.5 py-1.5 text-bad">
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={close}>
            Cancel
          </Button>
          {requestable && (
            <Button onClick={submit} disabled={request.isPending || !form.complete}>
              {request.isPending ? 'Requesting…' : 'Request'}
            </Button>
          )}
        </div>
      </div>
    </Modal>
  )
}

import { useId, useState, type ReactNode } from 'react'
import Button from '../../components/ui/Button'
import { useDecideAccessRequest } from '../../hooks/useAccess'
import type { AccessRequest } from '../../types'

// How long an approval lasts; 90 days unless the approver picks otherwise.
const VALIDITY: [number | null, string][] = [
  [30, '30 days'],
  [90, '90 days'],
  [180, '180 days'],
]
const NO_EXPIRY: [number | null, string] = [null, 'No expiry']

// An open decision: one compact row, sized to its content.
const PANEL = 'flex max-w-full flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-line bg-panel px-3 py-2'
// A validity choice, styled as the Marketplace filter pills; the radio inside
// stays focusable and checkable, only hidden from sight.
const PILL =
  'inline-flex h-7 cursor-pointer items-center rounded-full border border-line px-3 text-[12px] font-medium text-tx2 transition-colors duration-150 hover:border-line2 hover:text-tx peer-checked:border-tx3 peer-checked:bg-raised peer-checked:text-tx peer-focus-visible:ring-2 peer-focus-visible:ring-accent/30'

function Validity({ value, onChange, isAdmin }: { value: number | null; onChange: (v: number | null) => void; isAdmin: boolean }) {
  // Each request's choices form their own radio group.
  const name = useId()
  const options = isAdmin ? [...VALIDITY, NO_EXPIRY] : VALIDITY
  return (
    <fieldset className="flex flex-wrap items-center gap-1.5">
      <legend className="sr-only">Valid for</legend>
      {options.map(([days, label]) => (
        <label key={label}>
          <input type="radio" className="peer sr-only" name={name} checked={value === days} onChange={() => onChange(days)} />
          <span className={PILL}>{label}</span>
        </label>
      ))}
    </fieldset>
  )
}

function Actions({ onCancel, children }: { onCancel: () => void; children: ReactNode }) {
  return (
    <div className="flex items-center gap-1.5">
      <Button size="sm" variant="ghost" onClick={onCancel}>
        Cancel
      </Button>
      {children}
    </div>
  )
}

function ApprovePanel({
  isAdmin,
  busy,
  onConfirm,
  onCancel,
}: {
  isAdmin: boolean
  busy: boolean
  onConfirm: (days: number | null) => void
  onCancel: () => void
}) {
  const [days, setDays] = useState<number | null>(90)
  return (
    <div className={`${PANEL} w-fit`}>
      <span aria-hidden="true" className="text-[12px] text-tx3">
        Valid for
      </span>
      <Validity value={days} onChange={setDays} isAdmin={isAdmin} />
      <Actions onCancel={onCancel}>
        <Button size="sm" loading={busy} onClick={() => onConfirm(days)}>
          Confirm approval
        </Button>
      </Actions>
    </div>
  )
}

function RejectPanel({ busy, onConfirm, onCancel }: { busy: boolean; onConfirm: (note: string) => void; onCancel: () => void }) {
  const [note, setNote] = useState('')
  return (
    <div className={`${PANEL} w-full sm:max-w-xl`}>
      <label className="flex min-w-[200px] flex-1 items-center gap-2 text-[12px] text-tx3">
        Why
        <input
          className="form-input !py-1 text-[12.5px]"
          placeholder="Tell the requester why"
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
      </label>
      <Actions onCancel={onCancel}>
        <Button size="sm" variant="danger" loading={busy} disabled={!note.trim()} onClick={() => onConfirm(note.trim())}>
          Confirm rejection
        </Button>
      </Actions>
    </div>
  )
}

/** Approve (for 30, 90 or 180 days; no expiry for admins) or reject (with a note). */
export default function DecideButtons({ request, isAdmin }: { request: AccessRequest; isAdmin: boolean }) {
  const decide = useDecideAccessRequest()
  const [open, setOpen] = useState<'approve' | 'reject' | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function run(body: { action: 'approve'; valid_days: number | null } | { action: 'reject'; note: string }) {
    setError(null)
    try {
      await decide.mutateAsync({ id: request.id, ...body })
      setOpen(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  function close() {
    setOpen(null)
    setError(null)
  }

  return (
    <div className="flex flex-col gap-2 text-[12.5px]">
      {open === null && (
        <div className="flex gap-2">
          <Button size="sm" onClick={() => setOpen('approve')}>
            Approve
          </Button>
          <Button size="sm" variant="secondary" onClick={() => setOpen('reject')}>
            Reject
          </Button>
        </div>
      )}
      {open === 'approve' && (
        <ApprovePanel
          isAdmin={isAdmin}
          busy={decide.isPending}
          onConfirm={(days) => run({ action: 'approve', valid_days: days })}
          onCancel={close}
        />
      )}
      {open === 'reject' && (
        <RejectPanel busy={decide.isPending} onConfirm={(note) => run({ action: 'reject', note })} onCancel={close} />
      )}
      {error && (
        <p role="alert" className="text-bad">
          {error}
        </p>
      )}
    </div>
  )
}

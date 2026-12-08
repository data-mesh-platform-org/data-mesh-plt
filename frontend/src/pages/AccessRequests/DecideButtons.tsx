import { useState } from 'react'
import Button from '../../components/ui/Button'
import { ROW_INPUT_CLASS } from '../../components/rows/EditableRows'
import { useDecideAccessRequest } from '../../hooks/useAccess'
import type { AccessRequest } from '../../types'

// How long an approval lasts; 90 days unless the approver picks otherwise.
const VALIDITY: [number, string][] = [
  [30, '30 days'],
  [90, '90 days'],
  [180, '180 days'],
]

function Validity({ value, onChange, isAdmin }: { value: number | null; onChange: (v: number | null) => void; isAdmin: boolean }) {
  return (
    <fieldset className="flex flex-wrap items-center gap-3">
      <legend className="sr-only">Valid for</legend>
      {VALIDITY.map(([days, label]) => (
        <label key={days} className="inline-flex items-center gap-1.5 text-tx">
          <input type="radio" name="validity" checked={value === days} onChange={() => onChange(days)} />
          {label}
        </label>
      ))}
      {isAdmin && (
        <label className="inline-flex items-center gap-1.5 text-tx">
          <input type="radio" name="validity" checked={value === null} onChange={() => onChange(null)} />
          No expiry
        </label>
      )}
    </fieldset>
  )
}

/** Approve (for 30, 90 or 180 days; no expiry for admins) or reject (with a note). */
export default function DecideButtons({ request, isAdmin }: { request: AccessRequest; isAdmin: boolean }) {
  const decide = useDecideAccessRequest()
  const [open, setOpen] = useState<'approve' | 'reject' | null>(null)
  const [days, setDays] = useState<number | null>(90)
  const [note, setNote] = useState('')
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

  return (
    <div className="flex flex-col gap-2 text-[12.5px]">
      <div className="flex gap-2">
        <Button size="sm" onClick={() => setOpen('approve')}>
          Approve
        </Button>
        <Button size="sm" variant="secondary" onClick={() => setOpen('reject')}>
          Reject
        </Button>
      </div>
      {open === 'approve' && (
        <div className="flex flex-col gap-2 rounded-md border border-line px-3 py-2">
          <Validity value={days} onChange={setDays} isAdmin={isAdmin} />
          <Button size="sm" disabled={decide.isPending} onClick={() => run({ action: 'approve', valid_days: days })}>
            Confirm approval
          </Button>
        </div>
      )}
      {open === 'reject' && (
        <div className="flex flex-col gap-2 rounded-md border border-line px-3 py-2">
          <label className="flex flex-col gap-1 text-[12px] font-medium text-tx2">
            Why
            <input className={ROW_INPUT_CLASS} value={note} onChange={(e) => setNote(e.target.value)} />
          </label>
          <Button
            size="sm"
            variant="danger"
            disabled={decide.isPending || !note.trim()}
            onClick={() => run({ action: 'reject', note: note.trim() })}
          >
            Confirm rejection
          </Button>
        </div>
      )}
      {error && (
        <p role="alert" className="text-bad">
          {error}
        </p>
      )}
    </div>
  )
}

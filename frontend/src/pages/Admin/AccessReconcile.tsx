import { useState } from 'react'
import PageHeader from '../../components/PageHeader'
import Button from '../../components/ui/Button'
import Modal from '../../components/ui/Modal'
import Spinner from '../../components/ui/Spinner'
import { useLatestReconcile, useReconcile } from '../../hooks/useAccess'
import type { RunSummary } from '../../types'

const PANEL = 'rounded-xl border border-line bg-panel px-4 py-3.5 text-[13px]'

function Counts({ run }: { run: RunSummary }) {
  const counts: [string, number][] = [
    ['Added', run.added],
    ['Removed', run.removed],
    ['Waiting', run.waiting],
    ['Errors', run.errors],
  ]
  return (
    <dl className="grid grid-cols-4 gap-3">
      {counts.map(([name, value]) => (
        <div key={name}>
          <dt className="text-[12px] text-tx3">{name}</dt>
          <dd className="font-mono text-[15px] text-tx">{value}</dd>
        </div>
      ))}
    </dl>
  )
}

function Latest({ run }: { run: RunSummary | null | undefined }) {
  return (
    <section aria-label="Latest pass" className={PANEL}>
      <h2 className="mb-2 text-[13px] font-semibold text-tx">Latest pass</h2>
      {!run ? (
        <p className="text-tx3">No pass has run yet</p>
      ) : (
        <div className="flex flex-col gap-2">
          <p className="text-tx2">
            {`${run.started_at.slice(0, 16).replace('T', ' ')} UTC${run.dry_run ? ' · dry run' : ''}${run.forced ? ' · forced' : ''}`}
          </p>
          <Counts run={run} />
          {run.stopped && <p className="text-warn">{`Stopped: ${run.stop_reason}`}</p>}
        </div>
      )}
    </section>
  )
}

function change(c: RunSummary['changes'][number]) {
  return `${c.action} ${c.privilege} on ${c.securable} ${c.action === 'add' ? 'to' : 'from'} ${c.principal}`
}

function DryRun({ run }: { run: RunSummary }) {
  return (
    <section aria-label="Dry run" className={PANEL}>
      <h2 className="mb-2 text-[13px] font-semibold text-tx">Dry run</h2>
      {run.stopped && <p className="mb-2 text-warn">{`Would stop: ${run.stop_reason}`}</p>}
      {run.changes.length === 0 ? (
        <p className="text-tx3">Nothing would change</p>
      ) : (
        <ul className="font-mono text-[11.5px] text-tx2">
          {run.changes.map((c) => (
            <li key={`${c.action}-${c.securable}-${c.principal}-${c.privilege}`}>{change(c)}</li>
          ))}
        </ul>
      )}
    </section>
  )
}

/**
 * The hourly reconcile, for admins: what the last pass did, a dry run of the
 * next one, and Force when the removal limit stopped the last pass.
 */
export default function AccessReconcile() {
  const latest = useLatestReconcile()
  const reconcile = useReconcile()
  const [dryRun, setDryRun] = useState<RunSummary | null>(null)
  const [confirming, setConfirming] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function run(args: { dry_run: boolean; force?: boolean }) {
    setError(null)
    try {
      const result = await reconcile.mutateAsync(args)
      if (args.dry_run) setDryRun(result)
      setConfirming(false)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Access reconciliation"
        subtitle="Keeps Unity Catalog in step with approved access, every hour"
        actions={
          <div className="flex gap-2">
            <Button variant="secondary" disabled={reconcile.isPending} onClick={() => run({ dry_run: true })}>
              Dry run
            </Button>
            {latest.data?.stopped && (
              <Button variant="danger" disabled={reconcile.isPending} onClick={() => setConfirming(true)}>
                Force
              </Button>
            )}
          </div>
        }
      />
      {latest.isLoading ? <Spinner /> : <Latest run={latest.data} />}
      {error && (
        <p role="alert" className="rounded-md border border-bad/30 bg-bad/10 px-2.5 py-1.5 text-[13px] text-bad">
          {error}
        </p>
      )}
      {dryRun && <DryRun run={dryRun} />}
      <Modal open={confirming} onClose={() => setConfirming(false)} title="Force the pass?" size="sm">
        <p className="mb-4 text-[13px] text-tx2">
          The last pass stopped because it would remove more grants than its limit allows. Review a dry run first:
          forcing applies every removal.
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={() => setConfirming(false)}>
            Cancel
          </Button>
          <Button variant="danger" loading={reconcile.isPending} onClick={() => run({ dry_run: false, force: true })}>
            Force the pass
          </Button>
        </div>
      </Modal>
    </div>
  )
}

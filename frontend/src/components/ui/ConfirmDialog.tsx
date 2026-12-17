import type { ReactNode } from 'react'
import Button from './Button'
import Modal from './Modal'

/**
 * A destructive action, asked once more: what it ends, then Cancel or the
 * action. Looks like the delete confirmations; a failure shows inside it.
 */
export default function ConfirmDialog({
  open,
  title,
  confirmLabel,
  busy = false,
  error,
  onConfirm,
  onClose,
  children,
}: {
  open: boolean
  title: string
  confirmLabel: string
  busy?: boolean
  error?: string | null
  onConfirm: () => void
  onClose: () => void
  children: ReactNode
}) {
  return (
    <Modal open={open} onClose={onClose} title={title} size="sm">
      <div className="mb-6 space-y-2 text-[13px] text-tx2">{children}</div>
      <div className="flex justify-end gap-3">
        <Button variant="secondary" onClick={onClose}>
          Cancel
        </Button>
        <Button variant="danger" loading={busy} onClick={onConfirm}>
          {confirmLabel}
        </Button>
      </div>
      {error && (
        <p role="alert" className="mt-3 text-[13px] text-bad">
          {error}
        </p>
      )}
    </Modal>
  )
}

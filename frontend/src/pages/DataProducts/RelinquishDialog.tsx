import ConfirmDialog from '../../components/ui/ConfirmDialog'
import type { AccessRequest } from '../../types'

/**
 * Asks before approved access is given up, wherever the button is. A person
 * only ever holds their own grant, so it reads "You"; a domain's grant names
 * the domain, because every member loses it, not only whoever clicked.
 */
export default function RelinquishDialog({
  request,
  open,
  busy,
  error,
  onConfirm,
  onClose,
}: {
  request: AccessRequest
  open: boolean
  busy: boolean
  error: string | null
  onConfirm: () => void
  onClose: () => void
}) {
  const reader = request.grantee_domain_id ? `${request.grantee_label} (domain)` : 'You'
  return (
    <ConfirmDialog
      open={open}
      title="Relinquish access"
      confirmLabel="Relinquish"
      busy={busy}
      error={error}
      onConfirm={onConfirm}
      onClose={onClose}
    >
      <p>
        <span className="font-medium text-tx">{reader}</span> will no longer read{' '}
        <span className="font-mono text-tx">{`${request.product_name} · ${request.port_name}`}</span>.
      </p>
      <p className="text-xs text-tx3">The access ends right away. Reading it again takes a new request and its approval.</p>
    </ConfirmDialog>
  )
}

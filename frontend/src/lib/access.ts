import type { GrantState } from '../types'

// Who approves, rejects and revokes: a producing domain's Data Owner, or an admin.
const DECIDERS = ['PLATFORM_ADMIN', 'DATA_OWNER']

export function decides(role: string | undefined): boolean {
  return !!role && DECIDERS.includes(role)
}

/** One line per table of what the last reconcile found. */
export function stateLine(state: GrantState): string {
  switch (state.result) {
    case 'applied':
      return `reads ${state.securable}`
    case 'waiting_for_table':
      return `waiting for table in ${state.environment}`
    case 'no_databricks_principal':
      return `no Databricks account for ${state.principal}`
    default:
      return `error: ${state.detail}`
  }
}

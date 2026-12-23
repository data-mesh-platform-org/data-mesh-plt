import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { afterEach, describe, it, expect, vi } from 'vitest'
import DataContractForm from './DataContractForm'
import { emptyServer } from './contractMetadata'
import { emptyRule } from '../../lib/qualityRules'
import { makeDomain, makeMember, makeUser } from '../../test/fixtures'
import type { DataContract, DomainWithMembers, User } from '../../types'

const COMMERCE = makeDomain({ name: 'commerce', members: [] })
let domains: DomainWithMembers[] = [COMMERCE]
let role: User['role'] = 'PLATFORM_ADMIN'

vi.mock('../../hooks/useDomains', () => ({ useAllDomains: () => ({ data: domains, isLoading: false }) }))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ user: makeUser({ role }) }) }))

const contract: DataContract = {
  id: 'c1', title: 'Orders', version: '1.0.0', owner: 'alice', domain: 'commerce', domain_id: 'd1',
  tier: 4, status: 'draft', models: { fields: [], quality: [] },
  servicelevels: { properties: [] },
  description: { purpose: 'p', usage: '', limitations: '' },
  team_members: [{ username: 'alice', name: '', role: 'owner' }],
  support: [{ channel: '#c', url: '', tool: 'slack', scope: '' }],
  servers: [{ ...emptyServer(), server: 'prod', catalog: 'c', schema_name: 's' }],
  created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z',
}

const renderForm = (value = contract) => {
  const onSubmit = vi.fn()
  render(<DataContractForm defaultValues={value} onSubmit={onSubmit} onCancel={vi.fn()} isSubmitting={false} />)
  return onSubmit
}

const change = (element: HTMLElement, value: string) => fireEvent.change(element, { target: { value } })

describe('DataContractForm metadata', () => {
  it('shows every section at tier 4, submits an edited description and keeps the other sections', async () => {
    const onSubmit = renderForm()
    for (const label of ['Description', 'Team Members', 'Support', 'Servers']) {
      expect(screen.getByRole('heading', { name: label })).toBeInTheDocument()
    }
    change(screen.getByLabelText('Usage'), 'reporting')
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce())
    expect(onSubmit.mock.calls[0][0]).toMatchObject({
      description: { purpose: 'p', usage: 'reporting', limitations: '' },
      team_members: contract.team_members, support: contract.support, servers: contract.servers,
    })
  })

  it('blocks submit and names every problem at once, including an incomplete server', async () => {
    const onSubmit = renderForm({
      ...contract, tier: 2, servers: [{ ...emptyServer(), server: 'prod' }],
      servicelevels: { properties: [
        { property: 'freshness', value: 24, unit: 'h' }, { property: 'availability', value: 99.9, unit: '%' },
      ] },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    expect(await screen.findByText('Server 1 (databricks) needs Catalog, Schema')).toBeInTheDocument()
    expect(screen.getByText('At least one schema field is required for Tier 2')).toBeInTheDocument()
    expect(onSubmit).not.toHaveBeenCalled()
  })
})

describe('DataContractForm servers of a new contract', () => {
  const sales = makeDomain({ id: 'd2', name: 'Sales & Co', schema_name: 'sales' })
  const goldOf = (schema: string) =>
    ['dev', 'pre', 'pro'].map((env) => ({
      ...emptyServer(), server: env, environment: env, catalog: env, schema_name: schema,
    }))

  const schemas = () => screen.queryAllByPlaceholderText('Schema').map((i) => (i as HTMLInputElement).value)

  function newContract() {
    domains = [{ ...COMMERCE, schema_name: 'commerce' }, sales]
    const onSubmit = vi.fn()
    render(<DataContractForm onSubmit={onSubmit} onCancel={vi.fn()} isSubmitting={false} />)
    return onSubmit
  }
  const pick = (id: string) => change(screen.getByRole('combobox', { name: 'Domain' }), id)

  afterEach(() => { domains = [COMMERCE] })

  it('are the gold schema of the chosen domain, in each environment', async () => {
    const onSubmit = newContract()
    expect(schemas()).toEqual([])
    pick('d1')
    expect(schemas()).toEqual(['g_commerce', 'g_commerce', 'g_commerce'])
    pick('d2')
    change(screen.getByLabelText('Title'), 'Orders')
    change(screen.getByLabelText('Owner'), 'alice')
    fireEvent.click(screen.getByRole('button', { name: 'Create Contract' }))
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce())
    expect(onSubmit.mock.calls[0][0].servers).toEqual(goldOf('g_sales'))
  })

  it('stay as the person left them when the domain changes', () => {
    newContract()
    pick('d1')
    change(screen.getAllByPlaceholderText('Schema')[0], 'legacy')
    pick('d2')
    expect(schemas()).toEqual(['legacy', 'g_commerce', 'g_commerce'])
  })

  it('do not come back once removed', () => {
    newContract()
    pick('d1')
    for (let left = 3; left > 0; left--) fireEvent.click(screen.getAllByRole('button', { name: 'Remove' })[0])
    pick('d2')
    expect(schemas()).toEqual([])
  })

  it('are never filled in a contract that exists', () => {
    domains = [{ ...COMMERCE, schema_name: 'commerce' }, sales]
    renderForm({ ...contract, servers: [] })
    pick('d2')
    expect(schemas()).toEqual([])
  })
})

describe('DataContractForm quality rules', () => {
  it('blocks saving a rule whose column was removed', async () => {
    const email = {
      name: 'email', type: 'string' as const, description: '', nullable: true, primary_key: false,
      classification: '' as const, unique: false, physical_type: '',
    }
    const onSubmit = renderForm({
      ...contract,
      tier: 3,
      models: { fields: [email], quality: [{ ...emptyRule(), column: 'gone' }] },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    expect(await screen.findByText("Rule 1: column 'gone' is not a schema field")).toBeInTheDocument()
    expect(onSubmit).not.toHaveBeenCalled()
  })
})

describe('DataContractForm service levels', () => {
  const email = {
    name: 'email', type: 'string' as const, description: '', nullable: true, primary_key: false,
    classification: '' as const, unique: false, physical_type: '',
  }
  const tier2 = {
    ...contract,
    tier: 2 as const,
    models: { fields: [email], quality: [] },
    servicelevels: { properties: [
      { property: 'freshness', value: 24, unit: 'h' },
      { property: 'availability', value: 99.9, unit: '%' },
      { property: 'frequency', value: 1, unit: 'd' },
    ] },
  }

  it('submits structured service levels and keeps hidden ones', async () => {
    const onSubmit = renderForm(tier2)
    fireEvent.change(screen.getByLabelText('Freshness *'), { target: { value: '12' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce())
    expect(onSubmit.mock.calls[0][0].servicelevels.properties).toEqual([
      { property: 'freshness', value: 12, unit: 'h' },
      { property: 'availability', value: 99.9, unit: '%' },
      { property: 'frequency', value: 1, unit: 'd' },
    ])
  })

  it('rejects a number without a unit', async () => {
    const onSubmit = renderForm(tier2)
    fireEvent.change(screen.getByLabelText('Freshness unit'), { target: { value: '' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    expect(await screen.findByText('Pick a unit')).toBeInTheDocument()
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('saves at tier 4 although a hidden level has a number but no unit', async () => {
    const onSubmit = renderForm({ ...contract, servicelevels: { properties: [
      { property: 'latency', value: 30, unit: null },
    ] } })
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce())
    expect(onSubmit.mock.calls[0][0].servicelevels.properties).toEqual([])
  })

  it('clears the shown levels at tier 4 but keeps hidden ones', async () => {
    const onSubmit = renderForm({ ...tier2, tier: 4 })
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce())
    expect(onSubmit.mock.calls[0][0].servicelevels.properties).toEqual([
      { property: 'frequency', value: 1, unit: 'd' },
    ])
  })
})

describe('DataContractForm status', () => {
  const props = { onSubmit: vi.fn(), onCancel: vi.fn(), isSubmitting: false }

  it('has no status field: the status moves with the page actions', () => {
    render(<DataContractForm defaultValues={contract} {...props} />)
    expect(screen.queryByText('Status')).toBeNull()
    expect(screen.queryByRole('option', { name: 'Active' })).toBeNull()
  })

  it('tells a new contract it is saved as a draft', () => {
    const { unmount } = render(<DataContractForm {...props} />)
    expect(screen.getByText('Saved as a draft. Submit it for review when it is ready.')).toBeInTheDocument()
    unmount()
    render(<DataContractForm defaultValues={contract} {...props} />)
    expect(screen.queryByText('Saved as a draft. Submit it for review when it is ready.')).toBeNull()
  })

  it('saves without a status', async () => {
    const onSubmit = vi.fn()
    render(<DataContractForm defaultValues={contract} {...props} onSubmit={onSubmit} />)
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce())
    expect(onSubmit.mock.calls[0][0]).not.toHaveProperty('status')
  })
})

describe('DataContractForm tiers', () => {
  it('classifies the tier with the wizard and enforces tier 1 on create', async () => {
    const onSubmit = vi.fn()
    const onCancel = vi.fn()
    render(<DataContractForm showWizard onSubmit={onSubmit} onCancel={onCancel} isSubmitting={false} />)
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(onCancel).toHaveBeenCalledOnce()

    for (let i = 0; i < 3; i++) fireEvent.click(screen.getByRole('button', { name: 'No' }))
    change(screen.getByDisplayValue('Tier 4 — Experimental / Sandbox'), '2')
    expect(screen.getByText('Tier 2 — Business Important', { selector: 'span' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Restart' }))
    fireEvent.click(screen.getByRole('button', { name: 'Yes' }))

    change(screen.getByLabelText('Title'), 'Orders')
    change(screen.getByLabelText('Owner'), 'alice')
    change(screen.getByDisplayValue('Select a domain'), 'd1')
    change(screen.getByLabelText('Freshness *'), 'soon')
    change(screen.getByLabelText('Availability *'), '99.9')
    fireEvent.click(screen.getByRole('button', { name: 'Create Contract' }))
    expect(await screen.findByText('Use a number, or clear the unit to keep text')).toBeInTheDocument()
    expect(screen.getAllByText('Required for Tier 1')).toHaveLength(2)

    change(screen.getByLabelText('Freshness *'), '24')
    change(screen.getByLabelText('Retention *'), '365')
    change(screen.getByLabelText('Latency *'), '1')
    fireEvent.click(screen.getByRole('button', { name: 'Create Contract' }))
    expect(await screen.findByText('At least one schema field is required for Tier 1')).toBeInTheDocument()
    expect(screen.getByText('At least one quality rule is required for Tier 1')).toBeInTheDocument()
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('requires freshness and availability at tier 2', async () => {
    renderForm()
    change(screen.getByDisplayValue('Tier 4 — Experimental / Sandbox'), '2')
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    expect(await screen.findAllByText('Required for Tier 2')).toHaveLength(2)
  })
})

describe('DataContractForm domains', () => {
  afterEach(() => {
    domains = [COMMERCE]
    role = 'PLATFORM_ADMIN'
  })

  const optionsFor = (status: DataContract['status']) => {
    role = 'USER'
    domains = [
      makeDomain({ id: 'd1', name: 'commerce', members: [makeMember('steward')] }),
      makeDomain({ id: 'd2', name: 'risk', members: [makeMember('steward')] }),
      makeDomain({ id: 'd3', name: 'people', members: [makeMember('owner')] }),
    ]
    renderForm({ ...contract, status })
    const select = screen.getByDisplayValue('commerce')
    return [...select.querySelectorAll('option')].map((o) => o.textContent)
  }

  it.each(['active', 'deprecated'] as const)('moves an %s contract only to a domain the user owns', (status) => {
    expect(optionsFor(status)).toEqual(['Select a domain', 'commerce', 'people'])
  })

  it('moves a draft to any domain the user writes in', () => {
    expect(optionsFor('draft')).toEqual(['Select a domain', 'commerce', 'people', 'risk'])
  })

  it('offers only the domains where the user is Owner or Steward', () => {
    role = 'USER'
    domains = [
      makeDomain({ id: 'd1', name: 'commerce', members: [makeMember('owner')] }),
      makeDomain({ id: 'd2', name: 'risk', members: [makeMember('steward')] }),
      makeDomain({ id: 'd3', name: 'people', members: [makeMember('member')] }),
      makeDomain({ id: 'd4', name: 'legal', members: [] }),
    ]
    render(<DataContractForm onSubmit={vi.fn()} onCancel={vi.fn()} isSubmitting={false} />)
    const select = screen.getByDisplayValue('Select a domain')
    expect([...select.querySelectorAll('option')].map((o) => o.textContent)).toEqual(['Select a domain', 'commerce', 'risk'])
  })
})

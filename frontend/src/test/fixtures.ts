import { toInput } from '../lib/products'
import type {
  AccessRequest,
  DataContract,
  DataProduct,
  DataProductInput,
  DomainMember,
  DomainRole,
  DomainWithMembers,
  InputPort,
  OutputPort,
  User,
  UserDomain,
} from '../types'

// Small builders for the catalog types; each test overrides only what it cares about.

export function makeContract(over: Partial<DataContract> = {}): DataContract {
  return {
    id: 'c1',
    title: 'orders',
    version: '1.0.0',
    owner: 'alice',
    domain: 'Sales',
    domain_id: 'd1',
    tier: 2,
    status: 'active',
    models: { fields: [], quality: [] },
    servicelevels: { properties: [] },
    description: { purpose: '', usage: '', limitations: '' },
    team_members: [],
    support: [],
    servers: [],
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    ...over,
  }
}

export function makeInput(over: Partial<InputPort> = {}): InputPort {
  return {
    id: 'i1',
    name: 'orders',
    contract_id: 'c1',
    version: '1.0.0',
    deprecated: false,
    authoritative_definitions: [],
    tags: [],
    custom_properties: [],
    contract: null,
    produced_by: [],
    platforms: ['databricks'],
    ...over,
  }
}

export function makeOutput(over: Partial<OutputPort> = {}): OutputPort {
  return {
    id: 'o1',
    name: 'orders',
    contract_id: 'c1',
    version: '1.0.0',
    type: 'tables',
    description: null,
    deprecated: false,
    authoritative_definitions: [],
    input_contracts: [],
    tags: [],
    custom_properties: [],
    synonyms: [],
    context: {},
    sbom: [],
    contract: null,
    consumed_by: [],
    platforms: ['databricks'],
    ...over,
  }
}

export function makeProduct(over: Partial<DataProduct> = {}): DataProduct {
  return {
    id: 'p1',
    name: 'Orders product',
    description: { purpose: 'Orders, one row per order line.', usage: '', limitations: '' },
    domain_id: 'd1',
    domain: 'Sales',
    status: 'active',
    deprecated: false,
    version: null,
    type: null,
    tenant: null,
    tags: [],
    synonyms: [],
    context: {},
    team: {},
    support: [],
    custom_properties: [],
    authoritative_definitions: [],
    input_ports: [],
    output_ports: [makeOutput()],
    management_ports: [],
    repo_url: 'https://github.com/org/orders',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    ...over,
  }
}

/** What the form submits for a product: `makeProduct` without what the API computes. */
export function makeProductInput(over: Partial<DataProductInput> = {}): DataProductInput {
  return { ...toInput(makeProduct()), ...over }
}

/** A member with this role; the username follows the id unless given. */
export function makeMember(role: DomainRole, user_id = 'u1', username = user_id): DomainMember {
  return { user_id, username, role }
}

/** One of the caller's own domains, as `GET /users/{id}/domains` lists it. */
export function makeUserDomain(role: DomainRole, over: Partial<UserDomain> = {}): UserDomain {
  return { id: 'd1', name: 'Sales', role, ...over }
}

export function makeDomain(over: Partial<DomainWithMembers> = {}): DomainWithMembers {
  return {
    id: 'd1',
    name: 'Sales',
    description: 'Sales domain',
    members: [makeMember('owner', 'u1', 'alice'), makeMember('steward', 'u2', 'bob')],
    contract_count: 1,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    identity_status: 'ready',
    databricks_client_id: 'app-sales',
    schema_name: 'sales',
    ...over,
  }
}

export function makeUser(over: Partial<User> = {}): User {
  return { id: 'u1', username: 'alice', email: 'alice@example.com', role: 'USER', ...over }
}

export function makeAccessRequest(over: Partial<AccessRequest> = {}): AccessRequest {
  return {
    id: 'r1',
    product_id: 'p1',
    port_name: 'exposicao',
    contract_id: 'c1',
    role: 'read',
    grantee_user_id: 'u1',
    grantee_domain_id: null,
    status: 'pending',
    reason: '',
    decision_note: '',
    terms_version: null,
    terms_accepted_at: null,
    expires_at: null,
    renews_id: null,
    requested_by: 'u1',
    decided_by: null,
    created_at: '2026-12-01T00:00:00Z',
    decided_at: null,
    product_name: 'Exposicao',
    producing_domain_id: 'd1',
    grantee_label: 'ana',
    requested_by_name: 'ana',
    decided_by_name: '',
    states: [],
    warnings: [],
    ...over,
  }
}

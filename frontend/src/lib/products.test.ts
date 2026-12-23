import { describe, it, expect } from 'vitest'
import {
  MANAGEMENT_CONTENTS,
  PRODUCT_STATUSES,
  PRODUCT_TYPES,
  canManageRepository,
  createsProducts,
  deletesProduct,
  editsProduct,
  isMajorMove,
  newerVersion,
  producersByContract,
  publishOutput,
  removablePort,
  removePort,
  slugify,
  switchInput,
  toInput,
} from './products'
import { makeDomain, makeInput, makeMember, makeOutput, makeProduct } from '../test/fixtures'
import type { ContractSummary, UserDomain } from '../types'

const v11: ContractSummary = { title: 'Orders', status: 'active', version: '1.1.0', domain: 'Sales' }
const v20: ContractSummary = { ...v11, version: '2.0.0' }

describe('PRODUCT_STATUSES', () => {
  it('are the five ODPS values, in lifecycle order', () => {
    expect(PRODUCT_STATUSES).toEqual(['proposed', 'draft', 'active', 'deprecated', 'retired'])
  })
})

describe('slugify', () => {
  // The same table as the backend's slugify test: both must name things alike.
  it.each([
    ['Exposição de Crédito', 'exposicao-de-credito'],
    ['Meu coração', 'meu-coracao'],
    ['Gestão às avessas', 'gestao-as-avessas'],
    ['ÁÉÍÓÚ ÂÊÔ ÃÕ À Ü Ç', 'aeiou-aeo-ao-a-u-c'],
    ['coração', 'coracao'],
    ['Nº 1ª', 'no-1a'],
    ['Copo d’água', 'copo-d-agua'],
    ['Preço–Custo', 'preco-custo'],
    ['  Orders / EU  ', 'orders-eu'],
    ['???', ''],
  ])('turns %j into %j', (text, slug) => {
    expect(slugify(text)).toBe(slug)
  })
})

describe('toInput', () => {
  it('keeps what the API takes and drops what it computes', () => {
    const product = makeProduct({
      input_ports: [
        makeInput({
          id: 'i1',
          tags: ['raw'],
          contract: v11,
          produced_by: [{ id: 'p9', name: 'X', status: 'active' }],
          access: 'pending',
          access_target: { product_id: 'p9', port_name: 'orders' },
        }),
      ],
      output_ports: [makeOutput({ id: 'o1', contract: v11, consumed_by: [], sbom: [{ url: 'https://sbom' }], access: 'approved' })],
      management_ports: [{ id: 'm1', name: 'metrics', content: 'observability', type: 'rest', url: null, deprecated: false }],
    })
    const input = toInput(product)
    expect(input).toEqual({
      name: product.name,
      description: product.description,
      domain_id: product.domain_id,
      status: product.status,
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
      input_ports: [
        {
          name: 'orders',
          contract_id: 'c1',
          version: '1.0.0',
          deprecated: false,
          authoritative_definitions: [],
          tags: ['raw'],
          custom_properties: [],
        },
      ],
      output_ports: [
        {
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
          sbom: [{ url: 'https://sbom' }],
        },
      ],
      management_ports: [{ name: 'metrics', content: 'observability', type: 'rest', url: null, deprecated: false }],
    })
  })

  it('carries the ODPS sections it is given', () => {
    const team = { name: 'Risk', members: [{ username: 'ana', name: '', role: 'owner', date_in: '2026-01-01' }] }
    const input = toInput(makeProduct({ version: '${V}', tags: ['risk'], team }))
    expect(input.team).toEqual(team)
    expect([input.version, input.tags]).toEqual(['${V}', ['risk']])
  })
})

describe('ODPS suggestions', () => {
  it('lists the product types and management contents ODPS names', () => {
    expect(PRODUCT_TYPES).toEqual(['sourceAligned', 'aggregate', 'consumerAligned'])
    expect(MANAGEMENT_CONTENTS).toEqual(['discoverability', 'observability', 'control', 'dictionary'])
  })
})

describe('newerVersion', () => {
  it('is the contract version when the port is pinned to an older one', () => {
    expect(newerVersion(makeOutput({ contract: v11 }))).toBe('1.1.0')
  })

  it('is null when the port is current or has no contract', () => {
    expect(newerVersion(makeOutput({ version: '1.1.0', contract: v11 }))).toBeNull()
    expect(newerVersion(makeOutput({ contract_id: null, version: null, contract: null }))).toBeNull()
  })
})

describe('isMajorMove', () => {
  it('compares the major part of two semver versions', () => {
    expect(isMajorMove('1.2.0', '2.0.0')).toBe(true)
    expect(isMajorMove('1.2.0', '1.3.0')).toBe(false)
  })

  it('is false when either version is not semver', () => {
    expect(isMajorMove('1.0', '2.0.0')).toBe(false)
    expect(isMajorMove(null, '2.0.0')).toBe(false)
  })
})

describe('publishOutput', () => {
  const old = makeOutput({ id: 'o1', contract: v11, description: 'd', input_contracts: [{ contract_id: 'c9', version: '3.0.0' }] })

  it('adds the new version right after the old row, built from the same inputs', () => {
    const product = makeProduct({ output_ports: [old, makeOutput({ name: 'alert', contract_id: null, version: null })] })
    const { output_ports } = publishOutput(product, 0, { deprecateOld: false })
    expect(output_ports.map((p) => [p.name, p.version, p.deprecated])).toEqual([
      ['orders', '1.0.0', false],
      ['orders', '1.1.0', false],
      ['alert', null, false],
    ])
    expect(output_ports[1]).toMatchObject({ type: 'tables', description: 'd', input_contracts: old.input_contracts })
  })

  it('marks the old row deprecated when asked', () => {
    const { output_ports } = publishOutput(makeProduct({ output_ports: [old] }), 0, { deprecateOld: true })
    expect(output_ports.map((p) => p.deprecated)).toEqual([true, false])
  })
})

describe('switchInput', () => {
  it('adds the new version of the same contract after the old input', () => {
    const product = makeProduct({ input_ports: [makeInput({ contract: v20 })] })
    const { input_ports } = switchInput(product, 0)
    expect(input_ports.map((p) => [p.name, p.contract_id, p.version])).toEqual([
      ['orders', 'c1', '1.0.0'],
      ['orders', 'c1', '2.0.0'],
    ])
  })
})

describe('removablePort', () => {
  it('offers an old output once no product consumes it', () => {
    const product = makeProduct({
      output_ports: [makeOutput(), makeOutput({ version: '1.1.0' })],
    })
    expect(removablePort(product, 'output', 0)).toBe(true)
  })

  it('keeps an output that still has consumers', () => {
    const product = makeProduct({
      output_ports: [makeOutput({ consumed_by: [{ id: 'p2', name: 'B', status: 'active' }] }), makeOutput({ version: '1.1.0' })],
    })
    expect(removablePort(product, 'output', 0)).toBe(false)
  })

  it('never offers a port that is not in a version move', () => {
    expect(removablePort(makeProduct(), 'output', 0)).toBe(false)
    expect(removablePort(makeProduct({ input_ports: [makeInput()] }), 'input', 0)).toBe(false)
  })

  it('keeps an input that an output is built from', () => {
    const inputs = [makeInput(), makeInput({ version: '2.0.0' })]
    const cited = makeProduct({
      input_ports: inputs,
      output_ports: [makeOutput({ input_contracts: [{ contract_id: 'c1', version: '1.0.0' }] })],
    })
    expect(removablePort(cited, 'input', 0)).toBe(false)
    expect(removablePort(cited, 'input', 1)).toBe(true)
  })
})

describe('removePort', () => {
  it('drops one row of one role', () => {
    const product = makeProduct({ input_ports: [makeInput(), makeInput({ version: '2.0.0' })] })
    const input = removePort(product, 'input', 0)
    expect(input.input_ports.map((p) => p.version)).toEqual(['2.0.0'])
    expect(input.output_ports).toHaveLength(1)
  })
})

describe('producersByContract', () => {
  it('lists each producing product once per contract', () => {
    const a = makeProduct({ id: 'pa', name: 'A', output_ports: [makeOutput(), makeOutput({ version: '1.1.0' })] })
    const b = makeProduct({ id: 'pb', name: 'B', status: 'draft', output_ports: [makeOutput({ contract_id: null, version: null })] })
    const producers = producersByContract([a, b])
    expect(producers.get('c1')).toEqual([{ id: 'pa', name: 'A', status: 'active' }])
    expect([...producers.keys()]).toEqual(['c1'])
  })
})

const ADMIN = { id: 'u9', role: 'PLATFORM_ADMIN' } as const
const as = (id: string) => ({ id, role: 'USER' }) as const

describe('canManageRepository', () => {
  const domains = [
    makeDomain({ id: 'd1', members: [makeMember('owner', 'u1'), makeMember('steward', 'u2'), makeMember('member', 'u3')] }),
    makeDomain({ id: 'd2', members: [makeMember('owner', 'u3')] }),
  ]
  const product = makeProduct({ domain_id: 'd1' })

  it('lets admins and whoever edits the product manage the repository', () => {
    expect(canManageRepository(product, domains, ADMIN)).toBe(true)
    expect(canManageRepository(product, domains, as('u1'))).toBe(true)
    expect(canManageRepository(product, domains, as('u2'))).toBe(true)
  })

  it('refuses a Member, an Owner of another domain, outsiders and signed-out users', () => {
    expect(canManageRepository(product, domains, as('u3'))).toBe(false)
    expect(canManageRepository(product, domains, as('u8'))).toBe(false)
    expect(canManageRepository(product, domains, null)).toBe(false)
  })

  it('refuses deprecated and retired products, even to admins', () => {
    for (const status of ['deprecated', 'retired'] as const) {
      expect(canManageRepository(makeProduct({ domain_id: 'd1', status }), domains, ADMIN)).toBe(false)
    }
  })
})

describe('product rights', () => {
  const mine: UserDomain[] = [
    { id: 'd1', name: 'Sales', role: 'owner' },
    { id: 'd2', name: 'Risk', role: 'steward' },
    { id: 'd3', name: 'HR', role: 'member' },
  ]
  const user = as('u1')

  it('lets Owners and Stewards of some domain, and admins, create products', () => {
    expect(createsProducts(ADMIN, [])).toBe(true)
    expect(createsProducts(user, [mine[0]])).toBe(true)
    expect(createsProducts(user, [mine[1]])).toBe(true)
    expect(createsProducts(user, [mine[2]])).toBe(false)
    expect(createsProducts(user, [])).toBe(false)
    expect(createsProducts(null, mine)).toBe(false)
  })

  it('judges each product by the role in its own domain', () => {
    const rights = (domainId: string) => [editsProduct(user, mine, domainId), deletesProduct(user, mine, domainId)]
    expect(rights('d1')).toEqual([true, true])
    expect(rights('d2')).toEqual([true, false])
    expect(rights('d3')).toEqual([false, false])
    expect(rights('d4')).toEqual([false, false])
  })

  it('lets an admin change any product, and no one signed out', () => {
    expect(editsProduct(ADMIN, [], 'd1')).toBe(true)
    expect(deletesProduct(ADMIN, [], 'd1')).toBe(true)
    expect(editsProduct(null, mine, 'd1')).toBe(false)
    expect(deletesProduct(null, mine, 'd1')).toBe(false)
  })
})

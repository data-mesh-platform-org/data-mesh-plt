import { describe, it, expect } from 'vitest'
import { layerSchemas, schemaNameFor } from './layers'

describe('schemaNameFor', () => {
  it.each([
    ['Riscos', 'riscos'],
    ['Exposição de Crédito', 'exposicao_de_credito'],
    ['  Cartões & Débito! ', 'cartoes_debito'],
    ['???', ''],
  ])('names the schemas of %s', (name, expected) => {
    expect(schemaNameFor(name)).toBe(expected)
  })
})

describe('layerSchemas', () => {
  it('gives one schema per layer', () => {
    expect(layerSchemas('riscos')).toEqual([
      { layer: 'Bronze', schema: 'b_riscos' },
      { layer: 'Silver', schema: 's_riscos' },
      { layer: 'Gold', schema: 'g_riscos' },
    ])
  })
})

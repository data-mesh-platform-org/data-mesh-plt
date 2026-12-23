import { slugify } from './products'

// Each layer is a schema of its own; the letter in front groups them in Databricks.
const LAYERS = [
  { layer: 'Bronze', prefix: 'b' },
  { layer: 'Silver', prefix: 's' },
  { layer: 'Gold', prefix: 'g' },
]

/** What a domain created with this name calls its schemas, as the backend does. Empty
 * when the name has no letter or digit. */
export function schemaNameFor(domainName: string): string {
  return slugify(domainName).replace(/-/g, '_')
}

/** Where the tables of the domain's contracts are. */
export function goldSchema(schemaName: string): string {
  return `g_${schemaName}`
}

/** The domain's schemas, the same in every catalog. */
export function layerSchemas(schemaName: string): { layer: string; schema: string }[] {
  return LAYERS.map(({ layer, prefix }) => ({ layer, schema: `${prefix}_${schemaName}` }))
}

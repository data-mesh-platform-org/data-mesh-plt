import { layerSchemas } from '../lib/layers'

/** The schemas a domain has in Databricks, one per layer. */
export default function LayerSchemas({ schemaName }: { schemaName: string }) {
  return (
    <ul aria-label="Databricks schemas" className="flex flex-col gap-1">
      {layerSchemas(schemaName).map(({ layer, schema }) => (
        <li key={layer} className="flex items-baseline gap-2 text-xs">
          <span className="w-12 shrink-0 text-tx3">{layer}</span>
          <span className="min-w-0 break-all font-mono text-[11.5px] text-tx2">{schema}</span>
        </li>
      ))}
    </ul>
  )
}

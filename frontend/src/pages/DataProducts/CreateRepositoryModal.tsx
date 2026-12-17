import { useState } from 'react'
import Button from '../../components/ui/Button'
import Modal from '../../components/ui/Modal'
import { ROW_INPUT_CLASS } from '../../components/rows/EditableRows'
import { useCreateRepository, useRepositoryPreview } from '../../hooks/useDataProducts'
import type { DataProduct, Implementation } from '../../types'

type Language = Implementation['language']
type Engine = NonNullable<Implementation['engine']>
type Template = NonNullable<Implementation['template']>

const LANGUAGES: [Language, string][] = [
  ['python', 'Python'],
  ['scala', 'Scala'],
]
const ENGINES: [Engine, string][] = [
  ['pyspark', 'PySpark'],
  ['polars', 'Polars'],
]
const TEMPLATES: [Template, string][] = [
  ['pipeline', 'Pipeline'],
  ['ml-model', 'ML model'],
]

function count(n: number, noun: string) {
  return `${n} ${noun}${n === 1 ? '' : 's'}`
}

interface Props {
  product: DataProduct
  /** `apply`: the product already has a repository without code. */
  mode: 'create' | 'apply'
  open: boolean
  onClose: () => void
}

/**
 * Picks the scaffold of the product's repository. Everything else comes from the
 * product and its contracts; the preview shows it, so nothing is asked twice.
 */
export default function CreateRepositoryModal({ product, mode, open, onClose }: Props) {
  const preview = useRepositoryPreview(product.id, open)
  const create = useCreateRepository()
  const [language, setLanguage] = useState<Language>('python')
  const [engine, setEngine] = useState<Engine>('pyspark')
  const [template, setTemplate] = useState<Template>('pipeline')
  const [error, setError] = useState<string | null>(null)
  const python = language === 'python'
  const apply = mode === 'apply'

  async function submit() {
    setError(null)
    try {
      await create.mutateAsync({
        id: product.id,
        language,
        engine: python ? engine : null,
        template: python ? template : null,
      })
      onClose()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  const data = preview.data
  return (
    <Modal open={open} onClose={onClose} title={apply ? 'Apply scaffold' : 'Create repository'}>
      <div className="flex flex-col gap-4 text-[13px]">
        {data && <p className="font-mono text-[12px] text-tx">{data.repo_name}</p>}

        <fieldset className="flex flex-col gap-1.5">
          <legend className="mb-1 text-[12px] font-medium text-tx2">Language</legend>
          <div className="flex gap-4">
            {LANGUAGES.map(([value, label]) => (
              <label key={value} className="inline-flex items-center gap-1.5 text-tx">
                <input
                  type="radio"
                  name="repo-language"
                  value={value}
                  checked={language === value}
                  onChange={() => setLanguage(value)}
                />
                {label}
              </label>
            ))}
          </div>
        </fieldset>

        {python && (
          <div className="grid grid-cols-2 gap-3">
            <label className="flex flex-col gap-1 text-[12px] font-medium text-tx2">
              Engine
              <select className={ROW_INPUT_CLASS} value={engine} onChange={(e) => setEngine(e.target.value as Engine)}>
                {ENGINES.map(([value, label]) => (
                  <option key={value} value={value}>{label}</option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-[12px] font-medium text-tx2">
              Template
              <select className={ROW_INPUT_CLASS} value={template} onChange={(e) => setTemplate(e.target.value as Template)}>
                {TEMPLATES.map(([value, label]) => (
                  <option key={value} value={value}>{label}</option>
                ))}
              </select>
            </label>
          </div>
        )}

        {data && (
          <div className="flex flex-col gap-1.5 text-[12.5px]">
            <p className="text-tx2">
              {`From the product: ${count(data.outputs, 'output')}, ${count(data.inputs, 'input')}, tier ${data.tier}`}
            </p>
            {data.conventions.map(({ port, location }) => (
              <p key={port} className="rounded-md border border-warn/30 bg-warn/10 px-2.5 py-1.5 text-warn">
                {`${port}: the contract declares no Databricks server for dev; using ${location}`}
              </p>
            ))}
          </div>
        )}

        {data && !data.identity_ready && (
          <p className="rounded-md border border-warn/30 bg-warn/10 px-2.5 py-1.5 text-warn">
            Waiting for the domain's Databricks identity
          </p>
        )}

        {error && (
          <p role="alert" className="break-words rounded-md border border-bad/30 bg-bad/10 px-2.5 py-1.5 text-bad">
            {error}
          </p>
        )}

        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button onClick={submit} disabled={create.isPending || !data?.identity_ready}>
            {create.isPending ? (apply ? 'Applying…' : 'Creating…') : apply ? 'Apply' : 'Create'}
          </Button>
        </div>
      </div>
    </Modal>
  )
}

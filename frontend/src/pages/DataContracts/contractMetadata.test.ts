import { describe, it, expect } from 'vitest'
import { emptyServer, goldServers, metadataError, safeUrl, serverLocation, withServerType } from './contractMetadata'

describe('withServerType', () => {
  it('clears keys the new type does not take and keeps shared ones', () => {
    const server = { ...emptyServer(), server: 'prod', host: 'h', catalog: 'c', schema_name: 's' }
    expect(withServerType(server, 'azure')).toMatchObject({ type: 'azure', server: 'prod', host: '', catalog: '', schema_name: '' })
    expect(withServerType(server, 'postgres')).toMatchObject({ host: 'h', schema_name: 's', catalog: '' })
    expect(withServerType({ ...server, type: 'postgres', port: 5432 }, 'local').port).toBeNull()
  })
})

describe('goldServers', () => {
  it('puts each environment in its own catalog, in the gold schema of the domain', () => {
    const servers = goldServers('gestao_de_risco')
    expect(servers.map((s) => [s.server, s.environment, s.catalog, s.schema_name])).toEqual([
      ['dev', 'dev', 'dev', 'g_gestao_de_risco'],
      ['pre', 'pre', 'pre', 'g_gestao_de_risco'],
      ['pro', 'pro', 'pro', 'g_gestao_de_risco'],
    ])
    expect(servers.every((s) => s.type === 'databricks')).toBe(true)
    expect(metadataError([], [], servers)).toBeNull()
  })
})

describe('metadataError', () => {
  it('is null when every row is complete or absent, and names the first incomplete row', () => {
    expect(metadataError([], [], [])).toBeNull()
    expect(metadataError([{ username: '', name: 'x', role: '' }], [], [])).toBe('Team member 1 needs a username')
    expect(metadataError([], [{ channel: ' ', url: '', tool: '', scope: '' }], [])).toBe('Support channel 1 needs a channel')
    expect(metadataError([], [{ channel: 'c', url: 'javascript:alert(1)', tool: '', scope: '' }], []))
      .toBe('Support channel 1 needs an http, https or mailto URL')
    expect(metadataError([], [], [emptyServer()])).toBe('Server 1 needs a name')
    expect(metadataError([], [], [{ ...emptyServer(), server: 'a', type: 'postgres', host: 'h' }]))
      .toBe('Server 1 (postgres) needs Port, Database, Schema')
  })
})

describe('safeUrl', () => {
  it.each(['https://example.com', 'http://example.com', 'mailto:a@example.com', 'HTTPS://example.com'])(
    'keeps %s', (url) => expect(safeUrl(url)).toBe(url),
  )
  it.each(['javascript:alert(1)', ' javascript:alert(1)', 'data:text/html,x', ''])(
    'refuses %j', (url) => expect(safeUrl(url)).toBeNull(),
  )
})

describe('serverLocation', () => {
  it('formats each type', () => {
    const base = emptyServer()
    expect(serverLocation({ ...base, host: 'h', catalog: 'c', schema_name: 's' })).toBe('h / c.s')
    expect(serverLocation({ ...base, catalog: 'c', schema_name: 's' })).toBe('c.s')
    expect(serverLocation({ ...base, type: 'postgres', host: 'h', port: 5432, database: 'd', schema_name: 's' })).toBe('h:5432/d.s')
    expect(serverLocation({ ...base, type: 'azure', location: 'az://a/b', format: 'csv' })).toBe('az://a/b (csv)')
    expect(serverLocation({ ...base, type: 'local', path: './a.csv', format: 'csv' })).toBe('./a.csv (csv)')
  })
})

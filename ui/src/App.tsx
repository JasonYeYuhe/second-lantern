import { useAppApi, useAppInfo } from '@kirocrew/app-sdk'
import { Btn, Card, PageHeader, StatCard } from '@kirocrew/app-sdk/ui'
import { useCallback, useEffect, useMemo, useState } from 'react'

type Status = 'true' | 'false' | 'stale' | 'unchecked'

interface Result {
  ok: boolean
  checkedAt: number
  summary: string
  durationMs: number
  facts: Record<string, string | number | boolean | null>
  snippet: string
}

interface ClaimRow {
  id: string
  project: string
  text: string
  type: 'url' | 'git_sync' | 'gh_checks' | 'file'
  spec: Record<string, unknown>
  interval: number
  status: Status
  last: Result | null
  lastOk: Result | null
  lastFail: Result | null
  ageSeconds: number | null
}

interface State {
  now: number
  counts: Record<Status, number>
  claims: ClaimRow[]
}

const BASE = '/api/apps/second-lantern'

const LABEL: Record<Status, string> = {
  true: 'True',
  false: 'False',
  stale: 'Stale',
  unchecked: 'Not checked yet',
}

const TINT: Record<Status, string> = {
  true: 'rgba(34,197,94,0.20)',
  false: 'rgba(239,68,68,0.22)',
  stale: 'rgba(234,179,8,0.22)',
  unchecked: 'rgba(148,163,184,0.22)',
}

const TYPE_LABEL: Record<ClaimRow['type'], string> = {
  url: 'URL answers',
  git_sync: 'local main = remote main, tree clean',
  gh_checks: 'GitHub checks passed',
  file: 'file contains text',
}

function ago(seconds: number | null): string {
  if (seconds === null) return 'never'
  if (seconds < 60) return `${seconds}s ago`
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`
  return `${Math.floor(seconds / 86400)} d ago`
}

function target(c: ClaimRow): string {
  const s = c.spec
  if (c.type === 'url') return `${s.method ?? 'GET'} ${String(s.url)}`
  if (c.type === 'git_sync') return `${String(s.path)} (${String(s.remote)}/${String(s.branch)})`
  if (c.type === 'gh_checks') return `${String(s.repo)} @ ${String(s.branch)}`
  return String(s.path)
}

function factsLine(r: Result): string {
  return Object.entries(r.facts)
    .map(([k, v]) => `${k}: ${String(v)}`)
    .join('  ·  ')
}

const fieldStyle: React.CSSProperties = {
  background: 'transparent',
  color: 'inherit',
  border: '1px solid rgba(148,163,184,0.45)',
  borderRadius: 6,
  padding: '6px 8px',
  fontSize: 13,
  width: '100%',
}

function Badge({ status }: { status: Status }) {
  return (
    <span
      style={{
        background: TINT[status],
        borderRadius: 999,
        padding: '2px 10px',
        fontSize: 12,
        fontWeight: 600,
        whiteSpace: 'nowrap',
      }}
    >
      {LABEL[status]}
    </span>
  )
}

function Evidence({ r, title }: { r: Result; title: string }) {
  return (
    <div style={{ marginTop: 8 }}>
      <div className="text-xs text-muted">
        {title} · {new Date(r.checkedAt * 1000).toLocaleString()} · {r.durationMs} ms
      </div>
      <div style={{ fontSize: 13 }}>{r.summary}</div>
      {Object.keys(r.facts).length > 0 && (
        <div className="text-xs text-muted" style={{ fontFamily: 'monospace' }}>
          {factsLine(r)}
        </div>
      )}
      {r.snippet && (
        <pre
          style={{
            margin: '6px 0 0',
            padding: 8,
            background: 'rgba(148,163,184,0.12)',
            borderRadius: 6,
            fontSize: 12,
            whiteSpace: 'pre-wrap',
            wordBreak: 'break-all',
            maxHeight: 96,
            overflow: 'hidden',
          }}
        >
          {r.snippet}
        </pre>
      )}
    </div>
  )
}

function ClaimCard({ c, onCheck, onRemove, busy }: {
  c: ClaimRow
  onCheck: (id: string) => void
  onRemove: (id: string) => void
  busy: boolean
}) {
  const [open, setOpen] = useState(c.status === 'false')
  return (
    <Card>
      <div style={{ display: 'flex', gap: 12, alignItems: 'flex-start', justifyContent: 'space-between' }}>
        <div style={{ minWidth: 0 }}>
          <div style={{ fontWeight: 600 }}>{c.text}</div>
          <div className="text-xs text-muted" style={{ wordBreak: 'break-all' }}>
            {TYPE_LABEL[c.type]} · {target(c)}
          </div>
        </div>
        <Badge status={c.status} />
      </div>
      <div className="text-xs text-muted" style={{ marginTop: 6 }}>
        Last checked {ago(c.ageSeconds)} · every {Math.round(c.interval / 60)} min
        {c.status === 'stale' && ' · this result is too old to count'}
      </div>
      {c.last && <div style={{ fontSize: 13, marginTop: 4 }}>{c.last.summary}</div>}
      {open && c.last && <Evidence r={c.last} title="Latest evidence" />}
      {open && c.lastOk && c.last && c.lastOk.checkedAt !== c.last.checkedAt && (
        <Evidence r={c.lastOk} title="Last time it was true" />
      )}
      {open && c.lastFail && c.last && c.lastFail.checkedAt !== c.last.checkedAt && (
        <Evidence r={c.lastFail} title="Last time it was false" />
      )}
      <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
        <Btn onClick={() => onCheck(c.id)} disabled={busy}>Check now</Btn>
        {c.last && <Btn onClick={() => setOpen(!open)}>{open ? 'Hide evidence' : 'Show evidence'}</Btn>}
        <Btn onClick={() => onRemove(c.id)} disabled={busy}>Remove</Btn>
      </div>
    </Card>
  )
}

const EMPTY = {
  project: '',
  text: '',
  type: 'url',
  interval: 300,
  url: '',
  expectStatus: 200,
  expectContentType: '',
  jsonField: '',
  bodyContains: '',
  path: '',
  branch: 'main',
  repo: '',
  contains: '',
  notContains: '',
}

function buildClaim(f: typeof EMPTY) {
  let spec: Record<string, unknown> = {}
  if (f.type === 'url') {
    spec = { url: f.url, expectStatus: Number(f.expectStatus) }
    if (f.expectContentType) spec.expectContentType = f.expectContentType
    if (f.jsonField) { spec.jsonField = f.jsonField; spec.expectJson = true }
    if (f.bodyContains) spec.bodyContains = f.bodyContains
  } else if (f.type === 'git_sync') {
    spec = { path: f.path, branch: f.branch || 'main' }
  } else if (f.type === 'gh_checks') {
    spec = { repo: f.repo, branch: f.branch || 'main' }
  } else {
    spec = { path: f.path }
    if (f.contains) spec.contains = f.contains
    if (f.notContains) spec.notContains = f.notContains
  }
  return { project: f.project, text: f.text, type: f.type, interval: Number(f.interval), spec }
}

function AddForm({ projects, onAdd, busy }: {
  projects: string[]
  onAdd: (claim: unknown) => Promise<string | null>
  busy: boolean
}) {
  const [f, setF] = useState(EMPTY)
  const [error, setError] = useState<string | null>(null)
  const set = (k: keyof typeof EMPTY) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value })
  const submit = async () => {
    const err = await onAdd(buildClaim(f))
    setError(err)
    if (!err) setF({ ...EMPTY, project: f.project, type: f.type })
  }
  const field = (label: string, key: keyof typeof EMPTY, placeholder = '') => (
    <label style={{ display: 'block', fontSize: 12 }}>
      {label}
      <input style={fieldStyle} value={String(f[key])} placeholder={placeholder} onChange={set(key)} />
    </label>
  )
  return (
    <Card>
      <div style={{ fontWeight: 600, marginBottom: 8 }}>Add a claim</div>
      <div style={{ display: 'grid', gap: 8, gridTemplateColumns: 'repeat(auto-fit,minmax(220px,1fr))' }}>
        <label style={{ display: 'block', fontSize: 12 }}>
          Project
          <input style={fieldStyle} list="sl-projects" value={f.project} onChange={set('project')} placeholder="onibi" />
          <datalist id="sl-projects">{projects.map((p) => <option key={p} value={p} />)}</datalist>
        </label>
        {field('Claim (a sentence)', 'text', 'The board API is live')}
        <label style={{ display: 'block', fontSize: 12 }}>
          Check
          <select style={fieldStyle} value={f.type} onChange={set('type')}>
            <option value="url">URL answers</option>
            <option value="git_sync">local main equals remote main</option>
            <option value="gh_checks">GitHub checks passed</option>
            <option value="file">file contains text</option>
          </select>
        </label>
        {field('Every (seconds, 60 or more)', 'interval')}
        {f.type === 'url' && <>
          {field('URL', 'url', 'https://example.com/api/board')}
          {field('Expected status', 'expectStatus')}
          {field('Content type contains (optional)', 'expectContentType', 'json')}
          {field('JSON field must exist (optional)', 'jsonField', 'items.0.id')}
          {field('Body contains (optional)', 'bodyContains')}
        </>}
        {f.type === 'git_sync' && <>
          {field('Folder (absolute path)', 'path', '/Users/me/project')}
          {field('Branch', 'branch')}
        </>}
        {f.type === 'gh_checks' && <>
          {field('Repository', 'repo', 'owner/name')}
          {field('Branch', 'branch')}
        </>}
        {f.type === 'file' && <>
          {field('File (absolute path)', 'path', '/Users/me/project/README.md')}
          {field('Must contain (optional)', 'contains')}
          {field('Must not contain (optional)', 'notContains')}
        </>}
      </div>
      {error && <div style={{ marginTop: 8, fontSize: 13, color: 'rgb(239,68,68)' }}>{error}</div>}
      <div style={{ marginTop: 10 }}>
        <Btn onClick={submit} disabled={busy}>Add claim</Btn>
      </div>
    </Card>
  )
}

export default function SecondLantern() {
  const api = useAppApi()
  const info = useAppInfo() as { active?: boolean }
  const [state, setState] = useState<State | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      setState(await api.get<State>(`${BASE}/state`))
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [api])

  useEffect(() => {
    if (info.active === false) return
    void load()
    const id = setInterval(() => void load(), 10000)
    return () => clearInterval(id)
  }, [load, info.active])

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true)
    try {
      await fn()
      await load()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const checkAll = () => run(() => api.post(`${BASE}/check`, {}))
  const checkOne = (id: string) => run(() => api.post(`${BASE}/check`, { id }))
  const remove = (id: string) => run(() => api.del(`${BASE}/claims/${id}`))
  const add = async (claim: unknown): Promise<string | null> => {
    setBusy(true)
    try {
      await api.post(`${BASE}/claims`, claim)
      await load()
      return null
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e)
      const m = msg.match(/"error"\s*:\s*"([^"]*)"/)
      return m ? m[1] : msg
    } finally {
      setBusy(false)
    }
  }

  const groups = useMemo(() => {
    const by = new Map<string, ClaimRow[]>()
    for (const c of state?.claims ?? []) by.set(c.project, [...(by.get(c.project) ?? []), c])
    return [...by.entries()].sort(([a], [b]) => a.localeCompare(b))
  }, [state])

  return (
    <>
      <PageHeader
        title="Second Lantern"
        subtitle="When an agent says it's live, a second lantern goes and looks."
      />
      <div className="px-6 pb-8 overflow-y-auto flex-1 min-h-0">
        <div className="grid gap-3.5 grid-cols-[repeat(auto-fit,minmax(150px,1fr))] mb-4">
          <StatCard label="True" value={String(state?.counts.true ?? 0)} />
          <StatCard label="False" value={String(state?.counts.false ?? 0)} accent={(state?.counts.false ?? 0) > 0} />
          <StatCard label="Stale" value={String(state?.counts.stale ?? 0)} />
          <StatCard label="Not checked yet" value={String(state?.counts.unchecked ?? 0)} />
        </div>
        <div style={{ display: 'flex', gap: 8, marginBottom: 12 }}>
          <Btn onClick={checkAll} disabled={busy || !state?.claims.length}>Check all now</Btn>
        </div>
        {error && <div style={{ marginBottom: 12, fontSize: 13, color: 'rgb(239,68,68)' }}>{error}</div>}
        {state && state.claims.length === 0 && (
          <Card>
            <div style={{ fontWeight: 600 }}>No claims yet</div>
            <p className="text-sm text-muted">
              Add a claim below: a sentence such as "The API is live" and a check that can prove it.
            </p>
          </Card>
        )}
        {groups.map(([project, rows]) => (
          <div key={project} style={{ marginBottom: 16 }}>
            <div style={{ fontWeight: 700, margin: '8px 0' }}>{project}</div>
            <div style={{ display: 'grid', gap: 10 }}>
              {rows.map((c) => (
                <ClaimCard key={c.id} c={c} onCheck={checkOne} onRemove={remove} busy={busy} />
              ))}
            </div>
          </div>
        ))}
        <AddForm projects={groups.map(([p]) => p)} onAdd={add} busy={busy} />
      </div>
    </>
  )
}

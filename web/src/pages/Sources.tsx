import { useRef, useState } from 'react'
import { api, Job } from '../api'
import { Card, ErrorBox, Loading, PlatformBadge, PlatformDot, useApp, useData } from '../components'
import { PLATFORM_NAME, fmt, fmtDate } from '../theme'

export default function Sources() {
  const { version, bump, toast } = useApp()
  const sources = useData(() => api.sources(), [version])
  const platforms = useData(() => api.platforms(), [])
  const [path, setPath] = useState('')
  const [hint, setHint] = useState('')
  const [job, setJob] = useState<Job | null>(null)
  const [drag, setDrag] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)
  const dirRef = useRef<HTMLInputElement>(null)

  const watch = async (id: string) => {
    for (;;) {
      const j = await api.job(id)
      setJob(j)
      if (j.status !== 'running') {
        if (j.status === 'done') {
          const n = j.results.reduce((a, r) => a + r.messages, 0)
          toast(`Imported ${fmt(n)} new messages`)
        } else toast('Import failed', 'err')
        bump()
        return
      }
      await new Promise(r => setTimeout(r, 600))
    }
  }

  const start = async (p: Promise<{ job: string }>) => {
    try {
      setJob({ id: '', label: '', status: 'running', error: null, detected: {}, results: [] })
      const { job: id } = await p
      watch(id)
    } catch (e) { setJob(null); toast(String((e as Error).message), 'err') }
  }

  const onFiles = (files: FileList | null) => {
    if (!files || !files.length) return
    start(api.upload(Array.from(files), hint || undefined))
  }

  const del = async (id: number, label: string) => {
    if (!confirm(`Remove "${label}" and all of its messages from textplot? (Your original export files are not touched.)`)) return
    await api.deleteSource(id); toast('Source removed'); bump()
  }

  return (
    <div className="page">
      <div className="page-head"><div><h1>Sources</h1><p className="muted">Import chat exports. Re-importing a newer export only adds what's new.</p></div></div>
      <div className="grid2 wide-left">
        <Card title="Add data">
          <div className={'dropzone' + (drag ? ' drag' : '')}
            onDragOver={e => { e.preventDefault(); setDrag(true) }} onDragLeave={() => setDrag(false)}
            onDrop={e => { e.preventDefault(); setDrag(false); onFiles(e.dataTransfer.files) }}>
            <svg viewBox="0 0 24 24" width="34" height="34" aria-hidden><path d="M12 15V3M7 8l5-5 5 5M4 15v4a2 2 0 002 2h12a2 2 0 002-2v-4" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" /></svg>
            <div><b>Drop export files here</b> — .zip, .json, .txt, .csv, .db</div>
            <div className="row">
              <button className="btn" onClick={() => fileRef.current?.click()}>Choose files</button>
              <button className="btn" onClick={() => dirRef.current?.click()}>Choose folder</button>
            </div>
            <input ref={fileRef} type="file" multiple hidden onChange={e => { onFiles(e.target.files); e.target.value = '' }} />
            <input ref={dirRef} type="file" hidden {...{ webkitdirectory: '', directory: '' }} onChange={e => { onFiles(e.target.files); e.target.value = '' }} />
          </div>
          <div className="or"><span>or import from a path on this computer</span></div>
          <form className="row" onSubmit={e => { e.preventDefault(); if (path.trim()) start(api.importPath(path, hint || undefined)) }}>
            <input className="grow" value={path} onChange={e => setPath(e.target.value)} placeholder="C:\Users\me\Downloads\facebook-export.zip" />
            <button className="btn primary" disabled={!path.trim() || job?.status === 'running'}>Import</button>
          </form>
          <label className="small muted hint">Meta thread folders are
            <select value={hint} onChange={e => setHint(e.target.value)}>
              <option value="">auto-detected</option><option value="messenger">Messenger</option><option value="instagram">Instagram</option>
            </select>
            (only matters if the path doesn't say "instagram")</label>
          {job && <JobView job={job} />}
        </Card>
        <Card title="Supported exports">
          {!platforms.data ? <Loading /> : (
            <div className="howto">
              {platforms.data.map(p => (
                <details key={p.id}>
                  <summary><PlatformDot p={p.id} /> {p.name}</summary>
                  <p className="small muted">{p.help}</p>
                </details>
              ))}
            </div>
          )}
        </Card>
      </div>
      <Card title="Imported" pad={false}>
        {sources.error && <ErrorBox msg={sources.error} />}
        {!sources.data ? <Loading /> : sources.data.length === 0 ? <div className="empty">Nothing imported yet.</div> : (
          <table className="table">
            <thead><tr><th>Platform</th><th>Source</th><th>Owner</th><th className="num">Messages</th><th className="num">Dupes skipped</th><th className="num">Chats</th><th>Covers</th><th>Imported</th><th></th></tr></thead>
            <tbody>{sources.data.map(s => (
              <tr key={s.id}>
                <td><PlatformBadge p={s.platform} /></td>
                <td><div>{s.label}</div><div className="muted small ellipsis" title={s.origin}>{s.origin}</div></td>
                <td className="small">{s.owner_handle ?? <span className="warn-text">unknown</span>}</td>
                <td className="num">{fmt(s.message_count)}</td>
                <td className="num muted">{fmt(s.duplicate_count)}</td>
                <td className="num">{fmt(s.conversation_count)}</td>
                <td className="small">{fmtDate(s.first_day, { year: 'numeric', month: 'short' })} – {fmtDate(s.last_day, { year: 'numeric', month: 'short' })}</td>
                <td className="small muted">{fmtDate(s.imported_at)}</td>
                <td className="nowrap"><a className="btn ghost small" href={`#/messages/${s.id}`}>Browse</a><button className="btn ghost small danger" onClick={() => del(s.id, s.label)}>Remove</button></td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Card>
    </div>
  )
}

function JobView({ job }: { job: Job }) {
  return (
    <div className={'job ' + job.status}>
      {job.status === 'running' && <div className="row"><span className="spinner" /> Importing {job.label}…</div>}
      {job.status === 'error' && <ErrorBox msg={job.error ?? 'failed'} />}
      {job.status === 'done' && (
        <div>
          <div className="small muted">Found: {Object.entries(job.detected).map(([k, v]) => `${v} × ${k}`).join(', ')}</div>
          {job.results.map((r, i) => (
            <div key={i} className="job-result">
              <PlatformDot p={r.platform} /> <b>{PLATFORM_NAME[r.platform] ?? r.label}</b>: +{fmt(r.messages)} messages
              {r.duplicates > 0 && <span className="muted"> ({fmt(r.duplicates)} already imported)</span>}{(r.replaced ?? 0) > 0 && <span className="muted"> (replaced {fmt(r.replaced!)} from an earlier export)</span>}{(r.linked ?? 0) > 0 && <span className="muted"> · linked {fmt(r.linked!)} {r.linked === 1 ? "person" : "people"} across ids</span>}, {fmt(r.conversations)} {r.conversations === 1 ? "chat" : "chats"}
              {!r.owner && <div className="warn-text small">Couldn't tell which participant is you — set it in <a href="#/identities">Identities</a>.</div>}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

import { createContext, ReactNode, useContext, useEffect, useMemo, useState } from 'react'
import { api, Dump, DumpNode, DumpRec, DumpTree } from '../api'
import { Card, Empty, ErrorBox, Loading, useApp, useData } from '../components'
import { fmt, fmtDate } from '../theme'

/* Personal data dumps ("Download your information"), browsed in place. Kept apart from the
   message statistics: nothing here touches the chat database. Routes:
     #/data                          both platforms
     #/data/<platform>               a dump's overview
     #/data/<platform>/<page>        a file ("f:" + path) or a media folder ("g:" + path)  */

export const DUMP_PLATFORMS: Record<string, { name: string; help: ReactNode }> = {
  facebook: {
    name: 'Facebook',
    help: <>Facebook → Settings → Accounts Center → <i>Your information and permissions</i> → <i>Download your information</i>.
      Pick the Facebook profile, <b>All available information</b>, format <b>JSON</b>. Extract every part of the .zip into one folder.</>,
  },
  instagram: {
    name: 'Instagram',
    help: <>Instagram → Settings → Accounts Center → <i>Your information and permissions</i> → <i>Download your information</i>.
      Pick the <b>Instagram account</b> (it is a separate export from Facebook's), <b>All available information</b>, format <b>JSON</b>.
      Extract the .zip into one folder. Its messages can be imported on the Sources page as well.</>,
  },
  snapchat: {
    name: 'Snapchat',
    help: <>accounts.snapchat.com → <i>My Data</i> → select everything, format <b>JSON</b>, then download every part of the export.
      Extract all the parts into one folder (memories are spread across them). Chats can be imported on the Sources page by pointing it at the <code>json</code> folder.</>,
  },
}

const enc = (p: string) => encodeURIComponent(p)

export default function DataDumps({ arg }: { arg: string }) {
  const [platform, ...rest] = arg.split('/')
  const page = rest.length ? decodeURIComponent(rest.join('/')) : ''
  const { version } = useApp()
  const dumps = useData(() => api.dumps(), [version])
  if (dumps.error) return <div className="page"><ErrorBox msg={dumps.error} /></div>
  if (!dumps.data) return <Loading h={400} />
  if (!platform || !DUMP_PLATFORMS[platform]) return <DataHome dumps={dumps.data} />
  const mine = dumps.data.filter(d => d.platform === platform).sort((a, b) => (b.exported ?? b.added) - (a.exported ?? a.added))
  if (!mine.length) return <NoDump platform={platform} />
  return <Browser dumps={mine} platform={platform} page={page} />
}

// ------------------------------------------------------------------ landing + add
function DataHome({ dumps }: { dumps: Dump[] }) {
  return (
    <div className="page">
      <div className="page-head"><div><h1>Personal data</h1>
        <p className="muted">Everything Meta keeps about you, from the "Download your information" exports. Browsed straight from the folders on disk.</p></div></div>
      <div className="grid2">
        {Object.entries(DUMP_PLATFORMS).map(([p, info]) => {
          const d = dumps.filter(x => x.platform === p)[0]
          return (
            <a key={p} className="card dump-tile" href={'#/data/' + p}>
              <div className={'dump-logo ' + p}>{info.name[0]}</div>
              <div>
                <h3>{info.name}</h3>
                <p className="muted small">{d ? <>{d.profile?.name ?? d.label} · exported {fmtDate(d.exported ?? d.added)}</> : 'No export added yet'}</p>
              </div>
            </a>
          )
        })}
      </div>
      <AddDump />
    </div>
  )
}

function AddDump({ platform }: { platform?: string }) {
  const { bump, toast } = useApp()
  const [path, setPath] = useState('')
  const [busy, setBusy] = useState(false)
  const add = async () => {
    setBusy(true)
    try {
      const d = await api.addDump(path, platform)
      toast(`Added ${DUMP_PLATFORMS[d.platform]?.name ?? d.platform} data`)
      setPath(''); bump()
      window.location.hash = '#/data/' + d.platform
    } catch (e) { toast((e as Error).message, 'err') }
    setBusy(false)
  }
  return (
    <Card title="Add an export" subtitle="Paste the path of the extracted folder. Files stay where they are.">
      <div className="row">
        <input className="grow" value={path} onChange={e => setPath(e.target.value)} placeholder="C:\Users\…\Downloads\instagram-yourname-2026-12-12"
          onKeyDown={e => { if (e.key === 'Enter' && path.trim()) add() }} />
        <button className="btn primary" disabled={!path.trim() || busy} onClick={add}>{busy ? 'Adding…' : 'Add folder'}</button>
      </div>
    </Card>
  )
}

function NoDump({ platform }: { platform: string }) {
  const info = DUMP_PLATFORMS[platform]
  return (
    <div className="page">
      <div className="page-head"><div><h1>{info.name} data</h1></div></div>
      <Card><div className="dump-empty">
        <div className={'dump-logo big ' + platform}>{info.name[0]}</div>
        <h3>No {info.name} export yet</h3>
        <p className="muted">{info.help}</p>
      </div></Card>
      <AddDump platform={platform} />
    </div>
  )
}

// ------------------------------------------------------------------ browser
function Browser({ dumps, platform, page }: { dumps: Dump[]; platform: string; page: string }) {
  const [sel, setSel] = useState(dumps[0].id)
  const dump = dumps.find(d => d.id === sel) ?? dumps[0]
  const tree = useData(() => api.dumpTree(dump.id), [dump.id])
  const [q, setQ] = useState('')
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const base = '#/data/' + platform
  const current = page.slice(2)

  // open the category of the page being shown
  useEffect(() => {
    const cat = tree.data?.categories.find(c => c.sections.some(s => s.pages.some(p => p.path === current)))
    if (cat) setOpen(o => ({ ...o, [cat.id]: true }))
  }, [current, tree.data])

  const filtered = useMemo(() => {
    if (!tree.data) return []
    const needle = q.trim().toLowerCase()
    return tree.data.categories.map(c => ({
      ...c, sections: c.sections.map(s => ({ ...s, pages: s.pages.filter(p => !needle || p.title.toLowerCase().includes(needle) || s.title.toLowerCase().includes(needle) || c.title.toLowerCase().includes(needle)) })).filter(s => s.pages.length),
    })).filter(c => c.sections.length)
  }, [tree.data, q])

  return (
    <div className="split">
      <div className="listpane dump-nav">
        <a className="dump-head" href={base}>
          {dump.profile?.picture ? <img src={api.dumpMediaUrl(dump.id, dump.profile.picture)} alt="" /> : <div className={'dump-logo ' + platform}>{DUMP_PLATFORMS[platform].name[0]}</div>}
          <div><b>{dump.profile?.name ?? DUMP_PLATFORMS[platform].name}</b><div className="muted small">{DUMP_PLATFORMS[platform].name} · {fmtDate(dump.exported ?? dump.added)}</div></div>
        </a>
        {dumps.length > 1 && (
          <select value={dump.id} onChange={e => { setSel(e.target.value); window.location.hash = base }}>
            {dumps.map(d => <option key={d.id} value={d.id}>{d.label} ({fmtDate(d.exported ?? d.added)})</option>)}
          </select>
        )}
        <input className="search" placeholder="Find a page…" value={q} onChange={e => setQ(e.target.value)} />
        <div className="list">
          {tree.error && <ErrorBox msg={tree.error} />}
          {!tree.data && !tree.error && <Loading h={120} />}
          {filtered.map(c => {
            const isOpen = open[c.id] || !!q.trim()
            return (
              <div key={c.id} className="dump-cat">
                <button className={'dump-cat-head' + (isOpen ? ' open' : '')} onClick={() => setOpen(o => ({ ...o, [c.id]: !isOpen }))}>
                  <span className="caret">▸</span><span className="grow-text">{c.title}</span><span className="muted small">{c.pages}</span>
                </button>
                {isOpen && c.sections.map(s => (
                  <div key={s.id}>
                    {s.title && c.sections.length > 1 && <div className="dump-sec">{s.title}</div>}
                    {s.pages.map(p => (
                      <a key={p.path} href={base + '/' + enc((p.kind === 'gallery' ? 'g:' : 'f:') + p.path)}
                        className={'list-item dump-page' + (p.path === current ? ' active' : '')}>
                        <span className="li-name">{p.kind === 'gallery' ? '▦ ' : ''}{p.title}</span>
                        {p.count != null && <span className="muted small num">{fmt(p.count)}</span>}
                      </a>
                    ))}
                  </div>
                ))}
              </div>
            )
          })}
        </div>
      </div>
      <div className="detailpane">
        {!page && <Overview dump={dump} tree={tree.data} base={base} />}
        {page.startsWith('f:') && <FileView dump={dump} path={current} tree={tree.data} />}
        {page.startsWith('g:') && <GalleryView dump={dump} path={current} />}
      </div>
    </div>
  )
}

function Overview({ dump, tree, base }: { dump: Dump; tree: DumpTree | null; base: string }) {
  const p = dump.profile ?? {}
  const pages = tree?.categories.reduce((a, c) => a + c.pages, 0) ?? 0
  return (
    <div className="page">
      <div className="dump-hero card">
        {p.picture && <img src={api.dumpMediaUrl(dump.id, p.picture)} alt="" />}
        <div>
          <h1>{p.name ?? DUMP_PLATFORMS[dump.platform].name}</h1>
          <p className="muted">
            {[p.username && '@' + p.username, p.city, p.birthday && 'born ' + fmtDate(p.birthday), p.joined && 'joined ' + fmtDate(p.joined)].filter(Boolean).join(' · ')}
          </p>
          <p className="muted small">{DUMP_PLATFORMS[dump.platform].name} export from {fmtDate(dump.exported ?? dump.added)} · {fmt(pages)} pages · <code>{dump.path}</code></p>
        </div>
      </div>
      {!tree && <Loading />}
      <div className="dump-grid">
        {tree?.categories.map(c => (
          <Card key={c.id} title={c.title} subtitle={`${c.pages} page${c.pages === 1 ? '' : 's'}`}>
            <div className="dump-links">
              {c.sections.flatMap(s => s.pages).sort((a, b) => (b.count ?? 0) - (a.count ?? 0)).map(pg => (
                <a key={pg.path} href={base + '/' + enc((pg.kind === 'gallery' ? 'g:' : 'f:') + pg.path)}>
                  <span>{pg.title}</span>{pg.count != null && <span className="muted small num">{fmt(pg.count)}</span>}
                </a>
              ))}
            </div>
          </Card>
        ))}
      </div>
      <p className="muted small">Chats are not shown here: import them on the Sources page to see them in the message charts.</p>
    </div>
  )
}

function crumbs(tree: DumpTree | null, path: string): string[] {
  for (const c of tree?.categories ?? [])
    for (const s of c.sections)
      if (s.pages.some(p => p.path === path)) return [c.title, s.title].filter(Boolean)
  return []
}

// ------------------------------------------------------------------ a file
function FileView({ dump, path, tree }: { dump: Dump; path: string; tree: DumpTree | null }) {
  const file = useData(() => api.dumpFile(dump.id, path), [dump.id, path])
  if (file.error) return <div className="page"><ErrorBox msg={file.error} /></div>
  if (!file.data) return <Loading h={400} />
  const f = file.data
  const root = f.root
  const label = root.t === 'list' ? root.label : undefined
  return (
    <div className="page">
      <div className="page-head"><div>
        <div className="muted small">{crumbs(tree, path).join(' › ')}</div>
        <h1>{f.title}</h1>
        {(label || (f.subtitle && f.subtitle !== f.title)) && <p className="muted">{label ?? f.subtitle}</p>}
      </div></div>
      <Ctx2.Provider value={dump.id}>
        {root.t === 'list' ? <ListView items={root.items} top />
          : root.t === 'rec' ? <Card pad><RecView rec={root} top /></Card>
            : <Card><Value n={root} /></Card>}
      </Ctx2.Provider>
      <p className="muted small"><code>{path}</code></p>
    </div>
  )
}

// dump id, for media links deep in the tree
const Ctx2 = createContext('')

const isScalar = (n: DumpNode) => n.t !== 'rec' && n.t !== 'list'
const isFlat = (n: DumpNode) => isScalar(n) || (n.t === 'list' && n.items.every(isScalar) && n.items.length <= 12)

function text(n: DumpNode): string {
  switch (n.t) {
    case 'text': case 'link': return n.v
    case 'num': return String(n.v)
    case 'bool': return n.v ? 'yes' : 'no'
    case 'time': return fmtTime(n.v)
    case 'media': return n.v || n.uri
    case 'list': return n.items.map(text).join(' ')
    case 'rec': return [n.title ?? '', ...n.fields.map(([l, v]) => l + ' ' + text(v))].join(' ')
  }
}

const fmtTime = (t: number) => new Date(t * 1000).toLocaleString(undefined, { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })

function Value({ n }: { n: DumpNode }): JSX.Element {
  const did = useContext(Ctx2)
  switch (n.t) {
    case 'text': return <span className="dv-text">{n.v}</span>
    case 'num': return <span className="num-inline">{n.v.toLocaleString()}</span>
    case 'bool': return <span className={'dv-bool ' + (n.v ? 'yes' : 'no')}>{n.v ? 'Yes' : 'No'}</span>
    case 'time': return <time className="dv-time" dateTime={new Date(n.v * 1000).toISOString()}>{fmtTime(n.v)}</time>
    case 'link': return <a href={n.href} target="_blank" rel="noreferrer noopener" className="dv-link">{n.v}</a>
    case 'media': return <Media did={did} uri={n.uri} caption={n.v} />
    case 'list':
      if (n.items.every(isScalar)) return <Chips items={n.items} />
      return <ListView items={n.items} />
    case 'rec': return <RecView rec={n} />
  }
}

function Media({ did, uri, caption }: { did: string; uri: string; caption?: string }) {
  const url = api.dumpMediaUrl(did, uri)
  const video = /\.(mp4|mov|webm)$/i.test(uri)
  return (
    <figure className="dv-media">
      {video ? <video src={url} controls preload="metadata" /> : <a href={url} target="_blank" rel="noreferrer"><img src={url} alt={caption ?? ''} loading="lazy" /></a>}
      {caption && <figcaption className="muted small">{caption}</figcaption>}
    </figure>
  )
}

function Chips({ items, limit = 40 }: { items: DumpNode[]; limit?: number }) {
  const [all, setAll] = useState(false)
  const [q, setQ] = useState('')
  const shown = items.filter(i => !q || text(i).toLowerCase().includes(q.toLowerCase()))
  return (
    <div>
      {items.length > limit && <input className="search small-search" placeholder={`Search ${fmt(items.length)}…`} value={q} onChange={e => setQ(e.target.value)} />}
      <div className="dv-chips">
        {(all || q ? shown : shown.slice(0, limit)).map((i, k) => <span key={k} className="dv-chip"><Value n={i} /></span>)}
        {!all && !q && shown.length > limit && <button className="btn small ghost" onClick={() => setAll(true)}>+{fmt(shown.length - limit)} more</button>}
      </div>
    </div>
  )
}

function RecView({ rec, top = false }: { rec: DumpRec; top?: boolean }) {
  return (
    <div className={'dv-rec' + (top ? ' top' : '')}>
      {(rec.title || rec.time) && !top && (
        <div className="dv-rec-head">{rec.title && <b>{rec.title}</b>}{rec.time && <time className="muted small">{fmtTime(rec.time)}</time>}</div>
      )}
      {top && (rec.title || rec.time) && <div className="dv-rec-head"><b>{rec.title}</b>{rec.time && <span className="muted small">{fmtTime(rec.time)}</span>}</div>}
      <dl>
        {rec.fields.map(([l, v], i) => (
          <div key={i} className={'dv-row' + (isFlat(v) ? '' : ' block')}>
            {l ? <dt>{l}</dt> : null}
            <dd className={l ? '' : 'nolabel'}><Value n={v} /></dd>
          </div>
        ))}
      </dl>
    </div>
  )
}

// ------------------------------------------------------------------ lists: tables or cards
const PAGE = 100

function ListView({ items, top = false }: { items: DumpNode[]; top?: boolean }) {
  const [q, setQ] = useState('')
  const [n, setN] = useState(PAGE)
  const [desc, setDesc] = useState(true)
  const recs = items.filter((i): i is DumpRec => i.t === 'rec')
  const allRecs = recs.length === items.length && items.length > 0
  const hasTime = allRecs && recs.some(r => r.time)
  const cols = useMemo(() => {
    if (!allRecs) return null
    const seen: string[] = []
    for (const r of recs) for (const [l] of r.fields) if (!seen.includes(l)) seen.push(l)
    return seen
  }, [items])
  const tabular = allRecs && cols !== null && cols.length <= (top ? 8 : 4) && recs.every(r => r.fields.every(([, v]) => isFlat(v)))

  const shown = useMemo(() => {
    let out = items
    if (q.trim()) { const k = q.toLowerCase(); out = out.filter(i => text(i).toLowerCase().includes(k)) }
    if (hasTime) out = [...out].sort((a, b) => (desc ? 1 : -1) * (((b as DumpRec).time ?? 0) - ((a as DumpRec).time ?? 0)))
    return out
  }, [items, q, desc, hasTime])

  if (!items.length) return <Empty>Nothing in this list.</Empty>
  if (!allRecs && items.every(isScalar)) return top ? <Card><Chips items={items} limit={300} /></Card> : <Chips items={items} />

  const tools = (top || items.length > 20) && (
    <div className="dv-tools">
      <input className="search" placeholder={`Search ${fmt(items.length)} entries…`} value={q} onChange={e => { setQ(e.target.value); setN(PAGE) }} />
      {hasTime && <button className="btn small" onClick={() => setDesc(d => !d)}>{desc ? 'Newest first' : 'Oldest first'}</button>}
      {q && <span className="muted small">{fmt(shown.length)} match{shown.length === 1 ? '' : 'es'}</span>}
    </div>
  )
  const more = shown.length > n && <div className="dv-more"><button className="btn" onClick={() => setN(n + PAGE * 4)}>Show more ({fmt(shown.length - n)} left)</button></div>

  if (tabular) {
    const hasTitle = recs.some(r => r.title)
    const table = (
      <div className="dv-table-wrap">
        <table className="table compact dv-table">
          <thead><tr>{hasTime && <th>Time</th>}{hasTitle && <th>Event</th>}{cols!.map(c => <th key={c}>{c}</th>)}</tr></thead>
          <tbody>
            {(shown.slice(0, n) as DumpRec[]).map((r, i) => {
              const m = new Map(r.fields)
              return (
                <tr key={i}>
                  {hasTime && <td className="nowrap">{r.time ? fmtTime(r.time) : ''}</td>}
                  {hasTitle && <td>{r.title}</td>}
                  {cols!.map(c => <td key={c}>{m.has(c) ? <Value n={m.get(c)!} /> : null}</td>)}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    )
    return top ? <Card pad={false}>{tools && <div className="pad">{tools}</div>}{table}{more}</Card> : <div>{tools}{table}{more}</div>
  }
  return (
    <div className="dv-cards">
      {tools}
      {shown.slice(0, n).map((it, i) => <div key={i} className="dv-card">{it.t === 'rec' ? <RecView rec={it} /> : <Value n={it} />}</div>)}
      {more}
    </div>
  )
}

// ------------------------------------------------------------------ a media folder
function GalleryView({ dump, path }: { dump: Dump; path: string }) {
  const g = useData(() => api.dumpGallery(dump.id, path), [dump.id, path])
  const [n, setN] = useState(120)
  if (g.error) return <div className="page"><ErrorBox msg={g.error} /></div>
  if (!g.data) return <Loading h={400} />
  return (
    <div className="page">
      <div className="page-head"><div><h1>{g.data.title}</h1><p className="muted">{fmt(g.data.items.length)} files · <code>{path}</code></p></div></div>
      <div className="dv-gallery">
        {g.data.items.slice(0, n).map(it => {
          const url = api.dumpMediaUrl(dump.id, it.uri)
          return (
            <a key={it.uri} href={url} target="_blank" rel="noreferrer" title={it.name}>
              {it.video ? <video src={url} preload="metadata" muted /> : <img src={url} alt={it.name} loading="lazy" />}
            </a>
          )
        })}
      </div>
      {g.data.items.length > n && <div className="dv-more"><button className="btn" onClick={() => setN(n + 240)}>Show more</button></div>}
    </div>
  )
}

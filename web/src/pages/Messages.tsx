import { Fragment, ReactNode, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { api, ConvInfo, ConvRow, Msg, SearchHit, SourceRow } from '../api'
import { ErrorBox, Loading, PlatformDot, useApp, useData } from '../components'
import { PLATFORM_NAME, compact, fmt, platformColor } from '../theme'

// Route: #/messages/<source id>/<conversation id>/<message id to jump to>
export default function Messages({ arg }: { arg: string }) {
  const { version, go } = useApp()
  const [sidS, cidS, midS] = arg.split('/')
  const sources = useData(() => api.sources(), [version])
  const settings = useData(() => api.settings(), [])
  const tz = settings.data?.timezone || undefined

  const list = useMemo(() => [...(sources.data ?? [])].sort((a, b) =>
    (a.first_day ?? '').localeCompare(b.first_day ?? '')), [sources.data])
  const sid = Number(sidS) || list[0]?.id || 0
  const source = list.find(s => s.id === sid)
  const cid = Number(cidS) || 0
  const mid = Number(midS) || 0

  if (sources.error) return <div className="page"><ErrorBox msg={sources.error} /></div>
  if (!sources.data || !settings.data) return <div className="page"><Loading h={400} /></div>

  return (
    <div className="msg-page">
      <div className="page-head">
        <div><h1>Messages</h1><p className="muted">Read every chat, one import at a time.</p></div>
      </div>
      <SourceTabs sources={list} sid={sid} onPick={id => go(`messages/${id}`)} />
      {!source ? <div className="card empty">That source no longer exists.</div> : (
        <div className={'msg-app card' + (cid ? ' has-thread' : '')}>
          <ChatList key={sid} source={source} cid={cid} tz={tz} />
          {cid
            ? <Thread key={`${sid}/${cid}`} source={source} cid={cid} mid={mid} tz={tz} />
            : <div className="thread-empty">
                <BubblesIcon />
                <div><b>{source.label}</b></div>
                <div className="muted small">{fmt(source.message_count)} messages in {fmt(source.conversation_count)} chats.<br />Pick a chat on the left, or search across all of them.</div>
              </div>}
        </div>
      )}
    </div>
  )
}

// ------------------------------------------------------------------ source tabs
function SourceTabs({ sources, sid, onPick }: { sources: SourceRow[]; sid: number; onPick: (id: number) => void }) {
  const year = (d: string | null) => d ? d.slice(0, 4) : '?'
  return (
    <div className="source-tabs" role="tablist" aria-label="Sources">
      {sources.map(s => (
        <button key={s.id} role="tab" aria-selected={s.id === sid} className={'source-tab' + (s.id === sid ? ' on' : '')}
          onClick={() => onPick(s.id)} title={s.origin}>
          <PlatformDot p={s.platform} size={10} />
          <span className="st-label">{s.label}</span>
          <span className="st-meta">{year(s.first_day) === year(s.last_day) ? year(s.first_day) : `${year(s.first_day)}–${year(s.last_day)}`} · {compact(s.message_count)}</span>
        </button>
      ))}
    </div>
  )
}

// ------------------------------------------------------------------ chat list + search
function ChatList({ source, cid, tz }: { source: SourceRow; cid: number; tz?: string }) {
  const { go } = useApp()
  const convs = useData(() => api.sourceConversations(source.id), [source.id])
  const [q, setQ] = useState('')
  const [scope, setScope] = useState<'all' | 'chat'>('all')
  const [sort, setSort] = useState<'recent' | 'size'>('recent')
  const [hits, setHits] = useState<{ q: string; results: SearchHit[]; total: number } | null>(null)
  const [searching, setSearching] = useState(false)
  const query = q.trim()

  useEffect(() => {
    if (query.length < 2) { setHits(null); return }
    setSearching(true)
    let alive = true
    const t = setTimeout(() => {
      api.search(query, { source: source.id, conversation: scope === 'chat' && cid ? cid : undefined, limit: 150 })
        .then(r => { if (alive) setHits({ q: query, ...r }) })
        .finally(() => { if (alive) setSearching(false) })
    }, 250)
    return () => { alive = false; clearTimeout(t) }
  }, [query, scope, cid, source.id])

  const shown = useMemo(() => {
    let rows = convs.data ?? []
    if (query) { const l = query.toLowerCase(); rows = rows.filter(c => c.title.toLowerCase().includes(l)) }
    if (sort === 'size') rows = [...rows].sort((a, b) => b.messages - a.messages)
    return rows
  }, [convs.data, query, sort])

  const open = (c: number, m?: number) => go(`messages/${source.id}/${c}` + (m ? `/${m}` : ''))

  return (
    <aside className="chat-list">
      <div className="chat-list-head">
        <div className="search-box">
          <SearchIcon />
          <input value={q} onChange={e => setQ(e.target.value)} placeholder={`Search ${PLATFORM_NAME[source.platform] ?? source.label}`}
            aria-label="Search chats and messages" onKeyDown={e => { if (e.key === 'Escape') setQ('') }} />
          {q && <button className="clear" onClick={() => setQ('')} aria-label="Clear search">×</button>}
        </div>
        <div className="row small">
          {query.length >= 2 && cid ? (
            <div className="segmented" role="radiogroup" aria-label="Search scope">
              <button role="radio" aria-checked={scope === 'all'} className={scope === 'all' ? 'on' : ''} onClick={() => setScope('all')}>All chats</button>
              <button role="radio" aria-checked={scope === 'chat'} className={scope === 'chat' ? 'on' : ''} onClick={() => setScope('chat')}>This chat</button>
            </div>
          ) : (
            <div className="segmented" role="radiogroup" aria-label="Sort chats">
              <button role="radio" aria-checked={sort === 'recent'} className={sort === 'recent' ? 'on' : ''} onClick={() => setSort('recent')}>Recent</button>
              <button role="radio" aria-checked={sort === 'size'} className={sort === 'size' ? 'on' : ''} onClick={() => setSort('size')}>Most messages</button>
            </div>
          )}
          <span className="muted grow-right">{convs.data ? `${fmt(shown.length)} ${shown.length === 1 ? 'chat' : 'chats'}` : ''}</span>
        </div>
      </div>
      <div className="chat-list-body">
        {convs.error && <ErrorBox msg={convs.error} />}
        {!convs.data ? <Loading /> : (
          <>
            {query && shown.length > 0 && <div className="list-label">Chats</div>}
            {shown.map(c => <ChatRow key={c.id} c={c} on={c.id === cid} tz={tz} onClick={() => open(c.id)} />)}
            {query.length >= 2 && (
              <>
                <div className="list-label">Messages{hits && hits.q === query ? ` · ${fmt(hits.total)}` : ''}{searching && <span className="spinner tiny" />}</div>
                {hits && hits.results.map(h => (
                  <button key={h.id} className="hit-row" onClick={() => open(h.conversation_id, h.id)}>
                    <div className="hit-top"><b className="ellipsis">{h.conversation_title}</b><span className="muted small">{fmtShort(h.ts, tz)}</span></div>
                    <div className="hit-text">{h.is_me ? <span className="muted">You: </span> : h.is_group && h.sender ? <span className="muted">{h.sender}: </span> : null}{highlight(snippet(h.text ?? '', hits.q), hits.q)}</div>
                  </button>
                ))}
                {hits && hits.q === query && hits.total === 0 && <div className="empty small">No messages contain “{query}”.</div>}
                {hits && hits.total > hits.results.length && <div className="muted small pad">Showing the newest {fmt(hits.results.length)}. Refine the search to see more.</div>}
              </>
            )}
            {!query && shown.length === 0 && <div className="empty">No chats in this source.</div>}
          </>
        )}
      </div>
    </aside>
  )
}

function ChatRow({ c, on, tz, onClick }: { c: ConvRow; on: boolean; tz?: string; onClick: () => void }) {
  return (
    <button className={'chat-row' + (on ? ' on' : '')} onClick={onClick} aria-current={on}>
      <Avatar name={c.title} group={!!c.is_group} />
      <div className="chat-row-main">
        <div className="chat-row-top">
          <span className="chat-title">{c.title}</span>
          <span className="chat-time">{fmtShort(c.last_ts, tz)}</span>
        </div>
        <div className="chat-row-bottom">
          <span className="chat-preview">{c.last_is_me ? 'You: ' : ''}{previewText(c.last_kind, c.last_text)}</span>
          <span className="chat-count" title={`${fmt(c.messages)} messages in this import`}>{compact(c.messages)}</span>
        </div>
      </div>
    </button>
  )
}

// ------------------------------------------------------------------ thread
type ScrollIntent = { kind: 'bottom' } | { kind: 'anchor'; id: number; flash: boolean } | { kind: 'prepend'; height: number; top: number } | { kind: 'none' }

function Thread({ source, cid, mid, tz }: { source: SourceRow; cid: number; mid: number; tz?: string }) {
  const { go, toast } = useApp()
  const [allSources, setAllSources] = useState(false)
  const srcParam = allSources ? undefined : source.id
  const info = useData<ConvInfo>(() => api.conversation(cid, source.id), [cid, source.id])
  const [items, setItems] = useState<Msg[]>([])
  const [older, setOlder] = useState(false)
  const [newer, setNewer] = useState(false)
  const [busy, setBusy] = useState<'init' | 'older' | 'newer' | null>('init')
  const [err, setErr] = useState<string | null>(null)
  const [flash, setFlash] = useState(0)
  const [showLatest, setShowLatest] = useState(false)
  const [viewDay, setViewDay] = useState<string | null>(null)
  const days = useData(() => api.conversationDays(cid, srcParam), [cid, srcParam])
  const scroller = useRef<HTMLDivElement>(null)
  const intent = useRef<ScrollIntent>({ kind: 'none' })
  const gen = useRef(0)

  const load = async (o: { around?: number; date?: string }, scroll: 'bottom' | 'anchor') => {
    const g = ++gen.current
    setBusy('init'); setErr(null)
    try {
      const p = await api.messages(cid, { source: srcParam, ...o })
      if (g !== gen.current) return
      intent.current = scroll === 'anchor' && p.anchor
        ? { kind: 'anchor', id: p.anchor, flash: !!o.around }
        : { kind: 'bottom' }
      setItems(p.messages); setOlder(p.has_older); setNewer(p.has_newer)
    } catch (e) { if (g === gen.current) setErr((e as Error).message) }
    finally { if (g === gen.current) setBusy(null) }
  }

  useEffect(() => { load(mid ? { around: mid } : {}, mid ? 'anchor' : 'bottom') // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cid, mid, allSources])

  const more = async (dir: 'older' | 'newer') => {
    if (busy || !items.length) return
    const g = gen.current
    setBusy(dir)
    try {
      const p = await api.messages(cid, dir === 'older'
        ? { source: srcParam, before: items[0].id }
        : { source: srcParam, after: items[items.length - 1].id })
      if (g !== gen.current) return
      if (dir === 'older') {
        const el = scroller.current!
        intent.current = { kind: 'prepend', height: el.scrollHeight, top: el.scrollTop }
        setItems(x => [...p.messages, ...x]); setOlder(p.has_older)
      } else {
        intent.current = { kind: 'none' }
        setItems(x => [...x, ...p.messages]); setNewer(p.has_newer)
      }
    } catch (e) { toast((e as Error).message, 'err') }
    finally { if (g === gen.current) setBusy(null) }
  }

  useLayoutEffect(() => {
    const el = scroller.current
    if (!el) return
    const i = intent.current
    intent.current = { kind: 'none' }
    if (i.kind === 'bottom') el.scrollTop = el.scrollHeight
    else if (i.kind === 'prepend') el.scrollTop = i.top + (el.scrollHeight - i.height)
    else if (i.kind === 'anchor') {
      const node = el.querySelector<HTMLElement>(`[data-mid="${i.id}"]`)
      if (node) el.scrollTop = node.offsetTop - (i.flash ? el.clientHeight / 2 - node.offsetHeight / 2 : 56)
      if (i.flash) setFlash(i.id)
    }
    trackView()
  }, [items])

  // Day of the topmost visible message, for the timeline marker.
  const trackView = () => {
    const el = scroller.current
    if (!el || !items.length) { setViewDay(null); return }
    const nodes = el.querySelectorAll<HTMLElement>('.msg-list > [data-mid]')
    const top = el.scrollTop + 48
    let lo = 0, hi = nodes.length - 1
    while (lo < hi) {
      const m = (lo + hi) >> 1
      if (nodes[m].offsetTop + nodes[m].offsetHeight < top) lo = m + 1; else hi = m
    }
    const id = Number(nodes[lo]?.dataset.mid)
    const msg = items.find(x => x.id === id)
    setViewDay(msg ? isoDay(msg.ts, tz) : null)
  }

  const onScroll = () => {
    const el = scroller.current!
    if (el.scrollTop < 300 && older && !busy) more('older')
    const fromBottom = el.scrollHeight - el.scrollTop - el.clientHeight
    if (fromBottom < 300 && newer && !busy) more('newer')
    setShowLatest(newer || fromBottom > 1200)
    trackView()
  }

  const jumpLatest = () => {
    if (newer) load({}, 'bottom')
    else scroller.current?.scrollTo({ top: scroller.current.scrollHeight, behavior: 'smooth' })
  }

  const c = info.data
  const others = c ? c.messages - c.in_source : 0
  const first = c ? (allSources ? c.first_ts : c.source_first_ts) : null
  const last = c ? (allSources ? c.last_ts : c.source_last_ts) : null
  const dateMin = first ? isoDay(first, tz) : undefined
  const dateMax = last ? isoDay(last, tz) : undefined

  return (
    <section className="thread">
      <header className="thread-head">
        <button className="btn ghost small back" onClick={() => go(`messages/${source.id}`)} aria-label="Back to chats">‹</button>
        {c ? <Avatar name={c.title} group={!!c.is_group} /> : <span className="avatar" />}
        <div className="thread-title">
          <div className="row nowrap">
            <h2>{c?.title ?? '…'}</h2>
            {c && (c.is_group
              ? <a className="small" href={`#/group/${c.id}`}>stats</a>
              : c.counterpart_id && <a className="small" href={`#/people/${c.counterpart_id}`}>stats</a>)}
          </div>
          {c && <div className="muted small ellipsis-line">
            {fmt(allSources ? c.messages : c.in_source)} messages · {fmtDay(first, tz, true)} – {fmtDay(last, tz, true)}
            {c.is_group ? ` · ${c.members.filter(m => !m.is_me).map(m => m.name).join(', ')}` : ''}
          </div>}
        </div>
        <div className="thread-actions">
          {others > 0 && (
            <label className="toggle small" title="This chat also has messages from other imports of the same platform">
              <input type="checkbox" checked={allSources} onChange={e => setAllSources(e.target.checked)} />
              +{fmt(others)} from other imports
            </label>
          )}
          <label className="date-jump small" title="Jump to a date">
            <CalendarIcon />
            <input type="date" min={dateMin} max={dateMax} aria-label="Jump to date"
              onChange={e => { if (e.target.value) { load({ date: e.target.value }, 'anchor'); e.target.value = '' } }} />
          </label>
        </div>
      </header>
      <div className="thread-body-wrap">
      <div className="thread-body" ref={scroller} onScroll={onScroll}>
        {err && <ErrorBox msg={err} />}
        {busy === 'init' && !items.length ? <Loading h={300} /> : (
          <>
            <div className="thread-edge">
              {busy === 'older' ? <span className="spinner" /> : older
                ? <button className="btn ghost small" onClick={() => more('older')}>Load earlier messages</button>
                : items.length > 0 && <span className="muted small">Start of {allSources ? 'this chat' : `this chat in ${source.label}`}</span>}
            </div>
            <MessageList items={items} group={!!c?.is_group} platform={c?.platform ?? source.platform} flash={flash} tz={tz} />
            {items.length === 0 && !busy && <div className="empty">No messages.</div>}
            <div className="thread-edge">{busy === 'newer' && <span className="spinner" />}</div>
          </>
        )}
        {busy === 'init' && items.length > 0 && <div className="thread-veil"><span className="spinner" /></div>}
      </div>
      {showLatest && <button className="jump-latest" onClick={jumpLatest} aria-label="Jump to latest messages">↓</button>}
      </div>
      {days.data && days.data.days.length > 0 && (
        <Timeline days={days.data.days} viewDay={viewDay} onJump={d => load({ date: d }, 'anchor')} />
      )}
    </section>
  )
}

function MessageList({ items, group, platform, flash, tz }: { items: Msg[]; group: boolean; platform: string; flash: number; tz?: string }) {
  const { mode } = useApp()
  const tint = platformColor(platform, mode)
  const out: ReactNode[] = []
  let prevDay = ''
  items.forEach((m, i) => {
    const day = isoDay(m.ts, tz)
    if (day !== prevDay) {
      out.push(<div key={'d' + day + m.id} className="day-sep"><span>{fmtDay(m.ts, tz)}</span></div>)
      prevDay = day
    }
    if (m.kind === 'system') {
      out.push(<div key={m.id} data-mid={m.id} className={'sys-msg' + (flash === m.id ? ' flash' : '')}>{m.text || 'System message'}</div>)
      return
    }
    const prev = items[i - 1], next = items[i + 1]
    const same = (a?: Msg) => a && a.kind !== 'system' && a.is_me === m.is_me && a.sender === m.sender &&
      Math.abs(a.ts - m.ts) < 300 && isoDay(a.ts, tz) === day
    const first = !same(prev), last = !same(next)
    out.push(
      <div key={m.id} data-mid={m.id} className={'msg ' + (m.is_me ? 'me' : 'them') + (first ? ' first' : '') + (last ? ' last' : '') + (flash === m.id ? ' flash' : '')}>
        {group && !m.is_me && <div className="msg-avatar">{last && <Avatar name={m.sender ?? '?'} small />}</div>}
        <div className={'bubble kind-' + m.kind} style={m.is_me ? { ['--tint' as string]: tint } : undefined}>
          {group && !m.is_me && first && <div className="msg-sender" style={{ color: nameColor(m.sender ?? '') }}>{m.sender ?? 'Unknown'}</div>}
          <MsgBody m={m} />
          <span className="msg-time" title={new Date(m.ts * 1000).toLocaleString(undefined, { timeZone: tz })}>{fmtTime(m.ts, tz)}</span>
        </div>
      </div>,
    )
  })
  return <div className="msg-list">{out}</div>
}

// ------------------------------------------------------------------ timeline scroller
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
type Bucket = { key: string; n: number }
type Unit = 'day' | 'week' | 'month'

const utc = (d: string) => new Date(d + 'T00:00:00Z')
const iso = (d: Date) => d.toISOString().slice(0, 10)
function bucketKey(day: string, unit: Unit) {
  if (unit === 'day') return day
  if (unit === 'month') return day.slice(0, 7) + '-01'
  const d = utc(day)
  d.setUTCDate(d.getUTCDate() - (d.getUTCDay() + 6) % 7)   // Monday
  return iso(d)
}
function nextKey(key: string, unit: Unit) {
  const d = utc(key)
  if (unit === 'day') d.setUTCDate(d.getUTCDate() + 1)
  else if (unit === 'week') d.setUTCDate(d.getUTCDate() + 7)
  else d.setUTCMonth(d.getUTCMonth() + 1)
  return iso(d)
}
function bucketLabel(key: string, unit: Unit) {
  const [y, m, d] = key.split('-').map(Number)
  if (unit === 'month') return `${MONTHS[m - 1]} ${y}`
  return `${unit === 'week' ? 'Week of ' : ''}${d} ${MONTHS[m - 1]} ${y}`
}

function Timeline({ days, viewDay, onJump }: { days: [string, number][]; viewDay: string | null; onJump: (day: string) => void }) {
  const ref = useRef<HTMLDivElement>(null)
  const [hover, setHover] = useState<number | null>(null)
  const [drag, setDrag] = useState(false)

  const { buckets, unit, max } = useMemo(() => {
    const spanDays = (utc(days[days.length - 1][0]).getTime() - utc(days[0][0]).getTime()) / 864e5
    const unit: Unit = spanDays > 540 ? 'month' : spanDays > 90 ? 'week' : 'day'
    const counts = new Map<string, number>()
    for (const [d, n] of days) { const k = bucketKey(d, unit); counts.set(k, (counts.get(k) ?? 0) + n) }
    const buckets: Bucket[] = []
    const end = bucketKey(days[days.length - 1][0], unit)
    for (let k = bucketKey(days[0][0], unit); k <= end; k = nextKey(k, unit)) buckets.push({ key: k, n: counts.get(k) ?? 0 })
    return { buckets, unit, max: Math.max(...buckets.map(b => b.n)) }
  }, [days])

  const viewIdx = useMemo(() => {
    if (!viewDay) return -1
    const k = bucketKey(viewDay, unit)
    return buckets.findIndex(b => b.key === k)
  }, [viewDay, unit, buckets])

  const idxAt = (clientX: number) => {
    const r = ref.current!.getBoundingClientRect()
    return Math.max(0, Math.min(buckets.length - 1, Math.floor((clientX - r.left) / r.width * buckets.length)))
  }
  // Snap to the nearest bucket that has messages, so a jump never lands on an empty stretch.
  const nearestFilled = (i: number) => {
    for (let d = 0; d < buckets.length; d++) {
      if (buckets[i + d]?.n) return i + d
      if (buckets[i - d]?.n) return i - d
    }
    return i
  }

  // Year (or month) ticks along the bottom
  const ticks = useMemo(() => {
    const out: { i: number; label: string }[] = []
    let prev = ''
    buckets.forEach((b, i) => {
      const label = unit === 'day' ? (b.key.slice(8) === '01' || i === 0 ? `${MONTHS[Number(b.key.slice(5, 7)) - 1]}` : '') : b.key.slice(0, 4)
      if (label && label !== prev) { out.push({ i, label }); prev = label }
    })
    const minGap = buckets.length / 12   // keep labels from colliding
    // A partial first period (chat starts in October) yields to the next round label.
    if (out.length > 1 && out[1].i - out[0].i < minGap) out.shift()
    const kept: typeof out = []
    for (const t of out) if (!kept.length || t.i - kept[kept.length - 1].i >= minGap) kept.push(t)
    return kept
  }, [buckets, unit])

  const shown = hover ?? (viewIdx >= 0 ? viewIdx : null)
  const pct = (i: number) => (i + 0.5) / buckets.length * 100

  return (
    <div className="timeline">
      <div className="tl-info small">
        {shown !== null ? <><b>{bucketLabel(buckets[shown].key, unit)}</b><span className="muted"> · {fmt(buckets[shown].n)} {buckets[shown].n === 1 ? 'message' : 'messages'}</span></> : <span className="muted">Timeline</span>}
        <span className="muted tl-hint">{hover !== null ? 'Click to jump' : `per ${unit}`}</span>
      </div>
      <div ref={ref} className={'tl-bars' + (drag ? ' dragging' : '')} role="slider" tabIndex={0}
        aria-label="Chat timeline" aria-valuemin={0} aria-valuemax={buckets.length - 1} aria-valuenow={viewIdx}
        aria-valuetext={viewIdx >= 0 ? bucketLabel(buckets[viewIdx].key, unit) : undefined}
        onPointerMove={e => setHover(idxAt(e.clientX))}
        onPointerLeave={() => { if (!drag) setHover(null) }}
        onPointerDown={e => { (e.target as HTMLElement).setPointerCapture(e.pointerId); setDrag(true); setHover(idxAt(e.clientX)) }}
        onPointerUp={e => {
          if (!drag) return
          setDrag(false)
          const i = nearestFilled(idxAt(e.clientX))
          setHover(null)
          onJump(buckets[i].key)
        }}
        onKeyDown={e => {
          const step = e.key === 'ArrowLeft' ? -1 : e.key === 'ArrowRight' ? 1 : 0
          if (!step) return
          e.preventDefault()
          let i = (viewIdx < 0 ? buckets.length : viewIdx) + step
          while (buckets[i] && !buckets[i].n) i += step
          if (buckets[i]) onJump(buckets[i].key)
        }}>
        {buckets.map((b, i) => (
          <div key={b.key} className={'tl-bar' + (i === viewIdx ? ' cur' : '') + (i === hover ? ' hov' : '')}>
            <span style={{ height: b.n ? `${Math.max(8, Math.sqrt(b.n / max) * 100)}%` : 0 }} />
          </div>
        ))}
        {viewIdx >= 0 && <div className="tl-marker" style={{ left: `${pct(viewIdx)}%` }} />}
        {hover !== null && <div className="tl-marker hov" style={{ left: `${pct(hover)}%` }} />}
      </div>
      <div className="tl-ticks">
        {ticks.map(t => <span key={t.i} style={{ left: `${t.i / buckets.length * 100}%` }}>{t.label}</span>)}
      </div>
    </div>
  )
}

const KIND_LABEL: Record<string, [string, string]> = {
  media: ['📷', 'Photo or video'], call: ['📞', 'Call'], sticker: ['🏷️', 'Sticker'], snap: ['👻', 'Snap'],
  deleted: ['🚫', 'This message was deleted'],
}

function MsgBody({ m }: { m: Msg }) {
  const label = KIND_LABEL[m.kind]
  if (m.kind === 'deleted') return <span className="msg-text deleted">{label[0]} {m.text || label[1]}</span>
  if (label) return (
    <span className="msg-text">
      <span className="kind-chip">{label[0]} {m.kind === 'call' && m.text ? m.text : label[1]}</span>
      {m.text && m.kind !== 'call' && <><br />{linkify(m.text)}</>}
    </span>
  )
  return <span className="msg-text">{m.text ? linkify(m.text) : <span className="muted">(empty)</span>}</span>
}

// ------------------------------------------------------------------ helpers
const URL_RE = /(https?:\/\/[^\s<>"]+[^\s<>".,;:!?)\]'])/g

function linkify(text: string): ReactNode {
  const parts = text.split(URL_RE)
  if (parts.length === 1) return text
  return parts.map((p, i) => i % 2 ? <a key={i} href={p} target="_blank" rel="noreferrer noopener">{p}</a> : <Fragment key={i}>{p}</Fragment>)
}

function snippet(text: string, q: string, span = 60): string {
  const i = text.toLowerCase().indexOf(q.toLowerCase())
  if (i < 0 || text.length <= span * 2) return text
  const s = Math.max(0, i - span), e = Math.min(text.length, i + q.length + span)
  return (s > 0 ? '…' : '') + text.slice(s, e) + (e < text.length ? '…' : '')
}

function highlight(text: string, q: string): ReactNode {
  if (!q) return text
  const l = text.toLowerCase(), ql = q.toLowerCase(), out: ReactNode[] = []
  let at = 0, i
  while ((i = l.indexOf(ql, at)) >= 0) {
    out.push(text.slice(at, i), <mark key={i}>{text.slice(i, i + q.length)}</mark>)
    at = i + q.length
  }
  out.push(text.slice(at))
  return out
}

function previewText(kind: string, text: string | null): string {
  const label = KIND_LABEL[kind]
  if (label && kind !== 'deleted') return `${label[0]} ${kind === 'call' && text ? text : label[1]}`
  return (text ?? '').replace(/\s+/g, ' ') || (label ? label[1] : '')
}

const dtf = (tz: string | undefined, o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat(undefined, { timeZone: tz, ...o })
function isoDay(ts: number, tz?: string) {
  const p = Object.fromEntries(dtf(tz, { year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(new Date(ts * 1000)).map(x => [x.type, x.value]))
  return `${p.year}-${p.month}-${p.day}`
}
function fmtTime(ts: number, tz?: string) { return dtf(tz, { hour: 'numeric', minute: '2-digit' }).format(new Date(ts * 1000)) }
function fmtDay(ts: number | null, tz?: string, short = false) {
  if (!ts) return '—'
  return dtf(tz, short ? { year: 'numeric', month: 'short', day: 'numeric' } : { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' }).format(new Date(ts * 1000))
}
function fmtShort(ts: number, tz?: string) {
  const d = new Date(ts * 1000), now = new Date()
  if (isoDay(ts, tz) === isoDay(now.getTime() / 1000, tz)) return fmtTime(ts, tz)
  if (d.getFullYear() === now.getFullYear()) return dtf(tz, { month: 'short', day: 'numeric' }).format(d)
  return dtf(tz, { year: '2-digit', month: 'numeric', day: 'numeric' }).format(d)
}

function hash(s: string) { let h = 0; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0; return Math.abs(h) }
const nameColor = (s: string) => `hsl(${hash(s) % 360} 55% var(--name-l, 62%))`

function Avatar({ name, group = false, small = false }: { name: string; group?: boolean; small?: boolean }) {
  const initials = name.replace(/[^\p{L}\p{N} ]/gu, '').trim().split(/\s+/).slice(0, 2).map(w => w[0]?.toUpperCase() ?? '').join('') || '?'
  return (
    <span className={'avatar' + (small ? ' small' : '')} style={{ background: `hsl(${hash(name) % 360} 45% var(--avatar-l, 38%))` }} aria-hidden>
      {group ? <svg viewBox="0 0 24 24" width={small ? 12 : 18} height={small ? 12 : 18}><path d="M9 11a4 4 0 100-8 4 4 0 000 8zM2 21c0-4 3-6 7-6s7 2 7 6M17 11a3 3 0 100-6M18 15c2.5.4 4 2 4 5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" /></svg> : initials}
    </span>
  )
}

const SearchIcon = () => <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden><path d="M11 18a7 7 0 100-14 7 7 0 000 14zM21 21l-4.3-4.3" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" /></svg>
const CalendarIcon = () => <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden><path d="M4 6h16v14H4zM4 10h16M8 3v4M16 3v4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" /></svg>
const BubblesIcon = () => <svg viewBox="0 0 48 48" width="56" height="56" aria-hidden><path d="M8 10h22a4 4 0 014 4v10a4 4 0 01-4 4H18l-7 6v-6H8a4 4 0 01-4-4V14a4 4 0 014-4z" fill="var(--accent-soft)" stroke="var(--accent)" strokeWidth="2" strokeLinejoin="round" /><path d="M38 18h2a4 4 0 014 4v10a4 4 0 01-4 4h-2v5l-6-5h-8a4 4 0 01-4-4v-2" fill="none" stroke="var(--ink-3)" strokeWidth="2" strokeLinejoin="round" /></svg>

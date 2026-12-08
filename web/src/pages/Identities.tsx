import { useEffect, useMemo, useRef, useState } from 'react'
import { api, Handle, PersonRow, SuggPerson } from '../api'
import { Card, ErrorBox, Loading, PlatformDot, useApp, useData } from '../components'
import { PLATFORM_NAME, fmt } from '../theme'
import { MergeWith } from '../MergeWith'

export default function Identities() {
  const { version, bump, toast } = useApp()
  const people = useData(() => api.people(), [version])
  const sugg = useData(() => api.suggestions(), [version])
  const unres = useData(() => api.unresolved(), [version])
  const [q, setQ] = useState('')
  const [selected, setSelected] = useState<number[]>([])
  const [limit, setLimit] = useState(80)
  const [showHidden, setShowHidden] = useState(false)
  const [suggOpen, setSuggOpen] = useState(() => localStorage.getItem('textplot.suggOpen') !== '0')
  const [suggShown, setSuggShown] = useState(5)
  const [showWeak, setShowWeak] = useState(false)
  const toggleSugg = () => { localStorage.setItem('textplot.suggOpen', suggOpen ? '0' : '1'); setSuggOpen(!suggOpen) }

  const act = async (p: Promise<unknown>, msg: string) => {
    try { await p; toast(msg); bump() } catch (e) { toast(String((e as Error).message), 'err') }
  }

  const list = useMemo(() => {
    const ql = q.toLowerCase()
    return (people.data ?? []).filter(p => (showHidden || !p.hidden) && (!ql || p.name.toLowerCase().includes(ql) ||
      p.handles.some(h => h.handle.toLowerCase().includes(ql) || (h.display_name ?? '').toLowerCase().includes(ql))))
  }, [people.data, q, showHidden])
  const byId = useMemo(() => Object.fromEntries((people.data ?? []).map(p => [p.id, p])), [people.data])

  const mergeSelected = (target: number) => {
    act(api.merge(target, selected.filter(s => s !== target)), `Merged ${selected.length} into ${byId[target]?.name}`)
    setSelected([])
  }

  return (
    <div className="page">
      <div className="page-head"><div><h1>Identities</h1>
        <p className="muted">One person can have many handles across platforms. Merge them so charts count them as one.</p></div></div>

      {unres.data && unres.data.length > 0 && (
        <Card title="Which one is you?" subtitle="These 1:1 chats couldn't tell which participant is you. Pick yourself once per platform and the rest resolves.">
          <div className="unres">
            {unres.data.slice(0, 8).map(c => (
              <div key={c.id} className="unres-row">
                <span><PlatformDot p={c.platform} /> <b>{c.title}</b> <span className="muted small">{fmt(c.message_count)} msgs</span></span>
                <span className="unres-btns">
                  {c.members.map(m => (
                    <button key={m.id} className="btn small" onClick={() => act(api.patchPerson(m.id, { is_me: true }), `${m.name} marked as you`)}>{m.name} is me</button>
                  ))}
                </span>
              </div>
            ))}
          </div>
        </Card>
      )}

      {sugg.data && sugg.data.length > 0 && (
        <Card title="Suggested merges"
          subtitle={(() => {
            const strong = sugg.data.filter(s => s.score >= 0.8).length
            return `${strong} likely ${strong === 1 ? 'match' : 'matches'}` + (sugg.data.length > strong ? ` · ${sugg.data.length - strong} first-name-only` : '')
          })()}
          actions={<button className="btn ghost small" onClick={toggleSugg} aria-expanded={suggOpen}>{suggOpen ? 'Collapse' : 'Show'}</button>}>
          {suggOpen && (() => {
            const pool = showWeak ? sugg.data : sugg.data.filter(s => s.score >= 0.8)
            const weak = sugg.data.length - sugg.data.filter(s => s.score >= 0.8).length
            return <>
          <div className="suggestions">
            {pool.length === 0 && <p className="muted small">No strong matches left.</p>}
            {pool.slice(0, suggShown).map(s => (
              <div key={`${s.a.id}-${s.b.id}`} className="sugg">
                <SuggSide p={s.a} />
                <div className="sugg-mid"><span className={'score ' + (s.score >= 0.9 ? 'hi' : '')}>{Math.round(s.score * 100)}%</span><span className="muted small">{s.reason}</span></div>
                <SuggSide p={s.b} />
                <div className="sugg-actions">
                  <button className="btn primary small" onClick={() => act(api.merge(s.a.messages >= s.b.messages ? s.a.id : s.b.id, [s.a.messages >= s.b.messages ? s.b.id : s.a.id], true), `Merged ${s.a.name} + ${s.b.name}`)}>Merge</button>
                  <button className="btn ghost small" onClick={() => act(api.dismiss(s.a.id, s.b.id), 'Dismissed')}>Not the same</button>
                </div>
              </div>
            ))}
          </div>
          <div className="sugg-more">
            {pool.length > suggShown && <button className="btn ghost small" onClick={() => setSuggShown(suggShown + 10)}>Show {Math.min(10, pool.length - suggShown)} more</button>}
            {weak > 0 && <label className="small muted"><input type="checkbox" checked={showWeak} onChange={e => setShowWeak(e.target.checked)} /> Include {weak} first-name-only matches</label>}
          </div>
            </>
          })()}
        </Card>
      )}

      <Card title="People" actions={<>
        <input className="search" placeholder="Search names or handles…" value={q} onChange={e => setQ(e.target.value)} />
        <label className="small"><input type="checkbox" checked={showHidden} onChange={e => setShowHidden(e.target.checked)} /> Show hidden</label>
      </>} pad={false}>
        {selected.length > 0 && (
          <div className="bulkbar">
            <span><b>{selected.length}</b> selected</span>
            {selected.length > 1 && <>
              <span className="muted">Merge into:</span>
              {selected.map(id => <button key={id} className="btn small" onClick={() => mergeSelected(id)}>{byId[id]?.name}</button>)}
            </>}
            <button className="btn ghost small" onClick={() => { act(Promise.all(selected.map(id => api.patchPerson(id, { hidden: true }))), `Hid ${selected.length}`); setSelected([]) }}>Hide</button>
            <button className="btn ghost small" onClick={() => setSelected([])}>Clear</button>
          </div>
        )}
        {people.error && <ErrorBox msg={people.error} />}
        {!people.data ? <Loading /> : (
          <table className="table people-table">
            <thead><tr><th style={{ width: 28 }}></th><th>Name</th><th>Handles</th><th className="num" title="Every message in your 1:1 chats with them, from either of you">1:1 chats</th><th className="num" title="Messages they sent in group chats">Sent in groups</th><th></th></tr></thead>
            <tbody>
              {list.slice(0, limit).map(p => (
                <PersonRowView key={p.id} p={p} checked={selected.includes(p.id)} all={people.data!}
                  onCheck={c => setSelected(c ? [...selected, p.id] : selected.filter(x => x !== p.id))} act={act} />
              ))}
            </tbody>
          </table>
        )}
        {list.length > limit && <div className="pad"><button className="btn ghost" onClick={() => setLimit(limit + 200)}>Show more ({list.length - limit} left)</button></div>}
      </Card>

      <Settings />
    </div>
  )
}

function SuggSide({ p }: { p: SuggPerson }) {
  return (
    <div className="sugg-side">
      <a href={'#/people/' + p.id}><b>{p.name}</b></a>
      <div className="handles">{p.handles.slice(0, 3).map(h => <span key={h.platform + h.handle} className="handle"><PlatformDot p={h.platform} />{h.handle}</span>)}</div>
      <span className="muted small">{[p.dm_messages ? `${fmt(p.dm_messages)} in 1:1 chats` : '', p.group_messages ? `${fmt(p.group_messages)} sent in groups` : ''].filter(Boolean).join(' · ') || 'no messages'}</span>
    </div>
  )
}

function PersonRowView({ p, checked, onCheck, all, act }: {
  p: PersonRow; checked: boolean; onCheck: (c: boolean) => void; all: PersonRow[]
  act: (p: Promise<unknown>, msg: string) => void
}) {
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState(p.name)
  useEffect(() => setName(p.name), [p.name])
  const save = () => { setEditing(false); if (name.trim() && name !== p.name) act(api.patchPerson(p.id, { name }), 'Renamed') }
  return (
    <tr className={(p.hidden ? 'dim ' : '') + (checked ? 'sel' : '')}>
      <td>{!p.is_me && <input type="checkbox" checked={checked} onChange={e => onCheck(e.target.checked)} aria-label={'Select ' + p.name} />}</td>
      <td>
        {editing ? <input autoFocus value={name} onChange={e => setName(e.target.value)} onBlur={save} onKeyDown={e => { if (e.key === 'Enter') save(); if (e.key === 'Escape') { setName(p.name); setEditing(false) } }} />
          : <span className="pname" onClick={() => setEditing(true)} title="Click to rename">{p.name}{p.is_me ? <span className="me-badge">you</span> : null}</span>}
      </td>
      <td><div className="handles">{p.handles.map(h => <HandleChip key={h.id} h={h} person={p} all={all} act={act} />)}</div></td>
      <td className="num">{p.dm_messages ? fmt(p.dm_messages) : '—'}</td>
      <td className="num muted">{p.group_messages ? fmt(p.group_messages) : '—'}</td>
      <td className="row-actions">
        {!p.is_me && <a className="btn ghost small" href={'#/people/' + p.id}>Open</a>}
        {!p.is_me && <MergeWith person={p} people={all} />}
        {!p.is_me && <button className="btn ghost small" onClick={() => act(api.patchPerson(p.id, { hidden: !p.hidden }), p.hidden ? 'Unhidden' : 'Hidden from charts')}>{p.hidden ? 'Unhide' : 'Hide'}</button>}
        {!p.is_me && <button className="btn ghost small" onClick={() => { if (confirm(`Mark "${p.name}" as you? Their handles become yours.`)) act(api.patchPerson(p.id, { is_me: true }), 'Updated') }}>This is me</button>}
      </td>
    </tr>
  )
}

function HandleChip({ h, person, all, act }: { h: Handle; person: PersonRow; all: PersonRow[]; act: (p: Promise<unknown>, m: string) => void }) {
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const ref = useRef<HTMLSpanElement>(null)
  useEffect(() => {
    const f = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('mousedown', f)
    return () => document.removeEventListener('mousedown', f)
  }, [])
  const targets = all.filter(p => p.id !== person.id && (!q || p.name.toLowerCase().includes(q.toLowerCase()))).slice(0, 8)
  return (
    <span className="handle-wrap" ref={ref}>
      <button className="handle" onClick={() => setOpen(!open)} title={`${PLATFORM_NAME[h.platform] ?? h.platform}: ${h.handle}${h.display_name ? ' (' + h.display_name + ')' : ''}
${fmt(h.dm_messages ?? 0)} in 1:1 chats · ${fmt(h.group_messages ?? 0)} sent in groups`}>
        <PlatformDot p={h.platform} />{h.display_name && h.display_name !== h.handle ? h.display_name : h.handle}
      </button>
      {open && (
        <div className="menu">
          <div className="menu-title"><PlatformDot p={h.platform} /> {h.handle}</div>
          {person.handles.length > 1 && <button onClick={() => { setOpen(false); act(api.assignHandle(h.id, null), 'Split into a new person') }}>Split into new person</button>}
          <input autoFocus placeholder="Move to person…" value={q} onChange={e => setQ(e.target.value)} />
          {targets.map(t => <button key={t.id} onClick={() => { setOpen(false); act(api.assignHandle(h.id, t.id), `Moved to ${t.name}`) }}>{t.is_me ? 'You' : t.name}</button>)}
        </div>
      )}
    </span>
  )
}

function Settings() {
  const { toast, bump, version } = useApp()
  const s = useData(() => api.settings(), [version])
  const [names, setNames] = useState('')
  const [tz, setTz] = useState('')
  const [map, setMap] = useState('')
  useEffect(() => { if (s.data) { setNames(s.data.my_names.join(', ')); setTz(s.data.timezone ?? '') } }, [s.data])
  const save = async () => {
    try {
      await api.saveSettings({ my_names: names.split(',').map(x => x.trim()).filter(Boolean), timezone: tz })
      toast('Settings saved'); bump()
    } catch (e) { toast(String((e as Error).message), 'err') }
  }
  const applyMap = async () => {
    try {
      const r = await api.aliasMap(JSON.parse(map))
      toast(`Merged ${r.merged} identities`); setMap(''); bump()
    } catch (e) { toast(String((e as Error).message), 'err') }
  }
  return (
    <div className="grid2">
      <Card title="About you" subtitle="Used to detect which side of a chat is you when an export doesn't say.">
        <div className="form">
          <label>Your names / usernames <input value={names} onChange={e => setNames(e.target.value)} placeholder="e.g. Nikhil, nikhilk, nik_k" /></label>
          <label>Timezone (IANA, blank = this computer's) <input value={tz} onChange={e => setTz(e.target.value)} placeholder="Europe/London" /></label>
          <button className="btn primary" onClick={save}>Save</button>
        </div>
      </Card>
      <Card title="Bulk alias map" subtitle='Paste JSON mapping handles or names to one canonical name.'>
        <div className="form">
          <textarea rows={5} value={map} onChange={e => setMap(e.target.value)} placeholder={'{\n  "ossian_keith": "Ossian Keith",\n  "ossian1234": "Ossian Keith"\n}'} />
          <button className="btn" disabled={!map.trim()} onClick={applyMap}>Apply</button>
        </div>
      </Card>
    </div>
  )
}

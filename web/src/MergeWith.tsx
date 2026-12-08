import { useEffect, useMemo, useRef, useState } from 'react'
import { api, PersonRow } from './api'
import { PlatformDot, useApp } from './components'
import { fmt } from './theme'

/** "Merge with…": fold another whole person (every handle and chat) into this one, or this one
 *  into them. The busier of the two keeps its id; the better full name wins. */
export function MergeWith({ person, people, onMerged, className = 'btn ghost small', align = 'right' }: {
  person: { id: number; name: string }
  people?: PersonRow[]
  onMerged?: (id: number) => void
  className?: string
  align?: 'left' | 'right'
}) {
  const { bump, toast } = useApp()
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const [loaded, setLoaded] = useState<PersonRow[] | null>(null)
  const ref = useRef<HTMLSpanElement>(null)
  const all = people ?? loaded

  useEffect(() => {
    if (open && !people && !loaded) api.people().then(setLoaded).catch(e => toast(String(e.message), 'err'))
  }, [open, people, loaded, toast])
  useEffect(() => {
    const f = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('mousedown', f)
    return () => document.removeEventListener('mousedown', f)
  }, [])

  const size = (p: PersonRow) => (p.dm_messages || 0) + (p.group_messages || 0)
  const matches = useMemo(() => {
    if (!all) return []
    const ql = q.trim().toLowerCase()
    const first = person.name.split(' ')[0].toLowerCase()
    return all
      .filter(p => p.id !== person.id && !p.is_me)
      .filter(p => ql ? (p.name.toLowerCase().includes(ql) ||
        p.handles.some(h => h.handle.toLowerCase().includes(ql) || (h.display_name ?? '').toLowerCase().includes(ql)))
        : p.name.toLowerCase().startsWith(first))   // no query yet: people with the same first name
      .sort((a, b) => size(b) - size(a))
      .slice(0, 8)
  }, [all, q, person])

  const merge = async (other: PersonRow) => {
    const me = all?.find(p => p.id === person.id)
    const keep = me && size(me) >= size(other) ? person.id : other.id
    const drop = keep === person.id ? other.id : person.id
    const plats = Array.from(new Set(other.handles.map(h => h.platform))).join(', ')
    if (!confirm(`Merge "${other.name}" (${other.handles.length} handles: ${plats}) and "${person.name}" into one person?\n\n` +
      'Every chat and handle of both counts as one person. You can split a handle off again in Identities.')) return
    setOpen(false)
    try {
      const r = await api.merge(keep, [drop], true)
      toast(`Merged ${other.name} and ${person.name}`)
      bump()
      onMerged?.(r.id)
    } catch (e) { toast(String((e as Error).message), 'err') }
  }

  return (
    <span className="handle-wrap" ref={ref}>
      <button className={className} onClick={() => setOpen(!open)}>Merge with…</button>
      {open && (
        <div className={'menu merge-menu' + (align === 'right' ? ' menu-right' : '')}>
          <div className="menu-title">Merge {person.name} with</div>
          <input autoFocus placeholder="Search people or handles…" value={q} onChange={e => setQ(e.target.value)} />
          {!all ? <div className="muted small pad-s">Loading…</div>
            : matches.length === 0 ? <div className="muted small pad-s">No one found</div>
            : matches.map(p => (
              <button key={p.id} onClick={() => merge(p)} title={p.handles.map(h => h.handle).join(' · ')}>
                <span className="merge-name">{p.name}{p.hidden ? <span className="muted small"> (hidden)</span> : null}</span>
                <span className="merge-meta">
                  {Array.from(new Set(p.handles.map(h => h.platform))).map(pl => <PlatformDot key={pl} p={pl} />)}
                  <span className="muted small">{fmt(size(p))}</span>
                </span>
              </button>
            ))}
        </div>
      )}
    </span>
  )
}

import * as echarts from 'echarts'
import { createContext, ReactNode, useContext, useEffect, useMemo, useRef, useState } from 'react'
import type { Filters } from './api'
import { Mode, PLATFORM_NAME, TOKENS, platformColor } from './theme'

// ------------------------------------------------------------------ app context
export interface AppCtx {
  mode: Mode
  setMode: (m: Mode) => void
  filters: Filters
  setFilters: (f: Filters) => void
  allPlatforms: string[]
  version: number          // bumped whenever data changes (imports, merges)
  bump: () => void
  go: (hash: string) => void
  toast: (msg: string, kind?: 'ok' | 'err') => void
}
export const Ctx = createContext<AppCtx>(null as unknown as AppCtx)
export const useApp = () => useContext(Ctx)

// ------------------------------------------------------------------ data hook
export function useData<T>(fn: () => Promise<T>, deps: unknown[]): { data: T | null; error: string | null; loading: boolean; reload: () => void } {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [n, setN] = useState(0)
  useEffect(() => {
    let alive = true
    setLoading(true)
    fn().then(d => { if (alive) { setData(d); setError(null) } })
      .catch(e => { if (alive) setError(String(e.message ?? e)) })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, n])
  return { data, error, loading, reload: () => setN(x => x + 1) }
}

// ------------------------------------------------------------------ chart
export function Chart({ option, height = 320, onClick, ariaLabel }: {
  option: echarts.EChartsCoreOption; height?: number | string
  onClick?: (p: echarts.ECElementEvent) => void; ariaLabel?: string
}) {
  const el = useRef<HTMLDivElement>(null)
  const inst = useRef<echarts.ECharts | null>(null)
  const clickRef = useRef(onClick)
  clickRef.current = onClick
  useEffect(() => {
    if (!el.current) return
    const c = echarts.init(el.current, undefined, { renderer: 'canvas' })
    inst.current = c
    c.on('click', p => clickRef.current?.(p))
    const ro = new ResizeObserver(() => c.resize())
    ro.observe(el.current)
    return () => { ro.disconnect(); c.dispose(); inst.current = null }
  }, [])
  useEffect(() => { inst.current?.setOption(option, true) }, [option])
  return <div ref={el} className="chart" role="img" aria-label={ariaLabel} style={{ height, cursor: onClick ? 'pointer' : undefined }} />
}

// ------------------------------------------------------------------ layout bits
export function Card({ title, subtitle, actions, children, className = '', pad = true }: {
  title?: ReactNode; subtitle?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; pad?: boolean
}) {
  return (
    <section className={'card ' + className}>
      {(title || actions) && (
        <header className="card-head">
          <div>
            {title && <h3>{title}</h3>}
            {subtitle && <p className="muted small">{subtitle}</p>}
          </div>
          {actions && <div className="card-actions">{actions}</div>}
        </header>
      )}
      <div className={pad ? 'card-body' : ''}>{children}</div>
    </section>
  )
}

export function Stat({ label, value, sub, onClick }: { label: string; value: ReactNode; sub?: ReactNode; onClick?: () => void }) {
  return (
    <div className={'stat' + (onClick ? ' clickable' : '')} onClick={onClick}>
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {sub && <div className="stat-sub">{sub}</div>}
    </div>
  )
}

export function Segmented<T extends string>({ value, options, onChange, label }: {
  value: T; options: { value: T; label: string }[]; onChange: (v: T) => void; label?: string
}) {
  return (
    <div className="segmented" role="radiogroup" aria-label={label}>
      {options.map(o => (
        <button key={o.value} role="radio" aria-checked={o.value === value}
          className={o.value === value ? 'on' : ''} onClick={() => onChange(o.value)}>{o.label}</button>
      ))}
    </div>
  )
}

export function PlatformDot({ p, size = 8 }: { p: string; size?: number }) {
  const { mode } = useApp()
  return <span className="pdot" style={{ width: size, height: size, background: platformColor(p, mode) }} />
}

export function PlatformBadge({ p }: { p: string }) {
  return <span className="pbadge"><PlatformDot p={p} />{PLATFORM_NAME[p] ?? p}</span>
}

export function Loading({ h = 200 }: { h?: number }) {
  return <div className="loading" style={{ height: h }}><span className="spinner" /></div>
}

export function ErrorBox({ msg }: { msg: string }) {
  return <div className="callout err">⚠ {msg}</div>
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>
}

// ------------------------------------------------------------------ filter bar
const PRESETS: { label: string; start: (now: Date) => string }[] = [
  { label: 'All time', start: () => '' },
  { label: '1 year', start: n => iso(new Date(n.getFullYear() - 1, n.getMonth(), n.getDate())) },
  { label: '3 years', start: n => iso(new Date(n.getFullYear() - 3, n.getMonth(), n.getDate())) },
  { label: '5 years', start: n => iso(new Date(n.getFullYear() - 5, n.getMonth(), n.getDate())) },
]
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

export function FilterBar({ lastDay, extra }: { lastDay?: string | null; extra?: ReactNode }) {
  const { filters, setFilters, allPlatforms } = useApp()
  const anchor = lastDay ? new Date(lastDay + 'T00:00:00') : new Date()
  const toggle = (p: string) => {
    const cur = filters.platforms.length ? filters.platforms : allPlatforms
    let next = cur.includes(p) ? cur.filter(x => x !== p) : [...cur, p]
    if (next.length === allPlatforms.length || next.length === 0) next = []
    setFilters({ ...filters, platforms: next })
  }
  const active = (p: string) => !filters.platforms.length || filters.platforms.includes(p)
  return (
    <div className="filterbar">
      <div className="chips" aria-label="Platforms">
        {allPlatforms.map(p => (
          <button key={p} className={'chip' + (active(p) ? ' on' : '')} onClick={() => toggle(p)} aria-pressed={active(p)}>
            <PlatformDot p={p} />{PLATFORM_NAME[p] ?? p}
          </button>
        ))}
      </div>
      <div className="daterange">
        <Segmented label="Date range" value={PRESETS.find(pr => pr.start(anchor) === filters.start && !filters.end)?.label ?? 'custom'}
          options={[...PRESETS.map(p => ({ value: p.label, label: p.label }))]}
          onChange={v => setFilters({ ...filters, start: PRESETS.find(p => p.label === v)!.start(anchor), end: '' })} />
        <input type="date" value={filters.start} onChange={e => setFilters({ ...filters, start: e.target.value })} aria-label="Start date" />
        <span className="muted">→</span>
        <input type="date" value={filters.end} onChange={e => setFilters({ ...filters, end: e.target.value })} aria-label="End date" />
      </div>
      {extra}
    </div>
  )
}

// ------------------------------------------------------------------ searchable picker
export interface PickItem { key: string; label: string; sub?: string; platforms?: string[]; count?: number; group: string }

export function Picker({ items, onPick, placeholder = 'Search…', exclude = [] }: {
  items: PickItem[]; onPick: (i: PickItem) => void; placeholder?: string; exclude?: string[]
}) {
  const [q, setQ] = useState('')
  const [open, setOpen] = useState(false)
  const [hi, setHi] = useState(0)
  const ref = useRef<HTMLDivElement>(null)
  const list = useMemo(() => {
    const ql = q.toLowerCase()
    return items.filter(i => !exclude.includes(i.key) && (!ql || i.label.toLowerCase().includes(ql))).slice(0, 60)
  }, [q, items, exclude])
  useEffect(() => {
    const h = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('mousedown', h)
    return () => document.removeEventListener('mousedown', h)
  }, [])
  const pick = (i: PickItem) => { onPick(i); setQ(''); setHi(0) }
  return (
    <div className="picker" ref={ref}>
      <input value={q} placeholder={placeholder} onFocus={() => setOpen(true)}
        onChange={e => { setQ(e.target.value); setOpen(true); setHi(0) }}
        onKeyDown={e => {
          if (e.key === 'ArrowDown') { setHi(h => Math.min(h + 1, list.length - 1)); e.preventDefault() }
          if (e.key === 'ArrowUp') { setHi(h => Math.max(h - 1, 0)); e.preventDefault() }
          if (e.key === 'Enter' && list[hi]) pick(list[hi])
          if (e.key === 'Escape') setOpen(false)
        }} />
      {open && list.length > 0 && (
        <div className="picker-menu">
          {list.map((i, n) => (
            <button key={i.key} className={'picker-item' + (n === hi ? ' hi' : '')} onMouseEnter={() => setHi(n)} onClick={() => pick(i)}>
              <span className="picker-group">{i.group}</span>
              <span className="picker-label">{i.label}</span>
              <span className="picker-plats">{i.platforms?.map(p => <PlatformDot key={p} p={p} />)}</span>
              {i.count !== undefined && <span className="muted small num">{i.count.toLocaleString()}</span>}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

// ------------------------------------------------------------------ heatmaps
const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

export function punchcardOption(grid: number[][], mode: Mode) {
  const t = TOKENS[mode]
  const data: [number, number, number][] = []
  let max = 1
  grid.forEach((row, d) => row.forEach((v, h) => { data.push([h, d, v]); max = Math.max(max, v) }))
  return {
    backgroundColor: 'transparent',
    textStyle: { fontFamily: 'system-ui, sans-serif', color: t.ink2 },
    tooltip: {
      backgroundColor: mode === 'dark' ? '#242424' : '#fff', borderColor: t.grid, textStyle: { color: t.ink },
      formatter: (p: { value: [number, number, number] }) =>
        `<b>${DAYS[p.value[1]]} ${String(p.value[0]).padStart(2, '0')}:00–${String(p.value[0] + 1).padStart(2, '0')}:00</b><br/>${p.value[2].toLocaleString()} messages`,
    },
    grid: { left: 44, right: 16, top: 8, bottom: 56 },
    xAxis: { type: 'category', data: Array.from({ length: 24 }, (_, i) => String(i).padStart(2, '0')), splitArea: { show: false },
      axisLine: { show: false }, axisTick: { show: false }, axisLabel: { color: t.ink2, fontSize: 10, interval: 2 } },
    yAxis: { type: 'category', data: DAYS, inverse: true, axisLine: { show: false }, axisTick: { show: false }, axisLabel: { color: t.ink2, fontSize: 11 } },
    visualMap: { min: 0, max, calculable: false, orient: 'horizontal', left: 'center', bottom: 0, itemHeight: 140, itemWidth: 10,
      inRange: { color: t.seq }, textStyle: { color: t.ink2, fontSize: 10 }, text: ['more', 'fewer'] },
    series: [{ type: 'heatmap', data, itemStyle: { borderColor: t.surface, borderWidth: 2, borderRadius: 3 },
      emphasis: { itemStyle: { borderColor: t.ink, borderWidth: 1 } } }],
  }
}

export function calendarOption(days: [string, number][], year: string, mode: Mode) {
  const t = TOKENS[mode]
  const inYear = days.filter(d => d[0].startsWith(year))
  const max = Math.max(1, ...inYear.map(d => d[1]))
  return {
    backgroundColor: 'transparent',
    tooltip: {
      backgroundColor: mode === 'dark' ? '#242424' : '#fff', borderColor: t.grid, textStyle: { color: t.ink },
      formatter: (p: { value: [string, number] }) => `<b>${new Date(p.value[0] + 'T00:00:00').toDateString()}</b><br/>${p.value[1].toLocaleString()} messages`,
    },
    visualMap: { min: 0, max, show: true, orient: 'horizontal', right: 8, bottom: 0, itemHeight: 120, itemWidth: 10,
      inRange: { color: t.seq.slice(1) }, outOfRange: { color: t.seq[0] }, textStyle: { color: t.ink2, fontSize: 10 }, text: ['more', 'fewer'] },
    calendar: {
      range: year, top: 24, left: 36, right: 12, bottom: 36, cellSize: ['auto', 14],
      itemStyle: { color: t.seq[0], borderColor: t.surface, borderWidth: 3 },
      splitLine: { show: false },
      dayLabel: { color: t.ink2, fontSize: 10, firstDay: 1, nameMap: ['S', 'M', 'T', 'W', 'T', 'F', 'S'] },
      monthLabel: { color: t.ink2, fontSize: 10 }, yearLabel: { show: false },
    },
    series: [{ type: 'heatmap', coordinateSystem: 'calendar', data: inYear.filter(d => d[1] > 0) }],
  }
}

export function useYears(days: [string, number][] | undefined) {
  return useMemo(() => Array.from(new Set((days ?? []).map(d => d[0].slice(0, 4)))).sort(), [days])
}

/** The calendar year with the most messages (a better default than the latest, often sparse, year). */
export function busiestYear(days: [string, number][] | undefined): string {
  const tot: Record<string, number> = {}
  for (const [d, n] of days ?? []) tot[d.slice(0, 4)] = (tot[d.slice(0, 4)] ?? 0) + n
  return Object.entries(tot).sort((a, b) => b[1] - a[1])[0]?.[0] ?? ''
}

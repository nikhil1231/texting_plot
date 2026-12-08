import { useEffect, useMemo, useState } from 'react'
import { api } from '../api'
import { Card, Chart, ErrorBox, FilterBar, Loading, PickItem, Picker, Segmented, useApp, useData } from '../components'
import { PLATFORM_NAME, TOKENS, axisStyle, baseOption, compact, fmt, fmtDate } from '../theme'

interface Sel { key: string; label: string; slot: number }
type Bucket = 'day' | 'week' | 'month' | 'year'
type Display = 'lines' | 'stacked' | 'share'

const MAX = 8

function smooth(values: number[], window: number, kind: 'mean' | 'gauss'): number[] {
  if (window <= 1) return values
  const n = values.length
  const out = new Array(n).fill(0)
  if (kind === 'mean') {
    const half = Math.floor(window / 2)
    for (let i = 0; i < n; i++) {
      let s = 0, c = 0
      for (let j = Math.max(0, i - half); j <= Math.min(n - 1, i + half); j++) { s += values[j]; c++ }
      out[i] = s / c
    }
    return out
  }
  const sigma = window / 3
  const r = Math.ceil(sigma * 3)
  const k = Array.from({ length: 2 * r + 1 }, (_, i) => Math.exp(-((i - r) ** 2) / (2 * sigma * sigma)))
  for (let i = 0; i < n; i++) {
    let s = 0, w = 0
    for (let j = -r; j <= r; j++) {
      const idx = i + j
      if (idx < 0 || idx >= n) continue
      s += values[idx] * k[j + r]; w += k[j + r]
    }
    out[i] = s / w
  }
  return out
}

const load = <T,>(k: string, d: T): T => { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : d } catch { return d } }

export default function Explore() {
  const { filters, version, mode, toast } = useApp()
  const t = TOKENS[mode]
  const [sel, setSelState] = useState<Sel[]>(() => load('tp-explore-sel', []))
  const [bucket, setBucket] = useState<Bucket>(() => load('tp-explore-bucket', 'week'))
  const [win, setWin] = useState<number>(() => load('tp-explore-win', 4))
  const [kernel, setKernel] = useState<'mean' | 'gauss'>('gauss')
  const [metric, setMetric] = useState<'messages' | 'chars'>('messages')
  const [direction, setDirection] = useState<'all' | 'sent' | 'received'>('all')
  const [display, setDisplay] = useState<Display>('lines')
  const [log, setLog] = useState(false)
  const [table, setTable] = useState(false)

  const setSel = (s: Sel[]) => { setSelState(s); localStorage.setItem('tp-explore-sel', JSON.stringify(s)) }
  useEffect(() => { localStorage.setItem('tp-explore-bucket', JSON.stringify(bucket)); localStorage.setItem('tp-explore-win', JSON.stringify(win)) }, [bucket, win])

  const ents = useData(() => api.entities(), [version])
  const items: PickItem[] = useMemo(() => {
    if (!ents.data) return []
    const plats = Array.from(new Set(ents.data.people.flatMap(p => p.platforms)))
    return [
      { key: 'all', label: 'Everything', group: 'Total' },
      { key: 'dms', label: 'All 1:1 chats', group: 'Total' },
      { key: 'groups', label: 'All group chats', group: 'Total' },
      ...plats.map(p => ({ key: 'platform:' + p, label: PLATFORM_NAME[p] ?? p, group: 'Platform', platforms: [p] })),
      ...ents.data.people.filter(p => !p.hidden).map(p => ({ key: 'person:' + p.id, label: p.name, group: 'Person', platforms: p.platforms, count: p.messages })),
      ...ents.data.groups.map(g => ({ key: 'conv:' + g.id, label: g.name, group: 'Group', platforms: [g.platform], count: g.messages })),
    ]
  }, [ents.data])

  // first visit: seed with the top five people
  useEffect(() => {
    if (sel.length === 0 && ents.data && ents.data.people.length && !localStorage.getItem('tp-explore-sel')) {
      setSel(ents.data.people.filter(p => !p.hidden).slice(0, 5).map((p, i) => ({ key: 'person:' + p.id, label: p.name, slot: i })))
    }
  }, [ents.data]) // eslint-disable-line react-hooks/exhaustive-deps

  const add = (i: PickItem) => {
    if (sel.length >= MAX) { toast(`Up to ${MAX} series at once — remove one first`, 'err'); return }
    const used = new Set(sel.map(s => s.slot))
    const slot = [...Array(MAX).keys()].find(k => !used.has(k))!
    setSel([...sel, { key: i.key, label: i.label, slot }])
  }

  const keys = sel.map(s => s.key)
  const ts = useData(() => keys.length ? api.timeseries(keys, filters, { bucket, metric, direction }) : Promise.resolve(null),
    [keys.join(','), filters, bucket, metric, direction, version])

  const processed = useMemo(() => {
    if (!ts.data) return null
    const sm = ts.data.series.map(s => smooth(s.values, win, kernel))
    if (display === 'share') {
      const totals = ts.data.buckets.map((_, i) => sm.reduce((a, s) => a + s[i], 0))
      return sm.map(s => s.map((v, i) => (totals[i] ? (v / totals[i]) * 100 : 0)))
    }
    return sm
  }, [ts.data, win, kernel, display])

  const option = useMemo(() => {
    if (!ts.data || !processed) return null
    const bySlot = Object.fromEntries(sel.map(s => [s.key, s.slot]))
    const fewSeries = sel.length <= 4
    const isLog = log && display === 'lines'
    const unit = display === 'share' ? '%' : metric === 'chars' ? 'characters' : 'messages'
    return {
      ...baseOption(mode),
      legend: { top: 0, left: 0, icon: 'roundRect', itemWidth: 10, itemHeight: 10, textStyle: { color: t.ink2 } },
      grid: { left: 56, right: fewSeries && display === 'lines' ? 120 : 24, top: 40, bottom: 64 },
      tooltip: {
        ...baseOption(mode).tooltip, trigger: 'axis', order: 'valueDesc', axisPointer: { type: 'line', lineStyle: { color: t.axis } },
        valueFormatter: (v: number) => display === 'share' ? v.toFixed(1) + '%' : (v < 10 ? v.toFixed(1) : fmt(Math.round(v))) + ' ' + unit,
      },
      xAxis: {
        type: 'category', data: ts.data.buckets, boundaryGap: false, ...axisStyle(mode), splitLine: { show: false },
        axisLabel: { ...axisStyle(mode).axisLabel, formatter: (v: string) => bucket === 'year' ? v.slice(0, 4) : bucket === 'month' ? fmtDate(v, { year: 'numeric', month: 'short' }) : fmtDate(v) },
      },
      yAxis: {
        type: isLog ? 'log' : 'value', min: isLog ? 0.1 : 0, max: display === 'share' ? 100 : undefined,
        ...axisStyle(mode), axisLine: { show: false },
        axisLabel: { ...axisStyle(mode).axisLabel, formatter: (v: number) => display === 'share' ? v + '%' : compact(v) },
      },
      dataZoom: [{ type: 'slider', height: 18, bottom: 12, borderColor: 'transparent', backgroundColor: t.grid,
        fillerColor: 'rgba(51,140,237,0.15)', dataBackground: { lineStyle: { color: t.axis }, areaStyle: { color: t.grid } }, textStyle: { color: t.ink2 } }],
      series: ts.data.series.map((s, i) => {
        const color = t.series[bySlot[s.key] ?? i]
        const stacked = display !== 'lines'
        return {
          name: s.label, type: 'line', data: processed[i].map(v => (isLog && v <= 0 ? null : +v.toFixed(3))),
          showSymbol: false, symbolSize: 8, smooth: win > 1 ? 0.3 : false, color,
          lineStyle: { width: stacked ? 1.5 : 2, color: stacked ? t.surface : color },
          stack: stacked ? 'x' : undefined,
          areaStyle: stacked ? { color, opacity: 0.92 } : undefined,
          emphasis: { focus: 'series' },
          endLabel: fewSeries && display === 'lines' ? { show: true, color: t.ink, fontSize: 11, formatter: '{a}', width: 110, overflow: 'truncate' } : undefined,
          connectNulls: false,
        }
      }),
    }
  }, [ts.data, processed, sel, mode, t, bucket, display, log, metric, win])

  return (
    <div className="page">
      <div className="page-head"><div><h1>Timeline</h1><p className="muted">Compare people, groups and platforms over time.</p></div></div>
      <FilterBar />
      <Card>
        <div className="explore-controls">
          <div className="sel-row">
            {sel.map(s => (
              <span key={s.key} className="sel-chip">
                <span className="swatch" style={{ background: t.series[s.slot] }} />{s.label}
                <button aria-label={'Remove ' + s.label} onClick={() => setSel(sel.filter(x => x.key !== s.key))}>×</button>
              </span>
            ))}
            {sel.length < MAX && <Picker items={items} onPick={add} exclude={keys} placeholder={sel.length ? '+ Add person, group or platform' : 'Search people, groups, platforms…'} />}
            {sel.length > 0 && <button className="ghost small" onClick={() => setSel([])}>Clear</button>}
          </div>
          <div className="ctrl-row">
            <label>Bucket <Segmented label="Bucket" value={bucket} onChange={b => setBucket(b)} options={[{ value: 'day', label: 'Day' }, { value: 'week', label: 'Week' }, { value: 'month', label: 'Month' }, { value: 'year', label: 'Year' }]} /></label>
            <label>Smoothing
              <input type="range" min={1} max={bucket === 'day' ? 90 : bucket === 'week' ? 26 : 12} value={win} onChange={e => setWin(+e.target.value)} />
              <span className="num small">{win <= 1 ? 'off' : `${win} ${bucket}s`}</span>
              <select value={kernel} onChange={e => setKernel(e.target.value as 'mean' | 'gauss')} aria-label="Smoothing kernel"><option value="gauss">Gaussian</option><option value="mean">Moving avg</option></select>
            </label>
            <label>Show <Segmented label="Display" value={display} onChange={setDisplay} options={[{ value: 'lines', label: 'Lines' }, { value: 'stacked', label: 'Stacked' }, { value: 'share', label: 'Share %' }]} /></label>
            <label>Count <Segmented label="Metric" value={metric} onChange={setMetric} options={[{ value: 'messages', label: 'Messages' }, { value: 'chars', label: 'Characters' }]} /></label>
            <label>Direction <Segmented label="Direction" value={direction} onChange={setDirection} options={[{ value: 'all', label: 'Both' }, { value: 'sent', label: 'Sent' }, { value: 'received', label: 'Received' }]} /></label>
            <label className={display !== 'lines' ? 'disabled' : ''}><input type="checkbox" checked={log} disabled={display !== 'lines'} onChange={e => setLog(e.target.checked)} /> Log scale</label>
            <label><input type="checkbox" checked={table} onChange={e => setTable(e.target.checked)} /> Table</label>
          </div>
        </div>
        {ts.error && <ErrorBox msg={ts.error} />}
        {!sel.length ? <div className="empty">Pick something to plot.</div> :
          option ? <Chart option={option} height={460} ariaLabel="Line chart comparing selected series over time" /> : <Loading h={460} />}
        {table && ts.data && processed && (
          <div className="table-scroll">
            <table className="table compact">
              <thead><tr><th>Period</th>{ts.data.series.map(s => <th key={s.key} className="num">{s.label}</th>)}</tr></thead>
              <tbody>{ts.data.buckets.map((b, i) => (
                <tr key={b}><td>{b}</td>{processed.map((p, j) => <td key={j} className="num">{display === 'share' ? p[i].toFixed(1) + '%' : p[i] < 10 ? p[i].toFixed(1) : fmt(Math.round(p[i]))}</td>)}</tr>
              )).reverse()}</tbody>
            </table>
          </div>
        )}
      </Card>
      {ts.data && (
        <div className="stats">
          {ts.data.series.map(s => {
            const sl = sel.find(x => x.key === s.key)
            return <div key={s.key} className="stat"><div className="stat-label"><span className="swatch" style={{ background: t.series[sl?.slot ?? 0] }} />{s.label}</div>
              <div className="stat-value">{compact(s.total)}</div><div className="stat-sub">{metric === 'chars' ? 'characters' : 'messages'} in range</div></div>
          })}
        </div>
      )}
    </div>
  )
}

import { useEffect, useMemo, useState } from 'react'
import { api } from '../api'
import { Card, Chart, ErrorBox, FilterBar, Loading, PlatformDot, Segmented, Stat, busiestYear, calendarOption, punchcardOption, useApp, useData, useYears } from '../components'
import { PLATFORM_NAME, TOKENS, axisStyle, baseOption, compact, fmt, fmtDate, platformColor, platformOrder } from '../theme'

export default function Overview() {
  const { filters, version, mode, go } = useApp()
  const [bucket, setBucket] = useState<'week' | 'month' | 'year'>('month')
  const sum = useData(() => api.summary(filters), [filters, version])
  const ts = useData(() => api.timeseries(['platforms'], filters, { bucket }), [filters, version, bucket])
  const heat = useData(() => api.heatmap('all', filters), [filters, version])
  const cal = useData(() => api.calendar('all', filters), [filters.platforms, version])
  const years = useYears(cal.data?.days)
  const [year, setYear] = useState('')
  useEffect(() => { if (years.length && !years.includes(year)) setYear(busiestYear(cal.data?.days)) }, [years, year, cal.data])

  const t = TOKENS[mode]
  const areaOpt = useMemo(() => {
    if (!ts.data) return null
    const series = [...ts.data.series].sort((a, b) => platformOrder(a.key.slice(9), b.key.slice(9)))
    return {
      ...baseOption(mode),
      legend: { top: 0, left: 0, icon: 'roundRect', itemWidth: 10, itemHeight: 10, textStyle: { color: t.ink2 } },
      grid: { left: 48, right: 16, top: 36, bottom: 56 },
      tooltip: { ...baseOption(mode).tooltip, trigger: 'axis', axisPointer: { type: 'line', lineStyle: { color: t.axis } },
        valueFormatter: (v: number) => fmt(v) },
      xAxis: { type: 'category', data: ts.data.buckets, boundaryGap: false, ...axisStyle(mode), splitLine: { show: false },
        axisLabel: { ...axisStyle(mode).axisLabel, formatter: (v: string) => bucket === 'year' ? v.slice(0, 4) : fmtDate(v, { year: 'numeric', month: 'short' }) } },
      yAxis: { type: 'value', ...axisStyle(mode), axisLine: { show: false }, axisLabel: { ...axisStyle(mode).axisLabel, formatter: compact } },
      dataZoom: [{ type: 'slider', height: 18, bottom: 8, borderColor: 'transparent', backgroundColor: t.grid,
        fillerColor: 'rgba(51,140,237,0.15)', dataBackground: { lineStyle: { color: t.axis }, areaStyle: { color: t.grid } }, textStyle: { color: t.ink2 } }],
      series: series.map(s => {
        const p = s.key.slice(9)
        return {
          name: PLATFORM_NAME[p] ?? p, type: 'line', stack: 'all', data: s.values, showSymbol: false, smooth: 0.25,
          lineStyle: { width: 1.5, color: t.surface }, color: platformColor(p, mode),
          areaStyle: { color: platformColor(p, mode), opacity: 0.9 }, emphasis: { focus: 'series' },
        }
      }),
    }
  }, [ts.data, mode, bucket, t])

  const topOpt = useMemo(() => {
    const top = sum.data?.top_people.slice(0, 12) ?? []
    return {
      ...baseOption(mode),
      grid: { left: 8, right: 56, top: 4, bottom: 4, containLabel: true },
      tooltip: { ...baseOption(mode).tooltip, trigger: 'item',
        formatter: (p: { dataIndex: number }) => { const r = top[p.dataIndex]; return `<b>${r.name}</b><br/>${fmt(r.messages)} messages<br/><span style="opacity:.7">${fmt(r.sent)} sent · ${fmt(r.received)} received</span>` } },
      xAxis: { type: 'value', show: false },
      yAxis: { type: 'category', inverse: true, data: top.map(r => r.name), axisLine: { show: false }, axisTick: { show: false },
        axisLabel: { color: t.ink, fontSize: 12, width: 130, overflow: 'truncate' } },
      series: [{ type: 'bar', data: top.map(r => r.messages), barWidth: 14, color: t.series[0], itemStyle: { borderRadius: [0, 4, 4, 0] },
        label: { show: true, position: 'right', color: t.ink2, fontSize: 11, formatter: (p: { value: number }) => compact(p.value) } }],
    }
  }, [sum.data, mode, t])

  const heatOpt = useMemo(() => heat.data ? punchcardOption(heat.data.grid, mode) : null, [heat.data, mode])
  const calOpt = useMemo(() => cal.data && year ? calendarOption(cal.data.days, year, mode) : null, [cal.data, year, mode])

  if (sum.error) return <ErrorBox msg={sum.error} />
  const s = sum.data
  const pctSent = s && s.messages ? Math.round((s.sent / s.messages) * 100) : 0
  const years_ = s?.first && s?.last ? (new Date(s.last).getTime() - new Date(s.first).getTime()) / 3.15e10 : 0

  return (
    <div className="page">
      <div className="page-head">
        <div><h1>Overview</h1><p className="muted">{s ? `${fmtDate(s.first)} – ${fmtDate(s.last)}` : ' '}</p></div>
      </div>
      <FilterBar lastDay={s?.last} />
      {s && s.unresolved_dms.conversations > 0 && (
        <div className="callout warn">
          {s.unresolved_dms.conversations} one-to-one chats ({fmt(s.unresolved_dms.messages)} messages) don't know which side is you, so they aren't attributed to a person.{' '}
          <a href="#/identities">Fix in Identities →</a>
        </div>
      )}
      <div className="stats">
        {s ? <>
          <Stat label="Messages" value={compact(s.messages)} sub={`${fmt(Math.round(s.messages / Math.max(1, s.active_days)))} per active day`} />
          <Stat label="People" value={fmt(s.people)} sub={`${fmt(s.groups)} group chats`} onClick={() => go('people')} />
          <Stat label="You sent" value={`${pctSent}%`} sub={`${compact(s.sent)} sent · ${compact(s.received)} received`} />
          <Stat label="Span" value={`${years_.toFixed(1)} yrs`} sub={`${fmt(s.active_days)} active days`} />
          <Stat label="Busiest day" value={s.busiest_day ? compact(s.busiest_day.messages) : '—'} sub={s.busiest_day ? fmtDate(s.busiest_day.day) : ''} />
        </> : <Loading h={88} />}
      </div>
      <Card title="Activity by platform" subtitle="Messages per period, stacked. Drag the slider handles to zoom."
        actions={<Segmented label="Bucket" value={bucket} onChange={setBucket} options={[{ value: 'week', label: 'Week' }, { value: 'month', label: 'Month' }, { value: 'year', label: 'Year' }]} />}>
        {areaOpt ? <Chart option={areaOpt} height={340} ariaLabel="Stacked area chart of messages per period by platform" /> : <Loading h={340} />}
      </Card>
      <div className="grid2">
        <Card title="Top people" subtitle="1:1 messages, all platforms combined. Click a bar to open.">
          {s ? <Chart option={topOpt} height={Math.max(160, Math.min(12, s.top_people.length) * 26)} ariaLabel="Bar chart of top people"
            onClick={p => go('people/' + s.top_people[p.dataIndex].id)} /> : <Loading />}
        </Card>
        <Card title="When you text" subtitle="Messages by weekday and hour (local time)">
          {heatOpt ? <Chart option={heatOpt} height={280} ariaLabel="Heatmap of messages by weekday and hour" /> : <Loading />}
        </Card>
      </div>
      <Card title="Daily calendar" actions={
        <select value={year} onChange={e => setYear(e.target.value)} aria-label="Year">{years.map(y => <option key={y}>{y}</option>)}</select>}>
        {calOpt ? <Chart option={calOpt} height={190} ariaLabel={`Calendar heatmap of ${year}`} /> : <Loading h={190} />}
      </Card>
      {s && (
        <Card title="Platforms" pad={false}>
          <table className="table">
            <thead><tr><th>Platform</th><th className="num">Messages</th><th className="num">Chats</th><th>From</th><th>To</th><th style={{ width: '30%' }}></th></tr></thead>
            <tbody>
              {[...s.platforms].sort((a, b) => b.messages - a.messages).map(p => (
                <tr key={p.platform}>
                  <td><PlatformDot p={p.platform} /> {PLATFORM_NAME[p.platform] ?? p.platform}</td>
                  <td className="num">{fmt(p.messages)}</td><td className="num">{fmt(p.conversations)}</td>
                  <td>{fmtDate(p.first)}</td><td>{fmtDate(p.last)}</td>
                  <td><div className="minibar"><span style={{ width: `${(p.messages / s.messages) * 100}%`, background: platformColor(p.platform, mode) }} /></div></td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  )
}

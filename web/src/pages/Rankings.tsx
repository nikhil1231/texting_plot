import { useMemo, useState } from 'react'
import { api } from '../api'
import { Card, Chart, FilterBar, Loading, Segmented, useApp, useData } from '../components'
import { TOKENS, baseOption, fmt } from '../theme'

export default function Rankings() {
  const { filters, version, mode, go } = useApp()
  const t = TOKENS[mode]
  const [top, setTop] = useState<'5' | '10' | '15'>('10')
  const [hover, setHover] = useState<number | null>(null)
  const r = useData(() => api.ranking('year', Number(top), filters), [filters.platforms, top, version])

  const names = useMemo(() => Object.fromEntries((r.data?.people ?? []).map(p => [p.id, p.name])), [r.data])

  const option = useMemo(() => {
    if (!r.data) return null
    const { periods, ranks } = r.data
    const years = periods.map(p => p.slice(0, 4))
    const ids = r.data.people.map(p => p.id)
    return {
      ...baseOption(mode),
      grid: { left: 36, right: 150, top: 16, bottom: 28 },
      tooltip: {
        ...baseOption(mode).tooltip, trigger: 'item',
        formatter: (p: { seriesName: string; dataIndex: number; data: [number, number, number] | null }) =>
          p.data ? `<b>${p.seriesName}</b><br/>${years[p.data[0]]}: #${p.data[1]} · ${fmt(p.data[2])} messages` : '',
      },
      xAxis: { type: 'category', data: years, boundaryGap: false, axisLine: { show: false }, axisTick: { show: false },
        axisLabel: { color: t.ink2 }, splitLine: { show: true, lineStyle: { color: t.grid } } },
      yAxis: { type: 'value', inverse: true, min: 1, max: Number(top), interval: 1, axisLine: { show: false },
        axisLabel: { color: t.ink2, formatter: '#{value}' }, splitLine: { show: false } },
      series: ids.map(id => {
        const pts = periods.map((p, i) => {
          const hit = ranks[p].find(x => x.id === id)
          return hit ? [i, hit.rank, hit.messages] : null
        })
        const lastIdx = periods.length - 1
        const on = hover === id
        return {
          name: names[id], type: 'line', data: pts, connectNulls: false, symbolSize: on ? 10 : 7, symbol: 'circle',
          color: on ? t.series[0] : t.other, z: on ? 10 : 2,
          lineStyle: { width: on ? 3 : 1.5, color: on ? t.series[0] : t.other, opacity: hover && !on ? 0.35 : 1 },
          itemStyle: { borderColor: t.surface, borderWidth: 2, opacity: hover && !on ? 0.35 : 1 },
          label: { show: true, position: 'right', distance: 8, color: on ? t.ink : t.ink2, fontSize: 11,
            formatter: (p: { dataIndex: number }) => (p.dataIndex === lastIdx || (on && pts[p.dataIndex]) ? names[id] : '') },
          emphasis: { focus: 'series', lineStyle: { width: 3, color: t.series[0] }, itemStyle: { color: t.series[0] } },
        }
      }),
    }
  }, [r.data, mode, t, top, hover, names])

  return (
    <div className="page">
      <div className="page-head"><div><h1>Rankings</h1><p className="muted">Who you talked to most, year by year (1:1 chats, all platforms).</p></div>
        <Segmented label="Top" value={top} onChange={setTop} options={[{ value: '5', label: 'Top 5' }, { value: '10', label: 'Top 10' }, { value: '15', label: 'Top 15' }]} /></div>
      <FilterBar />
      <Card title="Rank over time" subtitle="Hover a line or a name below to follow one person.">
        {option ? <Chart option={option} height={Math.max(320, Number(top) * 34)} ariaLabel="Bump chart of yearly rank"
          onClick={p => { const id = r.data!.people[p.seriesIndex ?? 0]?.id; if (id) go('people/' + id) }} /> : <Loading h={360} />}
      </Card>
      {r.data && (
        <Card title="Leaderboard" pad={false}>
          <div className="table-scroll">
            <table className="table compact rank-table">
              <thead><tr><th>#</th>{r.data.periods.map(p => <th key={p}>{p.slice(0, 4)}</th>)}</tr></thead>
              <tbody>
                {Array.from({ length: Number(top) }, (_, i) => (
                  <tr key={i}><td className="muted">{i + 1}</td>
                    {r.data!.periods.map(p => {
                      const x = r.data!.ranks[p][i]
                      return <td key={p} className={x && x.id === hover ? 'hl' : ''} onMouseEnter={() => x && setHover(x.id)} onMouseLeave={() => setHover(null)}>
                        {x ? <a href={'#/people/' + x.id}>{names[x.id]}<span className="muted small"> {fmt(x.messages)}</span></a> : ''}
                      </td>
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  )
}

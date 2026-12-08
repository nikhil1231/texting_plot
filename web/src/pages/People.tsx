import { useEffect, useMemo, useState } from 'react'
import { api, Detail } from '../api'
import { Card, Chart, Empty, ErrorBox, FilterBar, Loading, PlatformBadge, PlatformDot, Segmented, Stat, busiestYear, calendarOption, punchcardOption, useApp, useData, useYears } from '../components'
import { MergeWith } from '../MergeWith'
import { PLATFORM_NAME, TOKENS, axisStyle, baseOption, compact, fmt, fmtDate, fmtMinutes, platformColor } from '../theme'

export default function People({ kind, id }: { kind: 'person' | 'group'; id: number | null }) {
  const { version, go } = useApp()
  const [q, setQ] = useState('')
  const [tab, setTab] = useState<'people' | 'groups'>(kind === 'group' ? 'groups' : 'people')
  const ents = useData(() => api.entities(), [version])

  useEffect(() => {
    if (id === null && ents.data?.people.length) go('people/' + ents.data.people.filter(p => !p.hidden)[0].id)
  }, [id, ents.data]) // eslint-disable-line react-hooks/exhaustive-deps

  const list = useMemo(() => {
    if (!ents.data) return []
    const ql = q.toLowerCase()
    const src = tab === 'people'
      ? ents.data.people.filter(p => !p.hidden).map(p => ({ id: p.id, name: p.name, messages: p.messages, platforms: p.platforms, href: 'people/' + p.id }))
      : ents.data.groups.map(g => ({ id: g.id, name: g.name, messages: g.messages, platforms: [g.platform], href: 'group/' + g.id }))
    return src.filter(e => !ql || e.name.toLowerCase().includes(ql))
  }, [ents.data, q, tab])
  const max = Math.max(1, ...list.map(l => l.messages))

  return (
    <div className="split">
      <div className="listpane">
        <Segmented label="List" value={tab} onChange={setTab} options={[{ value: 'people', label: `People${ents.data ? ' ' + ents.data.people.length : ''}` }, { value: 'groups', label: `Groups${ents.data ? ' ' + ents.data.groups.length : ''}` }]} />
        <input className="search" placeholder="Filter…" value={q} onChange={e => setQ(e.target.value)} />
        <div className="list">
          {list.slice(0, 400).map(e => {
            const active = (tab === 'people' ? kind === 'person' : kind === 'group') && e.id === id
            return (
              <a key={e.href} href={'#/' + e.href} className={'list-item' + (active ? ' active' : '')}>
                <div className="li-top"><span className="li-name">{e.name}</span><span className="num small muted">{compact(e.messages)}</span></div>
                <div className="li-bar"><span style={{ width: `${(e.messages / max) * 100}%` }} /></div>
                <div className="li-plats">{e.platforms.map(p => <PlatformDot key={p} p={p} size={6} />)}</div>
              </a>
            )
          })}
          {list.length > 400 && <div className="muted small pad">…{list.length - 400} more — refine the filter</div>}
        </div>
      </div>
      <div className="detailpane">
        {id !== null ? <DetailView kind={kind} id={id} /> : <Empty>Pick someone on the left.</Empty>}
      </div>
    </div>
  )
}

function DetailView({ kind, id }: { kind: 'person' | 'group'; id: number }) {
  const { filters, version, mode, go } = useApp()
  const t = TOKENS[mode]
  const spec = (kind === 'person' ? 'person:' : 'conv:') + id
  const [bucket, setBucket] = useState<'week' | 'month'>('month')
  const d = useData(() => (kind === 'person' ? api.person(id, filters) : api.group(id, filters)), [kind, id, filters, version])
  const sent = useData(() => api.timeseries([spec], filters, { bucket, direction: 'sent' }), [spec, filters, bucket, version])
  const recv = useData(() => api.timeseries([spec], filters, { bucket, direction: 'received' }), [spec, filters, bucket, version])
  const heat = useData(() => api.heatmap(spec, filters), [spec, filters, version])
  const cal = useData(() => api.calendar(spec, filters), [spec, filters.platforms, version])
  const years = useYears(cal.data?.days)
  const [year, setYear] = useState('')
  useEffect(() => { if (years.length && !years.includes(year)) setYear(busiestYear(cal.data?.days)) }, [years, year, cal.data])

  const lineOpt = useMemo(() => {
    if (!sent.data || !recv.data) return null
    // align both on the union of buckets
    const all = Array.from(new Set([...sent.data.buckets, ...recv.data.buckets])).sort()
    const m1 = Object.fromEntries(sent.data.buckets.map((b, i) => [b, sent.data!.series[0].values[i]]))
    const m2 = Object.fromEntries(recv.data.buckets.map((b, i) => [b, recv.data!.series[0].values[i]]))
    const them = kind === 'person' ? (d.data?.person?.name ?? 'Them') : 'Everyone else'
    return {
      ...baseOption(mode),
      legend: { top: 0, left: 0, icon: 'roundRect', itemWidth: 10, itemHeight: 10, textStyle: { color: t.ink2 } },
      grid: { left: 48, right: 16, top: 36, bottom: 30 },
      tooltip: { ...baseOption(mode).tooltip, trigger: 'axis', axisPointer: { type: 'line', lineStyle: { color: t.axis } }, valueFormatter: (v: number) => fmt(v) },
      xAxis: { type: 'category', data: all, boundaryGap: false, ...axisStyle(mode), splitLine: { show: false },
        axisLabel: { ...axisStyle(mode).axisLabel, formatter: (v: string) => fmtDate(v, { year: 'numeric', month: 'short' }) } },
      yAxis: { type: 'value', ...axisStyle(mode), axisLine: { show: false }, axisLabel: { ...axisStyle(mode).axisLabel, formatter: compact } },
      series: [
        { name: 'You', type: 'line', data: all.map(b => m1[b] ?? 0), showSymbol: false, symbolSize: 8, color: t.series[0], lineStyle: { width: 2 },
          emphasis: { focus: 'series' } },
        { name: them, type: 'line', data: all.map(b => m2[b] ?? 0), showSymbol: false, symbolSize: 8, color: t.series[1], lineStyle: { width: 2 },
          emphasis: { focus: 'series' } },
      ],
    }
  }, [sent.data, recv.data, mode, t, kind, d.data])

  const heatOpt = useMemo(() => heat.data ? punchcardOption(heat.data.grid, mode) : null, [heat.data, mode])
  const calOpt = useMemo(() => cal.data && year ? calendarOption(cal.data.days, year, mode) : null, [cal.data, year, mode])

  if (d.error) return <ErrorBox msg={d.error} />
  if (!d.data) return <Loading h={400} />
  const x = d.data
  const name = x.person?.name ?? x.conversation?.title ?? ''
  const sentPct = x.messages ? (x.sent / x.messages) * 100 : 0
  const init = (x.initiations.me ?? 0) + (x.initiations.them ?? 0)
  const youStart = init ? Math.round(((x.initiations.me ?? 0) / init) * 100) : 0
  const themLabel = kind === 'person' ? name.split(' ')[0] : 'Others'

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>{name}</h1>
          <div className="badges">
            {x.platforms.map(p => <PlatformBadge key={p.platform} p={p.platform} />)}
            {x.handles && <span className="muted small">{x.handles.map(h => h.handle).join(' · ')}</span>}
          </div>
        </div>
        {kind === 'person' && x.person && !x.person.is_me && (
          <div className="head-actions">
            <MergeWith person={x.person} className="btn" onMerged={nid => { if (nid !== id) go('people/' + nid) }} />
            <a className="btn" href="#/identities">Edit identities</a>
          </div>
        )}
        {kind === 'group' && <HideStrangers cid={id} />}
      </div>
      <FilterBar />
      {x.messages === 0 ? (kind === 'person' && x.groups?.length
        ? <Empty>No 1:1 chat with {themLabel} in this range. You share {x.groups.length} group {x.groups.length === 1 ? 'chat' : 'chats'}, below.</Empty>
        : <Empty>No messages in this range.</Empty>) : <>
        <div className="stats">
          <Stat label="Messages" value={compact(x.messages)} sub={`${fmtDate(x.first_ts)} – ${fmtDate(x.last_ts)}`} />
          <Stat label="Active days" value={fmt(x.active_days)} sub={`longest streak ${x.streak.days} days`} />
          <Stat label="Median reply" value={fmtMinutes(x.reply_minutes.me)} sub={`you · ${themLabel}: ${fmtMinutes(x.reply_minutes.them)}`} />
          <Stat label="You start" value={`${youStart}%`} sub={`of ${fmt(init)} conversations`} />
          <Stat label="Avg length" value={`${x.avg_len_sent}`} sub={`chars you · ${themLabel}: ${x.avg_len_received}`} />
        </div>
        <Card title="Who talks more">
          <div className="balance" role="img" aria-label={`You sent ${Math.round(sentPct)} percent`}>
            <span style={{ width: `${sentPct}%`, background: t.series[0] }} />
            <span style={{ width: `${100 - sentPct}%`, background: t.series[1] }} />
          </div>
          <div className="balance-legend">
            <span><span className="swatch" style={{ background: t.series[0] }} />You <b>{fmt(x.sent)}</b> ({Math.round(sentPct)}%)</span>
            <span><b>{fmt(x.received)}</b> ({Math.round(100 - sentPct)}%) {themLabel}<span className="swatch" style={{ background: t.series[1], marginLeft: 6 }} /></span>
          </div>
        </Card>
        <Card title="Over time" actions={<Segmented label="Bucket" value={bucket} onChange={setBucket} options={[{ value: 'week', label: 'Week' }, { value: 'month', label: 'Month' }]} />}>
          {lineOpt ? <Chart option={lineOpt} height={300} ariaLabel="Messages sent and received over time" /> : <Loading h={300} />}
        </Card>
        <div className="grid2">
          <Card title="When you talk">{heatOpt ? <Chart option={heatOpt} height={260} ariaLabel="Weekday by hour heatmap" /> : <Loading />}</Card>
          {x.members ? <Members d={x} /> : <PlatformsCard d={x} />}
        </div>
        <Card title="Calendar" actions={<select value={year} onChange={e => setYear(e.target.value)} aria-label="Year">{years.map(y => <option key={y}>{y}</option>)}</select>}>
          {calOpt ? <Chart option={calOpt} height={190} ariaLabel={`Calendar ${year}`} /> : <Loading h={190} />}
        </Card>
        <div className="grid2">
          <Words title="Your words" words={x.words.me} emoji={x.emoji.me} />
          <Words title={kind === 'person' ? `${themLabel}'s words` : "Everyone else's words"} words={x.words.them} emoji={x.emoji.them} />
        </div>
        <div className="grid2">
          {x.first_message && (
            <Card title="Where it started">
              <div className="quote">
                <div className="muted small">{fmtDate(x.first_message.ts, { year: 'numeric', month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit' })} · {PLATFORM_NAME[x.first_message.platform]} · {x.first_message.is_me ? 'you' : themLabel}</div>
                <blockquote>{x.first_message.text}</blockquote>
              </div>
              {x.busiest_day && <p className="muted small">Busiest day: <b>{fmtDate(x.busiest_day.day)}</b> with {fmt(x.busiest_day.messages)} messages. Longest streak: {x.streak.days} days{x.streak.start && ` (${fmtDate(x.streak.start)} – ${fmtDate(x.streak.end)})`}.</p>}
            </Card>
          )}
          <Card title="Conversations" pad={false}>
            <table className="table compact">
              <tbody>{x.conversations.slice(0, 12).map(c => (
                <tr key={c.id}><td><PlatformDot p={c.platform} /> {c.title}</td><td className="muted small">{c.is_group ? 'group' : '1:1'}</td><td className="num">{fmt(c.messages)}</td></tr>
              ))}</tbody>
            </table>
          </Card>
        </div>
      </>}
      {kind === 'person' && x.groups && x.groups.length > 0 && <GroupsCard d={x} name={themLabel} />}
    </div>
  )
}

function HideStrangers({ cid }: { cid: number }) {
  const { version, bump, toast } = useApp()
  const s = useData(() => api.groupStrangers(cid), [cid, version])
  if (!s.data) return null
  const vis = s.data.visible, hid = s.data.hidden
  const run = async (p: Promise<unknown>, msg: string) => {
    try { await p; toast(msg); bump() } catch (e) { toast(String((e as Error).message), 'err') }
  }
  const hide = () => {
    const names = vis.slice(0, 8).map(p => p.name).join(', ') + (vis.length > 8 ? ` and ${vis.length - 8} more` : '')
    const msg = [`Hide ${vis.length} ${vis.length === 1 ? 'person' : 'people'} from this group you have no 1:1 chat with?`, names,
      "They stay in this group's numbers but leave people lists, rankings and merge suggestions. " +
      'You can undo it here.'].join('\n\n')
    if (confirm(msg)) run(api.hideGroupStrangers(cid), `Hid ${vis.length} people`)
  }
  return (
    <div className="head-actions">
      {vis.length > 0
        ? <button className="btn" onClick={hide} title="People in this group you have never chatted with 1:1">Hide {vis.length} people you don't know</button>
        : <span className="muted small">{hid.length ? "Everyone you don't know here is hidden" : 'You have 1:1 chats with everyone here'}</span>}
      {hid.length > 0 && <button className="btn ghost small" onClick={() => run(api.unhideGroupStrangers(cid), `Unhid ${hid.length} people`)}>Unhide {hid.length}</button>}
    </div>
  )
}

function GroupsCard({ d, name }: { d: Detail; name: string }) {
  const g = d.groups ?? []
  const total = g.reduce((a, x) => a + x.sent, 0)
  return (
    <Card title="In group chats" subtitle={`${fmt(total)} messages from ${name} across ${g.length} shared ${g.length === 1 ? 'group' : 'groups'}`} pad={false}>
      <table className="table compact">
        <thead><tr><th>Group</th><th className="num">From {name}</th><th className="num">Whole group</th><th>Active</th></tr></thead>
        <tbody>{g.slice(0, 30).map(c => (
          <tr key={c.id}>
            <td><PlatformDot p={c.platform} /> <a href={'#/group/' + c.id}>{c.title}</a></td>
            <td className="num">{fmt(c.sent)}</td>
            <td className="num muted">{fmt(c.group_messages)}</td>
            <td className="muted small">{c.first_ts ? `${fmtDate(c.first_ts, { year: 'numeric', month: 'short' })} – ${fmtDate(c.last_ts!, { year: 'numeric', month: 'short' })}` : '—'}</td>
          </tr>
        ))}</tbody>
      </table>
    </Card>
  )
}

function PlatformsCard({ d }: { d: Detail }) {
  const { mode } = useApp()
  const max = Math.max(1, ...d.platforms.map(p => p.messages))
  return (
    <Card title="By platform">
      <div className="hbars">
        {d.platforms.map(p => (
          <div key={p.platform} className="hbar">
            <div className="hbar-label"><PlatformDot p={p.platform} />{PLATFORM_NAME[p.platform] ?? p.platform}</div>
            <div className="hbar-track"><span style={{ width: `${(p.messages / max) * 100}%`, background: platformColor(p.platform, mode) }} /></div>
            <div className="num small">{fmt(p.messages)}</div>
            <div className="muted small hbar-dates">{fmtDate(p.first, { year: 'numeric', month: 'short' })} – {fmtDate(p.last, { year: 'numeric', month: 'short' })}</div>
          </div>
        ))}
      </div>
    </Card>
  )
}

function Members({ d }: { d: Detail }) {
  const { mode } = useApp()
  const t = TOKENS[mode]
  const m = d.members ?? []
  const max = Math.max(1, ...m.map(x => x.messages))
  return (
    <Card title="Members" subtitle="Messages sent in this group">
      <div className="hbars scroll">
        {m.map(x => (
          <a key={x.id} className="hbar" href={x.is_me ? undefined : '#/people/' + x.id}>
            <div className="hbar-label">{x.is_me ? 'You' : x.name}</div>
            <div className="hbar-track"><span style={{ width: `${(x.messages / max) * 100}%`, background: x.is_me ? t.series[0] : t.other }} /></div>
            <div className="num small">{fmt(x.messages)}</div>
          </a>
        ))}
      </div>
    </Card>
  )
}

function Words({ title, words, emoji }: { title: string; words: [string, number][]; emoji: [string, number][] }) {
  const max = Math.max(1, ...words.map(w => w[1]))
  return (
    <Card title={title}>
      {words.length === 0 ? <p className="muted small">No text messages.</p> : (
        <div className="words">
          {words.map(([w, n]) => (
            <span key={w} className="word" style={{ fontSize: 12 + (n / max) * 10, opacity: 0.55 + (n / max) * 0.45 }} title={`${n.toLocaleString()}×`}>{w}</span>
          ))}
        </div>
      )}
      {emoji.length > 0 && <div className="emoji-row">{emoji.map(([e, n]) => <span key={e} title={`${n.toLocaleString()}×`}>{e}<sub>{compact(n)}</sub></span>)}</div>}
    </Card>
  )
}

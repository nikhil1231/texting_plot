import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, Filters } from './api'
import { Ctx, useData } from './components'
import DataDumps from './pages/DataDumps'
import Explore from './pages/Explore'
import Identities from './pages/Identities'
import Messages from './pages/Messages'
import Overview from './pages/Overview'
import People from './pages/People'
import Rankings from './pages/Rankings'
import Sources from './pages/Sources'
import { Mode, platformOrder } from './theme'

const NAV = [
  { id: 'overview', label: 'Overview', icon: 'M3 13h4v8H3zM10 8h4v13h-4zM17 3h4v18h-4z' },
  { id: 'explore', label: 'Timeline', icon: 'M3 17l5-6 4 3 6-8 3 3' },
  { id: 'messages', label: 'Messages', icon: 'M4 5h16v11H9l-5 4V5zM8 9h8M8 12h5' },
  { id: 'people', label: 'People', icon: 'M9 11a4 4 0 100-8 4 4 0 000 8zM2 21c0-4 3-6 7-6s7 2 7 6M17 11a3 3 0 100-6M18 15c2.5.4 4 2 4 5' },
  { id: 'rankings', label: 'Rankings', icon: 'M4 18l5-5 4 3 7-9M4 6h4M16 18h4' },
  { id: 'identities', label: 'Identities', icon: 'M8 7a3 3 0 106 0 3 3 0 00-6 0zM4 20c1-4 4-5 7-5s6 1 7 5M17 4l3 3-3 3M7 4L4 7l3 3' },
  { id: 'sources', label: 'Sources', icon: 'M12 3v12M7 10l5 5 5-5M4 17v3h16v-3' },
]

// Personal-data exports: their own section, apart from the message charts above
const DATA_NAV = [
  { id: 'facebook', label: 'Facebook', icon: 'M14 8h3V4h-3a4 4 0 00-4 4v2H7v4h3v7h4v-7h3l1-4h-4V8z' },
  { id: 'instagram', label: 'Instagram', icon: 'M7 3h10a4 4 0 014 4v10a4 4 0 01-4 4H7a4 4 0 01-4-4V7a4 4 0 014-4zM12 16a4 4 0 100-8 4 4 0 000 8zM17.5 6.5h.01' },
  { id: 'snapchat', label: 'Snapchat', icon: 'M12 3a6 6 0 00-6 6v2l-2 1 2 1c-1 2-2 3-3 3.5 1 1 2.5 1 3 1.5.5 1 1.5 2 3 1.5 1 0 1.5 1 3 1s2-1 3-1c1.5.5 2.5-.5 3-1.5.5-.5 2-.5 3-1.5-1-.5-2-1.5-3-3.5l2-1-2-1V9a6 6 0 00-6-6z' },
]

function parseHash() {
  const h = window.location.hash.replace(/^#\/?/, '')
  const [page, ...rest] = h.split('/')
  return { page: page || 'overview', arg: rest.join('/') }
}

export default function App() {
  const [route, setRoute] = useState(parseHash())
  const [mode, setModeState] = useState<Mode>(() => (localStorage.getItem('tp-mode') as Mode) ||
    (window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'))
  const [filters, setFiltersState] = useState<Filters>(() => {
    try { return { platforms: [], start: '', end: '', ...JSON.parse(localStorage.getItem('tp-filters') || '{}') } } catch { return { platforms: [], start: '', end: '' } }
  })
  const [version, setVersion] = useState(0)
  const [toasts, setToasts] = useState<{ id: number; msg: string; kind: string }[]>([])

  useEffect(() => {
    const h = () => setRoute(parseHash())
    window.addEventListener('hashchange', h)
    return () => window.removeEventListener('hashchange', h)
  }, [])
  useEffect(() => { document.documentElement.dataset.theme = mode; localStorage.setItem('tp-mode', mode) }, [mode])

  const setFilters = (f: Filters) => { setFiltersState(f); localStorage.setItem('tp-filters', JSON.stringify(f)) }
  const toast = useCallback((msg: string, kind: 'ok' | 'err' = 'ok') => {
    const id = Date.now() + Math.random()
    setToasts(t => [...t, { id, msg, kind }])
    setTimeout(() => setToasts(t => t.filter(x => x.id !== id)), 4200)
  }, [])

  const sources = useData(() => api.sources(), [version])
  const allPlatforms = useMemo(() => Array.from(new Set((sources.data ?? []).map(s => s.platform))).sort(platformOrder), [sources.data])
  const empty = sources.data !== null && sources.data.length === 0

  const ctx = {
    mode, setMode: setModeState, filters, setFilters, allPlatforms, version,
    bump: () => setVersion(v => v + 1),
    go: (h: string) => { window.location.hash = '#/' + h },
    toast,
  }

  let page = route.page
  if (empty && !['sources', 'identities', 'data'].includes(page)) page = 'welcome'

  return (
    <Ctx.Provider value={ctx}>
      <div className="shell">
        <aside className="sidebar">
          <div className="brand">
            <svg viewBox="0 0 32 32" width="28" height="28" aria-hidden><rect width="32" height="32" rx="8" fill="var(--accent)" /><path d="M7 22l6-7 5 4 7-9" stroke="white" strokeWidth="3" fill="none" strokeLinecap="round" strokeLinejoin="round" /></svg>
            <span>textplot</span>
          </div>
          <nav>
            {NAV.map(n => (
              <a key={n.id} href={'#/' + n.id} className={route.page === n.id || (route.page === 'group' && n.id === 'people') ? 'active' : ''}>
                <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden><path d={n.icon} fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" /></svg>
                {n.label}
              </a>
            ))}
          </nav>
          <nav aria-label="Personal data">
            <a className={'nav-section' + (route.page === 'data' && !route.arg ? ' active' : '')} href="#/data">Personal data</a>
            {DATA_NAV.map(n => (
              <a key={n.id} href={'#/data/' + n.id} className={route.page === 'data' && route.arg.split('/')[0] === n.id ? 'active' : ''}>
                <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden><path d={n.icon} fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" /></svg>
                {n.label}
              </a>
            ))}
          </nav>
          <div className="sidebar-foot">
            <button className="ghost" onClick={() => setModeState(mode === 'dark' ? 'light' : 'dark')} aria-label="Toggle theme">
              {mode === 'dark' ? '☀ Light' : '☾ Dark'}
            </button>
          </div>
        </aside>
        <main className="main">
          {page === 'welcome' && <Welcome />}
          {page === 'overview' && <Overview />}
          {page === 'explore' && <Explore />}
          {(page === 'people' || page === 'group') && <People kind={page === 'group' ? 'group' : 'person'} id={route.arg ? Number(route.arg) : null} />}
          {page === 'messages' && <Messages arg={route.arg} />}
          {page === 'rankings' && <Rankings />}
          {page === 'identities' && <Identities />}
          {page === 'sources' && <Sources />}
          {page === 'data' && <DataDumps key={route.arg.split('/')[0]} arg={route.arg} />}
        </main>
      </div>
      <div className="toasts" aria-live="polite">
        {toasts.map(t => <div key={t.id} className={'toast ' + t.kind}>{t.msg}</div>)}
      </div>
    </Ctx.Provider>
  )
}

function Welcome() {
  return (
    <div className="welcome">
      <h1>Your messaging history, plotted.</h1>
      <p className="muted">Import exports from WhatsApp, Messenger, Instagram, Snapchat, Telegram, Skype, iMessage, BBM or any CSV.
        Everything stays on this computer.</p>
      <a className="btn primary" href="#/sources">Import your first chats →</a>
    </div>
  )
}

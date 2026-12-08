// Chart tokens. Categorical slots follow the validated reference order (dataviz skill palette);
// each mode is its own stepped set, not an automatic flip.
export type Mode = 'dark' | 'light'

export interface Tokens {
  surface: string; plane: string; ink: string; ink2: string; grid: string; axis: string
  series: string[]; other: string; seq: string[]
}

export const TOKENS: Record<Mode, Tokens> = {
  light: {
    surface: '#ffffff', plane: '#f9f9f9', ink: '#191919', ink2: '#666666', grid: '#e7e7e7', axis: '#c2c2c2',
    series: ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647'],
    other: '#9c9c9c',
    seq: ['#f2f2f2', '#cce3fd', '#9dc8f7', '#6aabf1', '#338ced', '#2370cd', '#1757ac', '#0e3d7e'],
  },
  dark: {
    surface: '#191919', plane: '#0b0b0b', ink: '#efefef', ink2: '#9c9c9c', grid: '#303030', axis: '#474747',
    series: ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef', '#eb6263'],
    other: '#6b6b6b',
    // dark sequential: near-surface -> bright (magnitude reads as luminance on dark)
    seq: ['#222222', '#0e3d7e', '#0f4a96', '#1757ac', '#2370cd', '#338ced', '#6aabf1', '#b6d5f8'],
  },
}

// Platform -> fixed categorical slot. Platforms always stack in slot order, the validated adjacency.
export const PLATFORM_SLOT: Record<string, number> = {
  messenger: 0, imessage: 1, skype: 2, snapchat: 3, instagram: 4, whatsapp: 5, telegram: 6, bbm: 7,
}
export const PLATFORM_NAME: Record<string, string> = {
  whatsapp: 'WhatsApp', messenger: 'Messenger', instagram: 'Instagram', snapchat: 'Snapchat', skype: 'Skype',
  telegram: 'Telegram', imessage: 'iMessage', bbm: 'BBM', csv: 'CSV',
}
export const platformColor = (p: string, m: Mode) => {
  const s = PLATFORM_SLOT[p]
  return s === undefined ? TOKENS[m].other : TOKENS[m].series[s]
}
export const platformOrder = (a: string, b: string) => (PLATFORM_SLOT[a] ?? 99) - (PLATFORM_SLOT[b] ?? 99)

export const fmt = (n: number | null | undefined) => (n ?? 0).toLocaleString()
export const compact = (n: number) =>
  n >= 1e6 ? (n / 1e6).toFixed(n >= 1e7 ? 0 : 1) + 'M' : n >= 1e4 ? Math.round(n / 1e3) + 'k' : n >= 1e3 ? (n / 1e3).toFixed(1) + 'k' : String(Math.round(n))
export const fmtDate = (d: string | number | null | undefined, opts: Intl.DateTimeFormatOptions = { year: 'numeric', month: 'short', day: 'numeric' }) => {
  if (d === null || d === undefined || d === '') return '—'
  const dt = typeof d === 'number' ? new Date(d * 1000) : new Date(d.length === 10 ? d + 'T00:00:00' : d)
  return dt.toLocaleDateString(undefined, opts)
}
export const fmtMinutes = (m: number | null) => {
  if (m === null || m === undefined) return '—'
  if (m < 1) return m >= 0.25 ? `${Math.round(m * 60)}s` : '< 1 min'
  if (m < 60) return `${m.toFixed(m < 10 ? 1 : 0)} min`
  return `${(m / 60).toFixed(1)} h`
}

// Base ECharts option bits shared by every chart.
export function baseOption(m: Mode) {
  const t = TOKENS[m]
  return {
    backgroundColor: 'transparent',
    textStyle: { fontFamily: 'system-ui, -apple-system, "Segoe UI", sans-serif', color: t.ink2 },
    animationDuration: 400,
    tooltip: {
      backgroundColor: m === 'dark' ? '#242424' : '#ffffff',
      borderColor: m === 'dark' ? 'rgba(255,255,255,0.10)' : 'rgba(11,11,11,0.10)',
      borderWidth: 1,
      textStyle: { color: t.ink, fontSize: 12 },
      extraCssText: 'box-shadow: 0 6px 24px rgba(0,0,0,0.25); border-radius: 8px;',
    },
  }
}

export function axisStyle(m: Mode) {
  const t = TOKENS[m]
  return {
    axisLine: { lineStyle: { color: t.axis } },
    axisTick: { show: false },
    axisLabel: { color: t.ink2, fontSize: 11 },
    splitLine: { lineStyle: { color: t.grid, width: 1 } },
  }
}

export type Platform = string

export interface Filters {
  platforms: string[]
  start: string
  end: string
}

export interface TopPerson {
  id: number; name: string; messages: number; sent: number; received: number
  first: string; last: string; platforms: string[]
}

export interface Summary {
  messages: number; sent: number; received: number; first: string | null; last: string | null
  active_days: number; characters: number
  platforms: { platform: string; messages: number; first: string; last: string; conversations: number }[]
  busiest_day: { day: string; messages: number } | null
  people: number; groups: number; top_people: TopPerson[]
  kinds: Record<string, number>
  unresolved_dms: { conversations: number; messages: number }
  me: { id: number; name: string }
}

export interface Series { key: string; label: string; values: number[]; total: number }
export interface TimeSeries { bucket: string; metric: string; buckets: string[]; series: Series[] }

export interface EntityPerson { id: number; name: string; hidden: number; messages: number; first_ts: number; last_ts: number; platforms: string[] }
export interface EntityGroup { id: number; name: string; platform: string; messages: number; first_ts: number; last_ts: number }
export interface Entities { people: EntityPerson[]; groups: EntityGroup[] }

export interface Detail {
  messages: number; sent: number; received: number; chars_sent: number; chars_received: number
  avg_len_sent: number; avg_len_received: number; first_ts: number; last_ts: number; active_days: number
  platforms: { platform: string; messages: number; first: string; last: string }[]
  kinds: Record<string, number>
  streak: { days: number; start: string | null; end: string | null }
  busiest_day: { day: string; messages: number } | null
  reply_minutes: { me: number | null; them: number | null }
  initiations: { me?: number; them?: number }
  words: { me: [string, number][]; them: [string, number][] }
  emoji: { me: [string, number][]; them: [string, number][] }
  first_message: { ts: number; is_me: number; text: string; kind: string; platform: string } | null
  conversations: { id: number; title: string; platform: string; is_group: number; messages: number }[]
  person?: { id: number; name: string; is_me: number; hidden: number }
  handles?: Handle[]
  conversation?: { id: number; title: string; platform: string; is_group: number }
  members?: { id: number; name: string; is_me: number; messages: number }[]
  groups?: { id: number; title: string; platform: string; group_messages: number; sent: number; first_ts: number | null; last_ts: number | null }[]
}

export interface Handle { id: number; platform: string; handle: string; display_name: string | null; person_id?: number; messages?: number; dm_messages?: number; group_messages?: number }
export interface PersonRow { id: number; name: string; is_me: number; hidden: number; dm_messages: number; group_messages: number; handles: Handle[] }
export interface SuggPerson { id: number; name: string; handles: Handle[]; messages: number; dm_messages: number; group_messages: number }
export interface Suggestion {
  a: SuggPerson
  b: SuggPerson
  score: number; reason: string
}
export interface SourceRow {
  id: number; platform: string; label: string; origin: string; owner_handle: string | null
  imported_at: number; message_count: number; duplicate_count: number; conversation_count: number
  first_day: string | null; last_day: string | null
}
export interface Job {
  id: string; label: string; status: 'running' | 'done' | 'error'; error: string | null
  detected: Record<string, number>
  results: { source_id: number | null; platform: string; label: string; owner: string | null; messages: number; duplicates: number; replaced?: number; linked?: number; conversations: number }[]
}
export interface Ranking { periods: string[]; ranks: Record<string, { id: number; messages: number; rank: number }[]>; people: { id: number; name: string }[] }
export interface Unresolved { id: number; title: string; platform: string; message_count: number; members: { id: number; name: string; handle: string }[] }
export interface PlatformInfo { id: string; name: string; help: string }

// ---- message browser
export interface ConvRow {
  id: number; title: string; platform: string; is_group: number; counterpart_id: number | null
  messages: number; total_messages: number; first_ts: number; last_ts: number
  last_text: string | null; last_kind: string; last_is_me: number
}
export interface ConvInfo {
  id: number; title: string; platform: string; is_group: number; counterpart_id: number | null
  messages: number; in_source: number; first_ts: number | null; last_ts: number | null
  source_first_ts: number | null; source_last_ts: number | null
  members: { id: number; name: string; is_me: number }[]
}
export interface Msg { id: number; ts: number; kind: string; text: string | null; is_me: number; source_id: number; sender: string | null; person_id: number | null }
export interface MsgPage { messages: Msg[]; has_older: boolean; has_newer: boolean; anchor: number | null }
export interface SearchHit extends Msg { conversation_id: number; conversation_title: string; is_group: number }

// ---- personal data dumps
export interface DumpRec { t: 'rec'; title?: string; time?: number; fields: [string, DumpNode][] }
export type DumpNode =
  | { t: 'text'; v: string } | { t: 'num'; v: number } | { t: 'bool'; v: boolean } | { t: 'time'; v: number }
  | { t: 'link'; v: string; href: string } | { t: 'media'; uri: string; v?: string; time?: number }
  | { t: 'list'; items: DumpNode[]; label?: string } | DumpRec
export interface DumpProfile { name?: string; username?: string; birthday?: string; city?: string; joined?: number; picture?: string }
export interface Dump { id: string; platform: string; path: string; label: string; added: number; exported: number | null; available?: boolean; profile?: DumpProfile }
export interface DumpPage { path: string; title: string; kind: 'json' | 'gallery'; count: number | null; error?: string }
export interface DumpTree { categories: { id: string; title: string; pages: number; sections: { id: string; title: string; pages: DumpPage[] }[] }[] }
export interface DumpFile { path: string; title: string; subtitle: string | null; root: DumpNode }

function qs(params: Record<string, string | number | undefined | null | string[]>) {
  const u = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === '') continue
    if (Array.isArray(v)) { if (v.length) u.set(k, v.join(',')) } else u.set(k, String(v))
  }
  const s = u.toString()
  return s ? '?' + s : ''
}

async function req<T>(method: string, url: string, body?: unknown): Promise<T> {
  const r = await fetch(url, {
    method,
    headers: body instanceof FormData || body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body instanceof FormData ? body : body === undefined ? undefined : JSON.stringify(body),
  })
  if (!r.ok) {
    let msg = r.statusText
    try { msg = (await r.json()).detail ?? msg } catch { /* not json */ }
    throw new Error(msg)
  }
  return r.json()
}

const f2q = (f: Filters) => ({ platforms: f.platforms, start: f.start, end: f.end })

export const api = {
  summary: (f: Filters) => req<Summary>('GET', '/api/summary' + qs(f2q(f))),
  entities: () => req<Entities>('GET', '/api/entities'),
  timeseries: (series: string[], f: Filters, o: { bucket: string; metric?: string; direction?: string }) =>
    req<TimeSeries>('GET', '/api/timeseries' + qs({ series, ...f2q(f), ...o })),
  heatmap: (series: string, f: Filters) => req<{ grid: number[][] }>('GET', '/api/heatmap' + qs({ series, ...f2q(f) })),
  calendar: (series: string, f: Filters) => req<{ days: [string, number][] }>('GET', '/api/calendar' + qs({ series, platforms: f.platforms })),
  ranking: (bucket: string, top: number, f: Filters) => req<Ranking>('GET', '/api/ranking' + qs({ bucket, top, platforms: f.platforms })),
  person: (id: number, f: Filters) => req<Detail>('GET', `/api/person/${id}` + qs(f2q(f))),
  group: (id: number, f: Filters) => req<Detail>('GET', `/api/group/${id}` + qs(f2q(f))),
  people: () => req<PersonRow[]>('GET', '/api/people'),
  suggestions: () => req<Suggestion[]>('GET', '/api/people/suggestions'),
  dismiss: (a: number, b: number) => req('POST', '/api/people/suggestions/dismiss', { a, b }),
  merge: (target: number, others: number[], prefer_full_name = false) => req<{ id: number }>('POST', '/api/people/merge', { target, others, prefer_full_name }),
  groupStrangers: (id: number) => req<{ visible: { id: number; name: string }[]; hidden: { id: number; name: string }[] }>('GET', `/api/group/${id}/strangers`),
  unhideGroupStrangers: (id: number) => req<{ unhidden: number }>('POST', `/api/group/${id}/unhide-strangers`),
  hideGroupStrangers: (id: number) => req<{ hidden: number }>('POST', `/api/group/${id}/hide-strangers`),
  patchPerson: (id: number, body: { name?: string; hidden?: boolean; is_me?: boolean }) => req('PATCH', `/api/people/${id}`, body),
  assignHandle: (hid: number, person_id: number | null) => req<{ person_id: number }>('POST', `/api/handles/${hid}/assign`, { person_id }),
  aliasMap: (mapping: Record<string, string>) => req<{ merged: number }>('POST', '/api/people/alias-map', { mapping }),
  unresolved: () => req<Unresolved[]>('GET', '/api/conversations/unresolved'),
  sources: () => req<SourceRow[]>('GET', '/api/sources'),
  deleteSource: (id: number) => req('DELETE', `/api/sources/${id}`),
  sourceConversations: (sid: number) => req<ConvRow[]>('GET', `/api/sources/${sid}/conversations`),
  conversation: (cid: number, source?: number) => req<ConvInfo>('GET', `/api/conversations/${cid}` + qs({ source })),
  messages: (cid: number, o: { source?: number; before?: number; after?: number; around?: number; date?: string; limit?: number }) =>
    req<MsgPage>('GET', `/api/conversations/${cid}/messages` + qs(o)),
  conversationDays: (cid: number, source?: number) => req<{ days: [string, number][] }>('GET', `/api/conversations/${cid}/days` + qs({ source })),
  search: (q: string, o: { source?: number; conversation?: number; limit?: number }) =>
    req<{ results: SearchHit[]; total: number }>('GET', '/api/search' + qs({ q, ...o })),
  importPath: (path: string, platform?: string) => req<{ job: string }>('POST', '/api/import/path', { path, platform: platform || null }),
  upload: (files: File[], platform?: string) => {
    const fd = new FormData()
    for (const f of files) fd.append('files', f, (f as File & { webkitRelativePath?: string }).webkitRelativePath || f.name)
    if (platform) fd.append('platform', platform)
    return req<{ job: string }>('POST', '/api/import/upload', fd)
  },
  job: (id: string) => req<Job>('GET', `/api/jobs/${id}`),
  platforms: () => req<PlatformInfo[]>('GET', '/api/platforms'),
  settings: () => req<{ timezone: string | null; my_names: string[]; me: { id: number; name: string } }>('GET', '/api/settings'),
  saveSettings: (b: { timezone?: string; my_names?: string[] }) => req('PUT', '/api/settings', b),
  dumps: () => req<Dump[]>('GET', '/api/dumps'),
  addDump: (path: string, platform?: string) => req<Dump>('POST', '/api/dumps', { path, platform: platform || null }),
  removeDump: (id: string) => req('DELETE', `/api/dumps/${id}`),
  dumpTree: (id: string) => req<DumpTree>('GET', `/api/dumps/${id}/tree`),
  dumpFile: (id: string, path: string) => req<DumpFile>('GET', `/api/dumps/${id}/file` + qs({ path })),
  dumpGallery: (id: string, path: string) => req<{ path: string; title: string; items: { uri: string; name: string; size: number; time: number; video: boolean }[] }>('GET', `/api/dumps/${id}/gallery` + qs({ path })),
  dumpMediaUrl: (id: string, path: string) => `/api/dumps/${id}/media` + qs({ path }),
}

export type User = { id: string; name: string; role: string; store_name?: string }
export type Session = { user: User; mode: string; env: string; instance?: string; now: string }
export type Profile = {
  target: number | null
  max_rent: number | null
  rooms: number | null
  rooms_required: boolean
  cat: boolean | null
  cat_count: number | null
  metro: boolean
  commute: number | null
  destination: string
  transport: string
  exception: { destination: string; transport: string; minutes: number; max_rent: number } | null
  area: string
  move_in: string
  viewing: string
}
export type Customer = {
  id: string
  name: string
  version: number
  owner_id: string
  owner_name: string
  stage: string
  profile: Profile
  history: { text: string; at: string }[]
}
export type Listing = {
  id: string
  name: string
  area: string
  rent: number
  rooms: number
  size: number
  cat: boolean | null
  metro_m: number | null
  commute: number | null
  walk: number | null
  available: boolean
}
export type Match = Listing & {
  group: 'fit' | 'verify' | 'excluded'
  score: number | null
  reasons: string[]
}
export type Example = { id: string; title: string; text: string }
export type Draft = {
  profile: Profile
  evidence: Record<string, string>
  questions: string[]
  mode: string
  id: string
  revision: number
  version: number
  status: string
  text: string
  created_at: string
  customer_id: string | null
}
export type Owned = {
  id: string
  customer_id: string
  customer_name: string
  owner_id: string
  owner_name: string
}
export type Task = Owned & {
  title: string
  due_at: string
  status: 'pending' | 'completed' | 'cancelled'
  requested_by_at: string | null
  promised_by_at: string | null
}
export type Appointment = Owned & {
  listing_id: string
  listing_name: string
  start_at: string
  end_at: string
  agreement: string
  status: 'scheduled' | 'cancelled'
}
export type Message = Owned & { text: string; sent_at: string }
export type Visit = Owned & {
  visited_at: string
  items: { listing_id: string; listing_name: string; feedback: string }[]
}
export type Handoff = {
  id: string
  customer_id: string
  customer_name: string
  from_id: string
  from_name: string
  to_id: string
  to_name: string
  status: 'pending' | 'accepted' | 'withdrawn' | 'returned' | 'expired'
  summary: string
  reason: string
  created_at: string
  tasks: Task[]
  appointments: Appointment[]
}
export type StoreReport = {
  as_of: string
  new_customers: number
  followed: number
  visits: number
  overdue: number
  overdue_tasks: { id: string; owner_name: string; category: string; due_at: string; minutes: number }[]
  trend: { date: string; new_customers: number; visits: number }[]
  stages: Record<string, number>
}
type ReviewCounts = {
  accepted: number
  modified: number
  applied: number
  edit_rate: number | null
  not_adopted: number
  unchanged: number
  manual: number
}
type ReviewSummary = ReviewCounts & {
  drafts: number
  reviewed: number
  pending: number
  rejected: number
  unconfirmed: number
  timed: number
  p50_ms: number | null
  p95_ms: number | null
}
export type Evaluation = {
  replay_drafts: number
  manual_drafts: number
  reviewed: number
  edited: number
  live_samples: number
  live: ReviewSummary & {
    fields: (ReviewCounts & { path: string })[]
    versions: (ReviewSummary & { model: string; version: string; prompt: string })[]
  }
  accuracy: null
  edit_rate: number | null
  time_saved: null
  unauthorized_appointments: number
  unauthorized_messages: number
}
export type Preview = { action_id: string; confirmation_token: string; summary: string }
export type Receipt = {
  action_id: string
  state: string
  customer_id: string
  result: Record<string, unknown>
}
export type Go = (page: string, id?: string, action?: string) => void
export class ApiError extends Error {
  constructor(
    public status: number,
    text: string,
  ) {
    super(text)
  }
}
let context = ''
export async function api<T>(
  path: string,
  method = 'GET',
  body?: unknown,
  headers?: Record<string, string>,
): Promise<T> {
  const h = new Headers({ Accept: 'application/json' })
  if (headers) for (const [key, value] of Object.entries(headers)) h.set(key, value)
  const boot = path === '/portal' && method === 'GET'
  const anonymous = ['/portal/login', '/portal/register', '/portal/guest'].includes(path)
  if (context && !boot && !anonymous) h.set('X-EP-Context', context)
  if (body !== undefined) h.set('Content-Type', 'application/json')
  if (method !== 'GET' && !(path === '/models/run' && h.has('Idempotency-Key')))
    h.set('Idempotency-Key', path.match(/^\/actions\/([^/]+)\/confirm$/)?.[1] || crypto.randomUUID())
  let r: Response
  try {
    r = await fetch('/api/v1' + path, {
      method,
      headers: h,
      credentials: 'same-origin',
      cache: 'no-store',
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(boot ? 95000 : 35000),
    })
  } catch {
    throw new ApiError(0, '无法连接服务，请检查网络。提交过的操作请先查回执。')
  }
  if (!r.ok) {
    const detail = (await r.json().catch(() => ({}))).detail
    if (r.status === 401 && path != '/session' && !anonymous)
      window.dispatchEvent(new Event('session-expired'))
    throw new ApiError(
      r.status,
      typeof detail === 'string'
        ? detail
        : detail?.message || (r.status === 422 ? '请检查填写内容和时间。' : '请求失败，请刷新后核对。'),
    )
  }
  if (r.status === 204) return undefined as T
  const result = await r.json()
  if (boot) {
    // Never silently attach another tab's new identity to a form already open here.
    if (context && context !== result.context) {
      window.dispatchEvent(new Event('session-expired'))
      throw new ApiError(409, '工作空间已变更，请刷新。')
    }
    context = result.context || ''
  }
  return result
}

// Keep just an operation number per account and case version, including across a tab reload.
export function modelRun(
  tenant: string,
  username: string,
  { id, revision, task }: { id: string; revision: number; task: string },
) {
  const slot = 'ep-model-run:' + JSON.stringify([tenant, username, id, revision, task])
  const pending = sessionStorage.getItem(slot)
  return {
    pending: !!pending,
    async send<T extends { receipt: { status: string } }>(fresh = false) {
      // A late response can clear storage while a remounted view still offers the retry.
      const previous = fresh ? null : pending || sessionStorage.getItem(slot)
      const key = previous || crypto.randomUUID()
      sessionStorage.setItem(slot, key)
      const clear = () => {
        if (sessionStorage.getItem(slot) === key) sessionStorage.removeItem(slot)
      }
      try {
        const response = await api<T>(
          '/models/run',
          'POST',
          { case_id: id, revision, task },
          { 'Idempotency-Key': key },
        )
        if (response.receipt.status && response.receipt.status !== 'reserved') clear()
        return response
      } catch (error) {
        // An earlier attempt may have been accepted even when a later retry loses permission.
        if (
          !previous &&
          error instanceof ApiError &&
          [400, 401, 403, 404, 409, 422].includes(error.status)
        )
          clear()
        throw error
      }
    },
  }
}

export const preview = (action: string, customer: Customer | null, payload: object) =>
  api<Preview>('/actions/preview', 'POST', {
    action,
    customer_id: customer?.id,
    version: customer?.version,
    payload,
  })
export const confirmAction = (p: Preview) =>
  api<Receipt>('/actions/' + p.action_id + '/confirm', 'POST', {
    confirmation_token: p.confirmation_token,
  })
export const read =
  <T>(path: string) =>
  () =>
    api<T>(path)
export const query = (path: string) => ({ queryKey: [path], queryFn: read<unknown>(path) })
export const money = (amount: number) => amount.toLocaleString('zh-CN')
export const stamp = (at: string) =>
  new Date(at).toLocaleString('sv-SE', { timeZone: 'Asia/Shanghai' }).slice(0, 16)
export const dayTime = (at: string) => stamp(at).slice(5).replace('-', '.')

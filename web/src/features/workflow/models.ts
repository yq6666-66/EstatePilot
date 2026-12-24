import type { Customer, Session } from '../../shared/api'

export type WorkflowProps = {
  page: string
  session: Session
  customer: Customer | null
  customers: Customer[]
  go: (page: string, id?: string, action?: string) => void
  refresh: () => void
  initialAction?: string
}
export type {
  Task,
  Appointment,
  Message,
  Visit,
  Handoff,
  StoreReport,
  Evaluation,
} from '../../shared/api'

const shift = 8 * 3600 * 1000
// The demo clock and all displayed dates are Beijing time even when the viewer is elsewhere.
export function local(raw: string) {
  return raw && !Number.isNaN(Date.parse(raw))
    ? new Date(Date.parse(raw) + shift).toISOString().slice(0, 16)
    : ''
}
export const iso = (raw: string) => (raw ? raw.slice(0, 16) + ':00+08:00' : '')
export const day = (raw: string) => local(raw).slice(0, 10)
export const time = (raw: string) => local(raw).slice(11, 16)
export const plus = (raw: string, minutes: number) =>
  new Date(Date.parse(raw) + minutes * 60000).toISOString()
export const dateLabel = (raw: string, year = false) => {
  const stamp = day(raw)
  if (!stamp) return '未安排'
  const [y, m, d] = stamp.split('-')
  return (year ? y + ' 年 ' : '') + Number(m) + ' 月 ' + Number(d) + ' 日'
}
export const moment = (raw: string) => (raw ? dateLabel(raw) + ' ' + time(raw) : '未安排')
export const weekday = (stamp: string) =>
  '周' + '日一二三四五六'[new Date(stamp.slice(0, 10)).getUTCDay()]
export const minutesLabel = (value: number) => {
  const hours = Math.floor(value / 60)
  const mins = Math.floor(value % 60)
  return [hours && hours + ' 小时', mins && mins + ' 分钟'].filter(Boolean).join(' ') || '不足 1 分钟'
}
export const toError = (e: unknown) => (e instanceof Error ? e.message : '连接中断，请检查本机服务。')

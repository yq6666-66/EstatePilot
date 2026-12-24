import { createContext, useContext, useState, type ReactNode } from 'react'
import { App, Button } from 'antd'
import { useQueryClient } from '@tanstack/react-query'
import { api, stamp } from '../shared/api'

export type Space = {
  id: string
  name: string
  kind: 'trial' | 'enterprise'
  admin: boolean
  store: string
  store_name?: string
  account_id: string
  expires_at: string | null
  sample?: boolean
}
export type Member = {
  username: string
  name: string
  account_id: string
  role: string
  store: string
  admin: boolean
  enabled: boolean
}
export type Invitation = {
  name: string
  expires_at: string
  store: string
  store_name: string
  role: 'agent' | 'manager'
  admin: boolean
}
export type Portal = {
  enabled: boolean
  context: string
  principal: string | null
  platform: boolean
  guest: boolean
  trial_full: boolean
  active: string | null
  spaces: Space[]
  applications: { id: string; name: string; username: string; status: string; token?: string }[]
  enterprises: { id: string; name: string }[]
  stores: { id: string; name: string; region: string }[]
  members: Member[]
  logs: { at: string; actor: string; action: string; subject: string }[]
  invitations: (Invitation & { token: string })[]
  issued: (Invitation & { id: string; username: string })[]
}
export const PortalContext = createContext<Portal | null>(null)
export function usePortal() {
  const portal = useContext(PortalContext)!
  return { portal, space: portal.spaces.find((s) => s.id === portal.active) }
}
export const portalTitles: Record<string, string> = {
  spaces: '空间与账号',
  operations: '平台运营',
  members: '门店与成员',
  access: '客户共享',
  support: '工单查阅',
  models: '模型中心',
}
export const channel = 'ep-identity'
export function restart() {
  if (typeof BroadcastChannel !== 'undefined') {
    const c = new BroadcastChannel(channel)
    c.postMessage('changed')
    c.close()
  }
  window.location.reload()
}
export function useAction() {
  const client = useQueryClient()
  const { message, modal } = App.useApp()
  const [pending, setPending] = useState(false)
  async function run(
    action: string,
    body: object = {},
    msg = '已保存',
    reload = false,
    method = 'POST',
    headers?: Record<string, string>,
  ) {
    if (pending) return false
    setPending(true)
    try {
      await api(action.startsWith('/') ? action : '/portal/' + action, method, body, headers)
      if (reload) {
        restart()
        return true
      }
      void message.success(msg)
      const affected = ['/portal', '/sharing', '/customers', '/accounts']
      if (action === 'seed') affected.push('matches', '/listings')
      await client.invalidateQueries({ predicate: (q) => affected.includes(String(q.queryKey[0])) })
      return true
    } catch (e) {
      void message.error((e as Error).message)
      return false
    } finally {
      setPending(false)
    }
  }
  function ask(title: string, content: ReactNode, handle: () => Promise<boolean>) {
    modal.confirm({
      title,
      content,
      okText: '确认',
      cancelText: '取消',
      onOk: async () => {
        if (!(await handle())) throw new Error('请求未完成')
      },
    })
  }
  return { pending, run, ask }
}

export function Panel({
  title,
  actions,
  children,
  note,
}: {
  title: string
  actions?: ReactNode
  children: ReactNode
  note?: ReactNode
}) {
  return (
    <section className="panel ep-block">
      <div className="between panelTop">
        <div>
          <h2>{title}</h2>
          {note && <p className="sub">{note}</p>}
        </div>
        {actions}
      </div>
      {children}
    </section>
  )
}
export function Empty({ children }: { children: ReactNode }) {
  return <div className="ep-quiet">{children}</div>
}
export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="ep-field">
      <b>{label}</b>
      {children}
    </div>
  )
}
export function Audit({ logs }: { logs: Portal['logs'] }) {
  const [count, setCount] = useState(10)
  return (
    <Panel title="操作记录" note="按北京时间显示最近的变更">
      {logs.slice(0, count).map((log, i) => (
        <div className="ep-log" key={i}>
          <small>{stamp(log.at)}</small>
          <b>{log.actor}</b>
          <span>{log.action}</span>
          <span className="meta">{log.subject}</span>
        </div>
      ))}
      {!logs.length ? (
        <Empty>暂无变更记录</Empty>
      ) : (
        logs.length > count && (
          <div className="ep-quiet">
            <Button onClick={() => setCount((c) => c + 10)}>查看更多记录</Button>
          </div>
        )
      )}
    </Panel>
  )
}

import { useState, type ReactNode } from 'react'
import { Alert, App, Button, Drawer, Spin } from 'antd'
import { ArrowRight, Check, Clock3, Info, Sparkles } from 'lucide-react'
import { ApiError, api, confirmAction, type Preview, type Receipt } from './api'
export const roleName = (r: string) =>
  ({ agent: '经纪人', manager: '店经理', evaluator: '项目评估者' })[r] || r
export function Brand() {
  return (
    <div className="brand">
      <img src="/logo.svg" alt="" />
      EstatePilot
    </div>
  )
}
export function Badge({ children, kind = '' }: { children: ReactNode; kind?: string }) {
  return <span className={'pill ' + kind}>{children}</span>
}
export function Mode({ mode }: { mode: string }) {
  return (
    <Badge>
      <Clock3 size={14} />
      {mode === 'manual' ? '手工录入' : mode === 'live' ? '真实模型' : '样例回放'}
    </Badge>
  )
}
export function DraftBadge() {
  return (
    <Badge>
      <Sparkles size={14} /> AI 草稿
    </Badge>
  )
}
export function Heading({
  title,
  desc,
  actions,
  code,
}: {
  title: ReactNode
  desc?: ReactNode
  actions?: ReactNode
  code?: string
}) {
  return (
    <div className="heading">
      <div>
        <h1>
          {title} {code && <small>{code}</small>}
        </h1>
        {desc && <div className="sub">{desc}</div>}
      </div>
      <div className="actions">{actions}</div>
    </div>
  )
}
export function Busy({ error, retry }: { error?: Error | null; retry?: () => void }) {
  return (
    <div className="centered">
      {error ? (
        <Alert
          type="error"
          message={error.message}
          action={retry && <Button onClick={retry}>重新加载</Button>}
        />
      ) : (
        <Spin size="large" />
      )}
    </div>
  )
}
export function Review({
  value,
  title,
  button,
  onClose,
  onDone,
  children,
}: {
  value: Preview | null
  title: string
  button: string
  onClose: () => void
  onDone: (r: Receipt) => void
  children: ReactNode
}) {
  const [loading, setLoading] = useState(false),
    [unknown, setUnknown] = useState(false),
    [err, setErr] = useState(''),
    [stale, setStale] = useState(false)
  const { message } = App.useApp()
  async function submit(resolve = false) {
    if (!value || loading) return
    setLoading(true)
    setErr('')
    try {
      const r = unknown
        ? await api<Receipt>(
            '/actions/' + value.action_id + (resolve ? '/resolve' : ''),
            resolve ? 'POST' : 'GET',
          )
        : await confirmAction(value)
      if (r.state === 'succeeded') {
        message.success('操作已生效 · ' + r.action_id)
        onDone(r)
      } else if (r.state === 'not_applied') {
        setUnknown(false)
        setStale(true)
        setErr('本次操作未生效，请返回核对后重新预览。')
      } else {
        setUnknown(true)
        setErr('结果仍待查，请保留编号，勿重复提交。')
      }
    } catch (e) {
      const ex = e as ApiError
      setErr(ex.message)
      if (!ex.status || ex.status >= 500) setUnknown(true)
      else if (!unknown) setStale(true)
    } finally {
      setLoading(false)
    }
  }
  async function abandon() {
    if (!value || loading || unknown) return
    setLoading(true)
    try {
      const r = await api<Receipt>('/actions/' + value.action_id + '/resolve', 'POST', {})
      if (r.state === 'succeeded') {
        message.info('该操作已生效，已加载最新记录')
        onDone(r)
      } else if (r.state === 'not_applied') onClose()
      else {
        setUnknown(true)
        setErr('请查询操作结果，勿重复提交。')
      }
    } catch (e) {
      setErr((e as Error).message)
      setUnknown(true)
    } finally {
      setLoading(false)
    }
  }
  return (
    <Drawer
      open={!!value}
      onClose={abandon}
      maskClosable={!loading && !unknown}
      closable={!loading && !unknown}
      keyboard={!loading && !unknown}
      width={500}
      title={title}
      footer={
        <div className="actions">
          {unknown ? (
            <Button disabled={loading} onClick={() => submit(true)}>
              结束未决操作
            </Button>
          ) : (
            <Button disabled={loading} onClick={abandon}>
              返回修改
            </Button>
          )}
          <Button
            type="primary"
            disabled={stale}
            loading={loading}
            icon={<Check size={17} />}
            onClick={() => submit()}
          >
            {unknown ? '查询原操作回执' : button}
          </Button>
        </div>
      }
    >
      <p className="meta">{value?.action_id}</p>
      {children}
      <p className="hint">
        <Info size={16} />
        {value?.summary}
      </p>
      {err && <Alert type="warning" message={err} />}
    </Drawer>
  )
}
export function LinkButton({ children, onClick }: { children: ReactNode; onClick: () => void }) {
  return (
    <button type="button" className="text-link" onClick={onClick}>
      {children}
      <ArrowRight size={17} />
    </button>
  )
}

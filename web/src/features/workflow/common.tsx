import { useWorkspace } from '../../shared/workspace'
import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Drawer } from 'antd'
import { AlertCircle, Check, CircleCheck, ClipboardList, Info, PencilLine, RefreshCw } from 'lucide-react'
import { api, confirmAction, preview } from '../../shared/api'
import type { Customer, Preview } from '../../shared/api'
import { toError } from './models'
import type { WorkflowProps } from './models'

export function Heading({
  title,
  caption,
  children,
}: {
  title: string
  caption: ReactNode
  children?: ReactNode
}) {
  return (
    <header className="wf-heading">
      <div>
        <h1 className="wf-title">{title}</h1>
        <div className="wf-note">{caption}</div>
      </div>
      {children && <div className="wf-row">{children}</div>}
    </header>
  )
}

export function ClientPicker({
  customer,
  customers,
  onSelect,
}: {
  customer: Customer | null
  customers: Customer[]
  onSelect: (c: Customer) => void
}) {
  return (
    <select
      className="wf-input"
      aria-label="选择客户"
      value={customer?.id || ''}
      onChange={(e) => {
        const target = customers.find((x) => x.id === e.target.value)
        if (target) onSelect(target)
      }}
    >
      {!customer && (
        <option value="" disabled>
          请选择客户
        </option>
      )}
      {customers.map((c) => (
        <option key={c.id} value={c.id}>
          {c.name}　{c.id}
        </option>
      ))}
    </select>
  )
}
export function NoClient({ go }: Pick<WorkflowProps, 'go'>) {
  return (
    <div className="wf-empty">
      <ClipboardList size={30} />
      <strong>暂无负责的客户</strong>
      <button className="wf-button" onClick={() => go('P08')}>
        查看待接手申请
      </button>
    </div>
  )
}
export function Banner({ children, kind = '' }: { children: ReactNode; kind?: '' | 'warn' | 'danger' }) {
  const Icon = kind === 'danger' ? AlertCircle : Info
  return (
    <div className={'wf-banner ' + kind} role={kind === 'danger' ? 'alert' : 'status'}>
      <Icon size={17} />
      <div>{children}</div>
    </div>
  )
}
export function Failure({ error, retry }: { error: string; retry: () => void }) {
  return (
    <Banner kind="danger">
      <span>{error}</span>{' '}
      <button className="wf-button link" onClick={retry}>
        <RefreshCw size={16} />
        重新读取
      </button>
    </Banner>
  )
}

export function useLoad<T>(key: string, fetchData: () => Promise<T>) {
  const [tick, force] = useState(0)
  const [state, setState] = useState<{ key: string; tick: number; data?: T; error?: string }>()
  const fn = useRef(fetchData)
  fn.current = fetchData
  useEffect(() => {
    let active = true
    fn.current().then(
      (data) => {
        if (active) setState({ key, tick, data })
      },
      (err) => {
        if (active) setState({ key, tick, error: toError(err) })
      },
    )
    return () => {
      active = false
    }
  }, [key, tick])
  return {
    data: state?.key === key ? state.data : undefined,
    loading: state?.key !== key || state.tick !== tick,
    error: state?.key === key && state.tick === tick ? state.error : undefined,
    reload: () => force((v) => v + 1),
  }
}

export function useUnsaved(active: boolean) {
  useEffect(() => {
    if (!active) return
    const handler = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = true
    }
    window.addEventListener('beforeunload', handler)
    return () => window.removeEventListener('beforeunload', handler)
  }, [active])
}

export type Review = {
  action: string
  payload: object
  customer: Customer | null
  title: string
  approve: string
  scope: string
  details: ReactNode
  success: string
}

type ReceiptState = { state: string; action_id: string }
// Only the pending operation number survives a reload. Never keep a confirmation token.
export function useReview(props: WorkflowProps, onDone: () => void) {
  const cacheKey = 'ep-wf-pending-' + props.session.user.id
  const [unknown, setUnknown] = useState(() => sessionStorage.getItem(cacheKey) || '')
  const [review, setReview] = useState<{ request: Review; prepared: Preview }>()
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [closePending, setClosePending] = useState(false)
  const mutex = useRef(false)
  const lock = () => {
    if (mutex.current) return false
    mutex.current = true
    setBusy(true)
    setError('')
    setMessage('')
    return true
  }
  const unlock = () => {
    mutex.current = false
    setBusy(false)
  }
  const preserve = (id: string) => {
    if (id) sessionStorage.setItem(cacheKey, id)
    else sessionStorage.removeItem(cacheKey)
    setUnknown(id)
  }
  const start = async (request: Review) => {
    if (unknown || !lock()) return
    try {
      const prepared = await preview(request.action, request.customer, request.payload)
      setReview({ request, prepared })
    } catch (err) {
      setError(toError(err))
      props.refresh()
    } finally {
      unlock()
    }
  }
  const finish = (id: string) => {
    preserve('')
    setMessage((review?.request.success || '原操作已生效') + ' · 回执 ' + id)
    setReview(undefined)
    setClosePending(false)
    onDone()
    props.refresh()
  }
  const submit = async () => {
    if (!review || unknown || !lock()) return
    const { prepared } = review
    try {
      preserve(prepared.action_id)
      const receipt = await confirmAction(prepared)
      if (receipt.state === 'succeeded') finish(prepared.action_id)
      else setReview(undefined)
    } catch (err) {
      const status = (err as { status?: number }).status
      if (status && status >= 400 && status < 500) {
        preserve('')
        setReview(undefined)
        props.refresh()
      } else {
        setReview(undefined)
      }
      setError(toError(err))
    } finally {
      unlock()
    }
  }
  const query = async (resolve = false, id = unknown) => {
    if (!id || !lock()) return
    try {
      const path = '/actions/' + encodeURIComponent(id)
      const receipt = resolve
        ? await api<ReceiptState>(path + '/resolve', 'POST', {})
        : await api<ReceiptState>(path)
      if (receipt.state === 'succeeded') finish(id)
      else if (receipt.state === 'not_applied') {
        preserve('')
        setReview(undefined)
        setClosePending(false)
        if (unknown) {
          setMessage('原操作未生效，请重新核对后再提交。')
          props.refresh()
        }
      } else setMessage('原操作仍待查，请稍后再试。')
    } catch (err) {
      if ((err as { status?: number }).status === 403) {
        preserve('')
        props.refresh()
        setError('无权继续查看该回执，请核对账号和客户归属。')
      } else setError(toError(err))
    } finally {
      unlock()
    }
  }
  function back() {
    if (busy || !review) return
    preserve(review.prepared.action_id)
    setReview(undefined)
    void query(true, review.prepared.action_id)
  }
  const alert = (
    <>
      {error && <Banner kind="danger">{error}</Banner>}
      {message && <Banner>{message}</Banner>}
      {unknown && !review && (
        <Banner kind="warn">
          <div className="wf-spaced">
            <div>
              提交结果待查，请先查询原操作。 <span className="wf-receipt">{unknown}</span>
            </div>
            <div className="wf-row">
              <button className="wf-button primary" disabled={busy} onClick={() => query()}>
                <RefreshCw size={16} />
                查询原操作回执
              </button>
              <button className="wf-button" disabled={busy} onClick={() => setClosePending((v) => !v)}>
                结束本次未决提交
              </button>
            </div>
            {closePending && (
              <div className="wf-row">
                如果已经登记，仍将保留原记录。
                <button disabled={busy} className="wf-button danger" onClick={() => query(true)}>
                  确认结束未决提交
                </button>
              </div>
            )}
          </div>
        </Banner>
      )}
    </>
  )
  const drawer = review && (
    <Drawer
      open
      rootClassName="wf-drawer"
      width="min(590px, 100vw)"
      title="操作审核"
      onClose={back}
      keyboard={!busy}
      closable={!busy}
      maskClosable={!busy}
      footer={
        <div className="wf-row end">
          <button disabled={busy} className="wf-button" onClick={back}>
            取消
          </button>
          <button disabled={busy} className="wf-button primary" onClick={submit}>
            <Check size={17} />
            {busy ? '正在提交…' : review.request.approve}
          </button>
        </div>
      }
    >
      <div className="wf-body">
        <div className="wf-row between">
          <h2 className="wf-drawer-title">{review.request.title}</h2>
          <button disabled={busy} className="wf-button link" onClick={back}>
            <PencilLine size={16} />
            返回修改
          </button>
        </div>
        {review.request.details}
        <div className="wf-row">
          <CircleCheck size={18} className="wf-ok" />
          {review.prepared.summary}
        </div>
        <Banner kind="warn">{review.request.scope}</Banner>
        <span className="wf-id">操作编号　{review.prepared.action_id}</span>
      </div>
    </Drawer>
  )
  return { start, alert, drawer, blocked: Boolean(unknown) || busy || Boolean(review), busy }
}

export function ReviewPeople({ customer, user }: { customer: Customer; user: string }) {
  const { store } = useWorkspace()
  return (
    <dl className="wf-cells">
      <div>
        <dt>客户</dt>
        <dd>
          {customer.name}　<span className="wf-id">{customer.id}</span>
        </dd>
      </div>
      <div>
        <dt>负责人</dt>
        <dd>
          {user}　<span className="wf-note">{store}</span>
        </dd>
      </div>
    </dl>
  )
}

import { useState } from 'react'
import { ArrowRight, CornerDownLeft, Plus, RefreshCw, Sparkles } from 'lucide-react'
import { api } from '../../shared/api'
import type { User } from '../../shared/api'
import { Banner, ClientPicker, Failure, Heading, useLoad, useReview, useUnsaved } from './common'
import { dateLabel, moment, time, toError } from './models'
import type { Appointment, Handoff, Task, WorkflowProps } from './models'
import { useWorkspace } from '../../shared/workspace'
import ModelSubmission from '../ModelSubmission'

const labels = {
  pending: '待接收',
  accepted: '已接收',
  withdrawn: '已撤回',
  returned: '已退回',
  expired: '已过期',
}
function handoffTitle(h: Handoff) {
  return h.customer_name || '交接回执 · ' + h.id.slice(-6)
}

function Owners({ from, to, stage }: { from: string; to: string; stage: Handoff['status'] | 'draft' }) {
  return (
    <div className="wf-owners wf-pad wf-body">
      <div className="wf-row between">
        <h2>责任归属</h2>
        <span className="wf-ok">{stage === 'accepted' ? '交接完成' : '尚未转交'}</span>
      </div>
      <div className="wf-row between">
        {[
          [from, stage === 'accepted' ? '原负责人' : '当前负责人'],
          [to, stage === 'accepted' ? '当前负责人' : '拟接手人'],
        ].map(([name, role], i) => (
          <div key={role} className="wf-row">
            {i === 1 && <ArrowRight size={19} />}
            <span className="wf-portrait">{name[0]}</span>
            <div>
              <strong>{name}</strong>
              <div className="wf-note">{role}</div>
            </div>
          </div>
        ))}
      </div>
      <span className="wf-note">
        {stage === 'accepted'
          ? to + ' 已接收，历史经办记录不变。'
          : '确认接收前，仍由 ' + from + ' 负责跟进。'}
      </span>
    </div>
  )
}

function Outstanding({ tasks, appointments }: { tasks: Task[]; appointments: Appointment[] }) {
  return (
    <section className="wf-panel wf-pad wf-body">
      <div className="wf-row between">
        <h2>待接手事项</h2>
        <span className="wf-note">
          待办 {tasks.length} 项　未来预约 {appointments.length} 笔
        </span>
      </div>
      {!tasks.length && !appointments.length && (
        <div className="wf-note">当前没有待接手任务或未来预约。</div>
      )}
      {tasks.map((t) => (
        <div key={t.id} className="wf-spaced">
          <div>
            <strong>{t.title}</strong>　<span className="wf-id">{t.id}</span>
          </div>
          <dl className="wf-cells wf-deadline">
            <div>
              <dt>内部任务期限</dt>
              <dd>{time(t.due_at)}</dd>
              <span>{dateLabel(t.due_at)}</span>
            </div>
            <div>
              <dt>客户期望回复时间</dt>
              <dd>{t.requested_by_at ? time(t.requested_by_at) : '—'}</dd>
              <span>{t.requested_by_at ? dateLabel(t.requested_by_at) : '未记录'}</span>
            </div>
          </dl>
          <div className="wf-note">
            经纪人明确承诺　{t.promised_by_at ? moment(t.promised_by_at) : '未记录'}
          </div>
        </div>
      ))}
      {appointments.map((a) => (
        <div className="wf-row between" key={a.id}>
          <strong>
            {a.listing_name}　{a.listing_id}
          </strong>
          <span>
            {moment(a.start_at)} 至 {time(a.end_at)}
          </span>
        </div>
      ))}
    </section>
  )
}

export default function Handoffs(props: WorkflowProps) {
  const { store } = useWorkspace()
  const { customers, customer, session, go } = props
  const request = useLoad(session.now + '-' + session.user.id, async () => {
    const [all, staff, tasks, appointments] = await Promise.all([
      api<Handoff[]>('/handoffs'),
      api<User[]>('/accounts'),
      api<Task[]>('/tasks'),
      api<Appointment[]>('/appointments'),
    ])
    return {
      all,
      staff: staff.filter((u) => u.role === 'agent' && u.id !== session.user.id),
      tasks,
      appointments,
    }
  })
  const [chosen, setChosen] = useState(props.initialAction || '')
  const [writing, setWriting] = useState(Boolean(customer))
  const [toId, setToId] = useState(
    props.initialAction?.startsWith('accept:') ? props.initialAction.slice(7) : '',
  )
  const [summary, setSummary] = useState('')
  const [reason, setReason] = useState('')
  const [problem, setProblem] = useState('')
  const [suggested, setSuggested] = useState('')
  const [busy, setBusy] = useState(false)
  const [returning, setReturning] = useState(false)
  const [personId, setPersonId] = useState(customer?.id || '')
  const person = customers.find((c) => c.id === personId) || customers[0]
  const { data, error, reload } = request
  const all = data?.all || []
  const recipient = toId ? data?.staff.find((a) => a.id === toId) : data?.staff[0]
  const staffName = (u: User) => u.name + (u.store_name ? ' · ' + u.store_name : '')
  const tasks = data?.tasks.filter((t) => t.customer_id === person?.id && t.status === 'pending') || []
  const appointments =
    data?.appointments.filter(
      (a) =>
        a.customer_id === person?.id &&
        a.status === 'scheduled' &&
        Date.parse(a.start_at) > Date.parse(session.now),
    ) || []
  const original =
    all.find((h) => h.id === chosen) ||
    all.find((h) => h.status === 'pending' && h.to_id === session.user.id) ||
    all.find((h) => h.status === 'pending') ||
    all[0]
  const pending = all.find((h) => h.customer_id === person?.id && h.status === 'pending')
  const draftMode = Boolean(person && recipient && (writing || !original))
  const dirty = Boolean(summary.trim() || reason.trim())
  useUnsaved(dirty)
  function clear() {
    setProblem('')
    setSummary('')
    setReason('')
    setSuggested('')
    setReturning(false)
  }
  const canLeave = () => !dirty || window.confirm('尚有未提交内容，确认放弃并切换？')
  const review = useReview(props, () => {
    setChosen(draftMode ? '' : original?.id || '')
    setWriting(false)
    clear()
    reload()
  })
  const locked = review.blocked || busy || request.loading
  async function suggest() {
    if (!person || busy || !canLeave()) return
    setBusy(true)
    setProblem('')
    try {
      const data = await api<{ suggestion: string; questions: string[] }>('/suggestions', 'POST', {
        customer_id: person.id,
        kind: 'handover',
      })
      setSummary(data.suggestion)
      setSuggested('本地规则草稿，请对照原记录逐条核实。' + data.questions.join(' '))
    } catch (err) {
      setProblem(toError(err))
    } finally {
      setBusy(false)
    }
  }
  function create() {
    if (!person || !recipient || !summary.trim()) return
    void review.start({
      action: 'handoff.create',
      customer: person,
      payload: { to_id: recipient.id, summary: summary.trim() },
      title: '核对交接申请',
      approve: '确认发起交接',
      scope: '本次只创建待接收申请，接手人确认前仍由你负责。',
      details: (
        <>
          <h3>
            {person.name}　{person.id}
          </h3>
          <Owners from={session.user.name} to={staffName(recipient)} stage="draft" />
          <div className="wf-quote">{summary}</div>
          <Outstanding tasks={tasks} appointments={appointments} />
        </>
      ),
      success: '已发起交接，等待对方接收',
    })
  }
  function decide(h: Handoff, decision: 'accept' | 'withdraw' | 'return') {
    const verb = { accept: '接收', withdraw: '撤回', return: '退回' }[decision]
    if (decision === 'return' && !reason.trim()) return
    void review.start({
      action: 'handoff.' + decision,
      customer: null,
      payload: { handoff_id: h.id, reason: decision === 'return' ? reason.trim() : undefined },
      title: '核对' + verb + '申请',
      approve: '确认' + verb,
      scope:
        decision === 'accept'
          ? '确认接收后，客户、未完成任务和未来预约一并转移。'
          : '本次申请将关闭，仍由' + h.from_name + '负责。',
      details: (
        <>
          <h3>
            {h.customer_name}　{h.customer_id}　{h.id}
          </h3>
          <Owners from={h.from_name} to={h.to_name} stage={h.status} />
          <div className="wf-quote">{h.summary}</div>
          {decision === 'return' && <div>退回原因　{reason}</div>}
          <Outstanding tasks={h.tasks} appointments={h.appointments} />
        </>
      ),
      success: '交接申请已' + verb,
    })
  }
  const selected = original
  const incoming = selected?.to_id === session.user.id
  return (
    <section className="wf-page">
      <Heading
        title="团队交接"
        caption={
          store +
          '　 /　' +
          session.user.name +
          '　 /　共有 ' +
          all.filter((h) => h.status === 'pending').length +
          ' 项待接收'
        }
      >
        <button className="wf-button" disabled={locked} onClick={reload}>
          <RefreshCw size={16} />
          刷新
        </button>
        {!draftMode && person && recipient && (
          <button
            className="wf-button primary"
            disabled={locked}
            onClick={() => {
              if (canLeave()) {
                clear()
                setWriting(true)
              }
            }}
          >
            <Plus size={16} />
            发起交接
          </button>
        )}
      </Heading>
      {review.alert}
      {problem && <Banner kind="danger">{problem}</Banner>}
      {error && <Failure error={error} retry={reload} />}
      {!data && request.loading && <Banner>正在读取交接申请…</Banner>}
      {all.length > 0 && (
        <section className="wf-panel wf-pad wf-row">
          <strong>交接记录</strong>
          <div className="grow">
            <select
              className="wf-input"
              aria-label="选择交接记录"
              disabled={busy}
              value={draftMode ? '' : selected?.id || ''}
              onChange={(e) => {
                if (!canLeave()) return
                setChosen(e.target.value)
                setWriting(false)
                clear()
              }}
            >
              {draftMode && (
                <option value="" disabled>
                  查看其他申请
                </option>
              )}
              {all.map((h) => (
                <option key={h.id} value={h.id}>
                  {handoffTitle(h)}　{h.from_name} → {h.to_name}　{labels[h.status]}　
                  {moment(h.created_at)}
                  {h.customer_name && '　' + h.id}
                </option>
              ))}
            </select>
          </div>
        </section>
      )}
      {draftMode && person && recipient && (
        <div className="wf-duo">
          <div className="wf-panel wf-pad wf-body">
            <h2>发起交接</h2>
            <div className="wf-grid">
              <label className="wf-label">
                <span>待交接客户</span>
                <ClientPicker
                  customer={person}
                  customers={customers}
                  onSelect={(c) => {
                    if (!busy && canLeave()) {
                      clear()
                      setPersonId(c.id)
                    }
                  }}
                />
              </label>
              <label className="wf-label">
                <span>拟接手人</span>
                <select
                  className="wf-input"
                  value={recipient.id}
                  onChange={(e) => setToId(e.target.value)}
                >
                  {data?.staff.map((u) => (
                    <option key={u.id} value={u.id}>
                      {staffName(u)}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {pending ? (
              <Banner kind="warn">
                此客户已有待接收申请。
                <button
                  className="wf-button link"
                  onClick={() => {
                    clear()
                    setWriting(false)
                    setChosen(pending.id)
                  }}
                >
                  查看原申请
                </button>
              </Banner>
            ) : (
              <>
                <div className="wf-row between">
                  <strong>交接摘要</strong>
                  <button className="wf-button link" disabled={locked} onClick={suggest}>
                    <Sparkles size={16} />
                    {busy ? '整理中…' : '根据档案整理'}
                  </button>
                </div>
                <textarea
                  aria-label="交接摘要"
                  className="wf-input"
                  rows={7}
                  value={summary}
                  disabled={busy}
                  maxLength={1800}
                  onChange={(e) => setSummary(e.target.value)}
                  placeholder="逐项核对租赁要求、预算例外、带看反馈、待处理事项与承诺。"
                />
                {suggested && <Banner>{suggested}</Banner>}
                <ModelSubmission
                  task="handover"
                  materials={[{ label: '当前交接摘要', text: summary }]}
                  redact={data?.staff.flatMap((member) => [member.name, member.id])}
                  disabled={locked}
                />
                <button
                  className="wf-button primary"
                  disabled={!summary.trim() || locked}
                  onClick={create}
                >
                  核对交接申请
                </button>
              </>
            )}
            <button
              className="wf-button link"
              onClick={() => {
                if (canLeave()) go('P03', person.id)
              }}
            >
              查看客户档案 <ArrowRight size={15} />
            </button>
          </div>
          <div className="wf-body">
            <Owners from={session.user.name} to={staffName(recipient)} stage="draft" />
            <Outstanding tasks={tasks} appointments={appointments} />
          </div>
        </div>
      )}
      {!draftMode && selected && (
        <>
          <div className="wf-row between">
            <div className="wf-row">
              <h2>
                {handoffTitle(selected)}
                {selected.status === 'pending' && (incoming ? ' · 接收核对' : ' · 交出核对')}
              </h2>
              {selected.customer_id && <span className="wf-id">{selected.customer_id}</span>}
            </div>
            <span className={'wf-status ' + (selected.status === 'pending' ? 'warn' : '')}>
              {labels[selected.status]}
            </span>
          </div>
          {selected.status === 'pending' && (
            <div className="wf-duo">
              <div className="wf-panel wf-pad wf-body">
                <div className="wf-row between">
                  <h2>交接摘要</h2>
                  <span className="wf-note">{moment(selected.created_at)}</span>
                </div>
                <div className="wf-quote">{selected.summary}</div>
                {returning && (
                  <label className="wf-label">
                    <span>退回原因</span>
                    <textarea
                      className="wf-input"
                      maxLength={500}
                      value={reason}
                      onChange={(e) => setReason(e.target.value)}
                      placeholder="请说明需补充核实的内容"
                    />
                  </label>
                )}
                {incoming ? (
                  <div className="wf-row end">
                    <button
                      className="wf-button"
                      disabled={locked}
                      onClick={() => {
                        setReturning(!returning)
                        setReason('')
                      }}
                    >
                      <CornerDownLeft size={16} />
                      {returning ? '取消退回' : '退回'}
                    </button>
                    <button
                      disabled={locked || (returning && !reason.trim())}
                      className="wf-button primary"
                      onClick={() => decide(selected, returning ? 'return' : 'accept')}
                    >
                      {returning ? '核对退回' : '核对接收'}
                    </button>
                  </div>
                ) : (
                  <button
                    disabled={locked}
                    className="wf-button"
                    onClick={() => decide(selected, 'withdraw')}
                  >
                    撤回申请
                  </button>
                )}
              </div>
              <div className="wf-body">
                <Owners from={selected.from_name} to={selected.to_name} stage={selected.status} />
                <Outstanding tasks={selected.tasks} appointments={selected.appointments} />
              </div>
            </div>
          )}
          {selected.status !== 'pending' && (
            <section className="wf-panel wf-pad wf-body">
              <div className="wf-row">
                <span className="wf-id">{selected.id}</span>
                {selected.from_name}
                <ArrowRight size={16} />
                {selected.to_name}
                <span className="wf-note">{moment(selected.created_at)} 发起</span>
              </div>
              <Banner>
                {selected.status === 'accepted'
                  ? '接收已生效，历史经办人保持不变。'
                  : selected.status === 'expired'
                    ? '业务内容已经变更。原申请已失效，请原负责人复核后重新发起。'
                    : '本次未转移责任，仍由原负责人跟进。'}
              </Banner>
              {selected.status === 'returned' && selected.reason && (
                <div>
                  <h3>{incoming ? '我填写的退回原因' : '退回原因'}</h3>
                  <div className="wf-quote">{selected.reason}</div>
                </div>
              )}
              {selected.status === 'accepted' && incoming && selected.customer_id && (
                <button className="wf-button" onClick={() => go('P03', selected.customer_id)}>
                  打开已接收的客户档案
                </button>
              )}
            </section>
          )}
        </>
      )}
      {data && !draftMode && !selected && (
        <div className="wf-panel wf-empty">
          <strong>暂无交接申请</strong>
          <span>收到指定给你的交接后，可在这里核对摘要和待接手任务。</span>
        </div>
      )}
      {review.drawer}
    </section>
  )
}

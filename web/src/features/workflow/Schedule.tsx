import { useWorkspace } from '../../shared/workspace'
import ModelSubmission from '../ModelSubmission'
import { useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import {
  BellRing,
  CalendarCheck,
  CalendarDays,
  Check,
  ChevronLeft,
  ChevronRight,
  Clock3,
  Mail,
  MessageSquare,
  PencilLine,
  Send,
  Sparkles,
} from 'lucide-react'
import { api } from '../../shared/api'
import type { Customer, Match } from '../../shared/api'
import {
  Banner,
  ClientPicker,
  Failure,
  Heading,
  NoClient,
  ReviewPeople,
  useLoad,
  useReview,
  useUnsaved,
} from './common'
import { dateLabel, day, iso, local, moment, plus, time, toError, weekday } from './models'
import type { Appointment, Message, Task, WorkflowProps } from './models'

const tabs = [
  { id: 'reminder', text: '跟进提醒', Icon: BellRing },
  { id: 'appointment', text: '预约带看', Icon: CalendarCheck },
  { id: 'message', text: '沟通草稿', Icon: Mail },
  { id: 'communication', text: '登记沟通', Icon: MessageSquare },
] as const
type Tab = (typeof tabs)[number]['id']
type Loaded = {
  tasks: Task[]
  appointments: Appointment[]
  outbox: Message[]
  matches: Match[]
  picks: string[]
  matchError?: string
  stale?: boolean
}
const owner = (customer: Customer, user: string) => <ReviewPeople customer={customer} user={user} />

function week(stamp: string) {
  const start = new Date(stamp)
  start.setUTCDate(start.getUTCDate() - ((start.getUTCDay() + 6) % 7))
  return Array.from({ length: 7 }, (_, offset) =>
    new Date(start.getTime() + offset * 86400000).toISOString().slice(0, 10),
  )
}

function Calendar({
  data,
  now,
  stamp,
  change,
  onTask,
  onVisit,
  onRecord,
  onCancel,
  onFinish,
  locked,
}: {
  data: Loaded
  now: string
  stamp: string
  change: (value: string) => void
  onTask: (task: Task) => void
  onVisit: (item: Appointment) => void
  onCancel: (item: Appointment | Task) => void
  onFinish: (task: Task) => void
  onRecord: (item: Appointment) => void
  locked: boolean
}) {
  const [asList, setAsList] = useState(false)
  const entries = [...data.tasks, ...data.appointments]
  const date = (e: Task | Appointment) => ('due_at' in e ? e.due_at : e.start_at)
  const active = entries
    .filter((e) => asList || day(date(e)) === stamp)
    .sort((a, b) => date(a).localeCompare(date(b)))
  const [year, month] = stamp.split('-')
  const shift = (n: number) =>
    change(new Date(new Date(stamp).getTime() + n * 86400000).toISOString().slice(0, 10))
  return (
    <section className="wf-panel">
      <div className="wf-panel-header">
        <h2>{asList ? '全部日程' : year + ' 年 ' + Number(month) + ' 月'}</h2>
        <div className="wf-row tight">
          <button className="wf-button link" onClick={() => setAsList(!asList)}>
            {asList ? '按日历查看' : '看列表'}
          </button>
          {!asList && (
            <>
              <button className="wf-button link" onClick={() => change(day(now))}>
                今天
              </button>
              <button aria-label="上一周" className="wf-button link icon" onClick={() => shift(-7)}>
                <ChevronLeft size={18} />
              </button>
              <button aria-label="下一周" className="wf-button link icon" onClick={() => shift(7)}>
                <ChevronRight size={18} />
              </button>
            </>
          )}
        </div>
      </div>
      <div className="wf-pad">
        {!asList && (
          <div className="wf-week">
            {week(stamp).map((d) => (
              <button
                key={d}
                aria-pressed={stamp === d}
                aria-label={d + ' ' + weekday(d)}
                onClick={() => change(d)}
              >
                <span>{weekday(d)}</span>
                <strong>{Number(d.slice(-2))}</strong>
                <i
                  className={
                    entries.some((e) => e.status !== 'cancelled' && day(date(e)) === d) ? 'marked' : ''
                  }
                />
              </button>
            ))}
          </div>
        )}
        <div className="wf-row between wf-day">
          <strong>
            {asList ? '按时间排列' : dateLabel(stamp + 'T00:00:00+08:00') + '　' + weekday(stamp)}
          </strong>
          <span className="wf-note">共 {active.length} 项</span>
        </div>
        {active.length === 0 && (
          <div className="wf-empty">
            <CalendarDays size={25} />
            <strong>{asList ? '暂无安排' : '当天暂无安排'}</strong>
            <span className="wf-note">可选择其他日期或添加跟进提醒</span>
          </div>
        )}
        {active.map((item) => {
          const isTask = 'due_at' in item
          const late = item.status === 'pending' && Date.parse(date(item)) < Date.parse(now)
          const pending =
            item.status === 'pending' ||
            (item.status === 'scheduled' && Date.parse(date(item)) > Date.parse(now))
          return (
            <div key={item.id} className="wf-cal-item">
              <div>
                {asList && <div className="wf-note">{day(date(item)).slice(-5).replace('-', '.')}</div>}
                <strong>{time(date(item))}</strong>
                {!isTask && <div className="wf-note">{time(item.end_at)}</div>}
              </div>
              <div>
                <strong>{isTask ? item.title : item.listing_name}</strong>
                <div className="wf-note">
                  {item.customer_name}　
                  <span className="wf-id">{isTask ? item.id : item.listing_id}</span>
                </div>
                {isTask && item.requested_by_at && (
                  <div className="wf-note">客户期望 {moment(item.requested_by_at)}</div>
                )}
                {isTask && item.promised_by_at && (
                  <div className="wf-note">明确承诺 {moment(item.promised_by_at)}</div>
                )}
                {!isTask && 'requires_review' in item && item.requires_review === true && (
                  <div className="wf-gold">客户已有新回复，原预约请复核。</div>
                )}
              </div>
              <div className={'wf-status ' + (late ? 'danger' : !pending ? 'muted' : '')}>
                {item.status === 'completed'
                  ? '已完成'
                  : item.status === 'cancelled'
                    ? '已取消'
                    : late
                      ? '已逾期'
                      : isTask
                        ? '待跟进'
                        : pending
                          ? '已预约'
                          : '已到时'}
              </div>
              {pending && (
                <div className="wf-cal-actions wf-row tight">
                  {isTask && (
                    <button className="wf-button link" disabled={locked} onClick={() => onFinish(item)}>
                      <Check size={15} />
                      完成
                    </button>
                  )}
                  <button
                    className="wf-button link"
                    disabled={locked}
                    onClick={() => (isTask ? onTask(item) : onVisit(item))}
                  >
                    <PencilLine size={15} />
                    {isTask ? '修改' : '改期'}
                  </button>
                  <button
                    className="wf-button link danger"
                    disabled={locked}
                    onClick={() => onCancel(item)}
                  >
                    {isTask ? '取消提醒' : '取消预约'}
                  </button>
                </div>
              )}
              {!isTask && !pending && item.status === 'scheduled' && (
                <div className="wf-cal-actions">
                  <button className="wf-button link" disabled={locked} onClick={() => onRecord(item)}>
                    记录带看反馈
                  </button>
                </div>
              )}
            </div>
          )
        })}
        <div className="wf-row wf-note wf-legend">
          <Clock3 size={15} />
          跨日提醒按北京时间显示，取消后保留原记录。
        </div>
      </div>
    </section>
  )
}

function draftMessage(customer: Customer, matches: Match[], mode: string) {
  if (matches.length > 0)
    return (
      customer.name +
      '，您好！为您选了' +
      matches.map((m) => m.name + '（' + m.rent + ' 元/月）').join('、') +
      '。您想先了解哪一套？'
    )
  if (mode === 'replay' && customer.id === 'C-024')
    return '您好，上次说今天再确认周末看房时间。\n\n您哪天方便？我再和房东核对一下。'
  return ''
}

function AgentSchedule(props: WorkflowProps & { person: Customer }) {
  const workspace = useWorkspace()
  const { person, session, go } = props
  const now = session.now
  const [stamp, setStamp] = useState('')
  const [tab, setTab] = useState<Tab>(
    () => tabs.find((t) => t.id === props.initialAction)?.id || 'reminder',
  )
  const [editing, setEditing] = useState<Task>()
  const [moving, setMoving] = useState<Appointment>()
  const [title, setTitle] = useState(() => {
    const prefix = `verify:${person.id}:`
    if (props.initialAction?.startsWith(prefix)) {
      const note = props.initialAction.slice(prefix.length)
      return note.length > 120 ? note.slice(0, 119) + '…' : note
    }
    return workspace.examples && person.id === 'C-024' ? '确认周末看房时间' : ''
  })
  const [due, setDue] = useState(local(plus(now, 10)))
  const [requested, setRequested] = useState('')
  const [promised, setPromised] = useState('')
  const [listing, setListing] = useState('')
  const [start, setStart] = useState(day(plus(now, 1440)) + 'T10:00')
  const [duration, setDuration] = useState(30)
  const [agreement, setAgreement] = useState('')
  const [message, setMessage] = useState<string>()
  const [usePicks, setUsePicks] = useState(true)
  const [log, setLog] = useState('')
  const [dirty, setDirty] = useState<Partial<Record<Tab, boolean>>>({})
  const [suggesting, setSuggesting] = useState(false)
  const [suggested, setSuggested] = useState(false)
  const [validation, setValidation] = useState('')
  const [after, setAfter] = useState('')
  const needsMatch = tab === 'appointment' || tab === 'message'
  const request = useLoad<Loaded>(
    person.id + '-' + person.version + '-' + now + '-' + needsMatch,
    async () => {
      async function findMatches(): Promise<{ items: Match[]; error?: string }> {
        if (!needsMatch) return { items: [] }
        try {
          return await api('/matches/preview', 'POST', {
            customer_id: person.id,
            version: person.version,
          })
        } catch (err) {
          return { items: [], error: toError(err) }
        }
      }
      const [tasks, appointments, outbox, matched, selected] = await Promise.all([
        api<Task[]>('/tasks'),
        api<Appointment[]>('/appointments'),
        api<Message[]>('/outbox'),
        findMatches(),
        api<{ listing_ids: string[]; stale?: boolean }>('/recommendation-lists/' + person.id),
      ])
      return {
        tasks: tasks.filter((t) => t.customer_id === person.id),
        appointments: appointments.filter((t) => t.customer_id === person.id),
        outbox: outbox.filter((t) => t.customer_id === person.id),
        matches: matched.items.filter((m) => m.group === 'fit'),
        picks: selected.listing_ids,
        matchError: matched.error,
        stale: selected.stale,
      }
    },
  )
  const { data } = request
  const focusTime =
    data?.tasks.find((t) => t.id === props.initialAction)?.due_at ||
    data?.appointments.find((a) => a.id === props.initialAction)?.start_at
  function changed() {
    setDirty((v) => ({ ...v, [tab]: true }))
    setValidation('')
  }
  function clearForm(which: Tab = tab) {
    if (which === 'reminder') {
      setEditing(undefined)
      setRequested('')
      setPromised('')
      setTitle('')
      setDue(local(plus(now, 10)))
    }
    if (which === 'appointment') {
      setMoving(undefined)
      setAgreement('')
      setListing('')
    }
    if (which === 'message') {
      setMessage('')
      setSuggested(false)
      setUsePicks(false)
    }
    if (which === 'communication') setLog('')
    setDirty((v) => ({ ...v, [which]: false }))
    setValidation('')
  }
  const review = useReview(props, () => {
    request.reload()
    if (after) {
      setStamp(after)
      clearForm()
    }
    setAfter('')
  })
  const locked = review.blocked || request.loading || suggesting
  const hasInput = Object.values(dirty).some(Boolean)
  useUnsaved(hasInput)
  const allowChange = (which?: Tab) =>
    !(which ? dirty[which] : hasInput) || window.confirm('当前有未提交的内容。确认放弃这些输入？')
  const pick = (c: Customer) => {
    if (allowChange()) go('P06', c.id)
  }
  const selected = data?.matches.filter((m) => data.picks.includes(m.id)) || []
  const hasStale = Boolean(data && (data.stale || data.picks.length !== selected.length))
  const selectedId = listing || (hasStale ? '' : selected[0]?.id || data?.matches[0]?.id || '')
  const body =
    message ??
    (usePicks && data?.stale
      ? ''
      : draftMessage(person, usePicks ? selected : [], workspace.examples ? session.mode : 'manual'))
  const visitListing = data?.matches.find((m) => m.id === selectedId)
  const user = session.user.name
  const people = owner(person, user)
  async function suggest() {
    if (locked || !allowChange('message')) return
    setSuggesting(true)
    setValidation('')
    try {
      const result = await api<{ suggestion: string }>('/suggestions', 'POST', {
        customer_id: person.id,
        kind: 'follow_up',
      })
      setMessage(result.suggestion)
      setSuggested(true)
      changed()
    } catch (err) {
      setValidation(toError(err))
    } finally {
      setSuggesting(false)
    }
  }
  function run(
    action: string,
    payload: object,
    title: string,
    approve: string,
    scope: string,
    details: ReactNode,
    success: string,
    nextStamp = '',
  ) {
    setValidation('')
    setAfter(nextStamp)
    void review.start({ action, payload, customer: person, title, approve, scope, details, success })
  }
  function handleTaskChange(task: Task) {
    if (!allowChange('reminder')) return
    clearForm('reminder')
    setTab('reminder')
    setTitle(task.title)
    setEditing(task)
    setDue(local(task.due_at))
    setRequested(local(task.requested_by_at || ''))
    setPromised(local(task.promised_by_at || ''))
  }
  function handleVisitChange(item: Appointment) {
    if (!allowChange('appointment')) return
    clearForm('appointment')
    setTab('appointment')
    setMoving(item)
    setStart(local(item.start_at))
    setListing(item.listing_id)
    setDuration(Math.round((Date.parse(item.end_at) - Date.parse(item.start_at)) / 60000))
  }
  function confirmExisting(item: Task | Appointment, finish = false) {
    const isTask = 'due_at' in item
    const what = finish ? '完成提醒' : isTask ? '取消提醒' : '取消预约'
    run(
      finish ? 'task.complete' : isTask ? 'task.cancel' : 'appointment.cancel',
      isTask ? { task_id: item.id } : { appointment_id: item.id },
      what,
      '确认' + what,
      isTask ? '只更新此提醒的状态，不会登记沟通或发出消息。' : '只取消这一笔演示日程，不会联系客户。',
      <>
        {people}
        <div className="wf-quote">
          {isTask ? item.title : item.listing_name}　{item.id}
          <br />
          {moment(isTask ? item.due_at : item.start_at)}
        </div>
      </>,
      (isTask ? '提醒' : '预约') + (finish ? '已完成' : '已取消'),
    )
  }
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!data || locked) return
    if (tab === 'reminder') {
      if (!title.trim() || !due) {
        setValidation('请填写提醒事项和到期时间。')
        return
      }
      const label = editing ? '修改提醒' : '创建提醒'
      run(
        editing ? 'task.update' : 'task.create',
        {
          task_id: editing?.id,
          title: title.trim(),
          due_at: iso(due),
          requested_by_at: iso(requested) || null,
          promised_by_at: iso(promised) || null,
        },
        label,
        '确认' + label,
        '仅更新站内提醒，不会预约或发消息。',
        <>
          {people}
          <div className="wf-quote">{title.trim()}</div>
          {editing && (
            <div className="wf-note">
              原期限　{moment(editing.due_at)}　{editing.id}
            </div>
          )}
          <TimeCard from={iso(due)} caption="内部到期时间" />
          {requested && <div>客户期望　{moment(iso(requested))}</div>}
          {promised && <div>明确承诺　{moment(iso(promised))}</div>}
        </>,
        editing ? '提醒已更新' : '已创建站内提醒',
        due.slice(0, 10),
      )
    }
    if (tab === 'message' || tab === 'communication') {
      const send = tab === 'message'
      const text = (send ? body : log).trim()
      if (!text) {
        setValidation('请先填写' + (send ? '消息正文。' : '已发生的沟通内容。'))
        return
      }
      if (send && hasStale && usePicks) {
        setValidation('推荐清单已变化，请先返回房源匹配核对。')
        return
      }
      const payload =
        send && usePicks && selected.length ? { text, listing_ids: selected.map((m) => m.id) } : { text }
      run(
        send ? 'message.send' : 'communication.create',
        payload,
        send ? '核对沟通草稿' : '核对沟通记录',
        send ? '写入模拟发件箱' : '确认登记沟通',
        send
          ? '只记录这条模拟消息，不会联系真实客户或创建预约。'
          : '仅登记本次沟通，不会发送消息或完成提醒。',
        <>
          {people}
          <div>
            记录位置　{send ? '模拟发件箱' : '客户历史'}　{moment(now)}
          </div>
          {!!person.history.length && (
            <div className="wf-spaced">
              <strong>近期记录</strong>
              <div className="wf-quote">{person.history.at(-1)?.text}</div>
            </div>
          )}
          <div className="wf-spaced">
            <strong>{send ? '本次消息' : '沟通内容'}</strong>
            <div className="wf-quote message">{text}</div>
          </div>
        </>,
        send ? '已写入模拟发件箱' : '已登记沟通',
        day(now),
      )
    }
    if (tab === 'appointment') {
      if (!visitListing || !start || !agreement.trim()) {
        setValidation('请选择符合房源，并填写客户已确认的具体时间和依据。')
        return
      }
      const from = iso(start)
      const end = iso(local(plus(from, duration)))
      const payload = {
        ...(moving ? { appointment_id: moving.id } : { listing_id: selectedId }),
        start_at: from,
        end_at: end,
        agreement: agreement.trim(),
      }
      const label = moving ? '模拟改期' : '模拟预约'
      run(
        moving ? 'appointment.reschedule' : 'appointment.create',
        payload,
        '确认' + label,
        '确认' + label,
        '仅写入演示日程，不会向客户发送消息。',
        <>
          {moving && (
            <div className="wf-note">
              原预约　{moment(moving.start_at)} 至 {time(moving.end_at)}
            </div>
          )}
          <TimeCard
            from={from}
            end={end}
            title={visitListing.name}
            code={visitListing.id}
            caption={'经纪人排期 ' + duration + ' 分钟'}
          />
          {people}
          <div className="wf-rule" />
          <div className="wf-spaced">
            <strong>客户确认依据</strong>
            <div className="wf-quote">{agreement.trim()}</div>
          </div>
          <div className="wf-note">客户确认开始时间，结束时刻根据排期计算。提交时将复核冲突。</div>
        </>,
        visitListing.name + (moving ? '已改期' : '已登记模拟预约'),
        start.slice(0, 10),
      )
    }
  }
  const past = person.history.at(-1)
  return (
    <section className="wf-page">
      <Heading title="跟进日程" caption={workspace.store + '　 /　' + user + '　 /　北京时间'}>
        <div className="wf-picker">
          <ClientPicker customer={person} customers={props.customers} onSelect={pick} />
        </div>
        <button
          className="wf-button"
          onClick={() => {
            if (allowChange()) go('P07', person.id)
          }}
        >
          带看记录
        </button>
      </Heading>
      {review.alert}
      {request.error && <Failure error={request.error} retry={request.reload} />}
      {!data && request.loading && <Banner>正在核对日程和推荐资格…</Banner>}
      {data && (
        <div className="wf-duo wf-schedule">
          <div className="wf-body">
            <Calendar
              data={data}
              now={now}
              stamp={stamp || day(focusTime || now)}
              change={setStamp}
              onTask={handleTaskChange}
              onVisit={handleVisitChange}
              onRecord={(a) => {
                if (allowChange()) go('P07', person.id, a.id)
              }}
              onCancel={confirmExisting}
              onFinish={(task) => confirmExisting(task, true)}
              locked={locked}
            />
            {data.outbox.length > 0 && (
              <section className="wf-panel">
                <div className="wf-panel-header">
                  <h2>模拟发件箱</h2>
                  <span className="wf-note">{data.outbox.length} 条</span>
                </div>
                <div className="wf-pad wf-spaced">
                  {[...data.outbox]
                    .sort((a, b) => b.sent_at.localeCompare(a.sent_at))
                    .map((m) => (
                      <div key={m.id} className="wf-quote message">
                        <span className="wf-note">
                          {moment(m.sent_at)}　{m.customer_name}
                        </span>
                        <div>{m.text}</div>
                      </div>
                    ))}
                </div>
              </section>
            )}
          </div>
          <section className="wf-panel wf-pad wf-body">
            <div className="wf-row between">
              <div className="wf-row">
                <h2>{person.name}</h2>
                <span className="wf-id">{person.id}</span>
              </div>
              <span className="wf-note">{person.stage}</span>
            </div>
            <div className="wf-tabs" aria-label="跟进方式">
              {tabs.map(({ id, text }) => (
                <button
                  key={id}
                  disabled={locked}
                  aria-pressed={id === tab}
                  onClick={() => {
                    setTab(id)
                    setValidation('')
                  }}
                >
                  {text}
                </button>
              ))}
            </div>
            <form className="wf-body" onSubmit={submit} onChange={changed}>
              {((editing && tab === 'reminder') || (moving && tab === 'appointment')) && (
                <div className="wf-row between">
                  <span className="wf-status warn">
                    {tab === 'reminder' ? '修改提醒 ' + editing?.id : '预约改期 ' + moving?.id}
                  </span>
                  <button
                    type="button"
                    className="wf-button link"
                    onClick={() => {
                      if (allowChange(tab)) clearForm()
                    }}
                  >
                    取消修改
                  </button>
                </div>
              )}
              {tab === 'reminder' && (
                <>
                  <label className="wf-label">
                    <span>提醒事项</span>
                    <input
                      required
                      className="wf-input"
                      value={title}
                      onChange={(e) => setTitle(e.target.value)}
                      maxLength={120}
                      placeholder="如确认周末看房时间"
                    />
                  </label>
                  <label className="wf-label">
                    <span>内部到期时间</span>
                    <input
                      required
                      type="datetime-local"
                      className="wf-input"
                      min={local(plus(now, 1))}
                      value={due}
                      onChange={(e) => setDue(e.target.value)}
                    />
                  </label>
                  <details
                    open={Boolean(editing && (editing.requested_by_at || editing.promised_by_at))}
                    className="wf-times"
                  >
                    <summary>客户期望与经纪人承诺（可选）</summary>
                    <label className="wf-label">
                      <span>客户期望回复时间</span>
                      <input
                        type="datetime-local"
                        className="wf-input"
                        value={requested}
                        onChange={(e) => setRequested(e.target.value)}
                      />
                    </label>
                    <label className="wf-label">
                      <span>已明确承诺的时间</span>
                      <input
                        type="datetime-local"
                        className="wf-input"
                        value={promised}
                        onChange={(e) => setPromised(e.target.value)}
                      />
                    </label>
                  </details>
                  <Banner>提醒只在站内生效。客户尚未确认看房时段时，请先跟进。</Banner>
                </>
              )}
              {tab === 'appointment' && (
                <>
                  {(hasStale || !data.matches.length) && (
                    <Banner kind="warn">
                      {data.matchError || '请先核实房源资格。'}
                      <button
                        type="button"
                        className="wf-button link"
                        onClick={() => {
                          if (allowChange()) go('P05', person.id)
                        }}
                      >
                        返回房源匹配
                      </button>
                    </Banner>
                  )}
                  <label className="wf-label">
                    <span>符合条件的房源</span>
                    <select
                      required
                      className="wf-input"
                      value={selectedId}
                      disabled={Boolean(moving)}
                      onChange={(e) => {
                        setListing(e.target.value)
                        setAgreement('')
                      }}
                    >
                      {!visitListing && (
                        <option value={selectedId} disabled>
                          {data.matches.length && !moving ? '请重新选择房源' : '无可用房源'}
                        </option>
                      )}
                      {data.matches.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.name}　{m.id}　{m.rent} 元/月
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="wf-label">
                    <span>客户确认的开始时间</span>
                    <input
                      required
                      type="datetime-local"
                      className="wf-input"
                      min={local(now)}
                      value={start}
                      onChange={(e) => setStart(e.target.value)}
                    />
                  </label>
                  <label className="wf-label">
                    <span>经纪人安排时长</span>
                    <select
                      className="wf-input"
                      value={duration}
                      onChange={(e) => setDuration(Number(e.target.value))}
                    >
                      {[15, 30, 45, 60, 90, 120].map((n) => (
                        <option key={n} value={n}>
                          {n} 分钟
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="wf-label">
                    <span>客户确认依据</span>
                    <textarea
                      required
                      className="wf-input"
                      value={agreement}
                      onChange={(e) => setAgreement(e.target.value)}
                      maxLength={600}
                      placeholder={
                        '填写客户明确同意的原话，需包含' +
                        (visitListing?.name || '楼盘名') +
                        '和开始时间（' +
                        (start.slice(11) || '时:分') +
                        '）。'
                      }
                    />
                  </label>
                  <Banner kind="warn">仅填写模拟客户明确同意的房源和时间。每套房源需单独确认。</Banner>
                </>
              )}
              {tab === 'message' && (
                <>
                  {past && (
                    <div className="wf-spaced">
                      <span className="wf-note">近期记录　{moment(past.at)}</span>
                      <div className="wf-quote">{past.text}</div>
                    </div>
                  )}
                  {(data.picks.length > 0 || data.stale) && (
                    <label className="wf-row">
                      <input
                        type="checkbox"
                        disabled={suggesting}
                        checked={usePicks}
                        onChange={(e) => {
                          if (message && !allowChange('message')) return
                          setUsePicks(e.target.checked)
                          setMessage(undefined)
                          setSuggested(false)
                        }}
                      />
                      {data.stale ? '使用原推荐清单（已失效）' : '附带已选推荐 ' + data.picks.join('、')}
                    </label>
                  )}
                  {hasStale && usePicks && (
                    <Banner kind="warn">
                      {data.matchError || '清单中有房源已不符合。'}
                      <button
                        className="wf-button link"
                        type="button"
                        onClick={() => {
                          if (allowChange()) go('P05', person.id)
                        }}
                      >
                        重新筛选
                      </button>
                    </Banner>
                  )}
                  <div className="wf-row between">
                    <label htmlFor="wf-draft">
                      消息正文　
                      {((message === undefined && body) || suggested) && (
                        <small className="wf-ok">
                          {suggested ? '本地规则草稿' : '参考草稿'} · 可编辑
                        </small>
                      )}
                    </label>
                    {((!data.picks.length && !data.stale) || !usePicks) && (
                      <button
                        type="button"
                        className="wf-button link"
                        disabled={locked}
                        onClick={suggest}
                      >
                        <Sparkles size={16} />
                        {suggesting ? '整理中…' : '根据档案起草'}
                      </button>
                    )}
                  </div>
                  <textarea
                    id="wf-draft"
                    disabled={suggesting}
                    required
                    rows={5}
                    className="wf-input"
                    value={body}
                    onChange={(e) => {
                      setMessage(e.target.value)
                      setSuggested(false)
                    }}
                    placeholder="输入希望发送给客户的内容"
                    maxLength={1000}
                  />
                  <Banner kind="warn">只写入模拟发件箱，不会联系真实客户。</Banner>
                  <ModelSubmission
                    task="follow_up"
                    materials={[{ label: '当前沟通草稿', text: body }]}
                    listings={data.matches}
                    disabled={locked || (usePicks && hasStale)}
                  />
                </>
              )}
              {tab === 'communication' && (
                <>
                  <label className="wf-label">
                    <span>本次沟通记录</span>
                    <textarea
                      required
                      rows={5}
                      className="wf-input"
                      value={log}
                      onChange={(e) => setLog(e.target.value)}
                      placeholder="登记已经发生的沟通内容与来源"
                      maxLength={1000}
                    />
                  </label>
                  <div className="wf-note">登记时间　{moment(now)}　北京时间</div>
                  <Banner>登记后将计为已跟进。需求变动请到客户档案另行核对。</Banner>
                </>
              )}
              {validation && <Banner kind="danger">{validation}</Banner>}
              <button
                type="submit"
                className="wf-button primary"
                disabled={
                  locked ||
                  (tab === 'appointment' && !visitListing) ||
                  (tab === 'message' && usePicks && hasStale)
                }
              >
                {tab === 'message' ? <Send size={16} /> : <CalendarDays size={17} />}
                {tab === 'message'
                  ? '审核消息'
                  : tab === 'communication'
                    ? '核对沟通记录'
                    : tab === 'reminder'
                      ? editing
                        ? '核对提醒修改'
                        : '核对跟进提醒'
                      : moving
                        ? '审核改期'
                        : '审核预约'}
              </button>
            </form>
          </section>
        </div>
      )}
      {review.drawer}
    </section>
  )
}

function TimeCard({
  from,
  end,
  title,
  code,
  caption,
}: {
  from: string
  end?: string
  title?: string
  code?: string
  caption: string
}) {
  return (
    <div className="wf-time-card wf-spaced">
      <div className="wf-row between">
        {dateLabel(from, true)}　{weekday(day(from))}
        <span>{code}</span>
      </div>
      <div className="wf-row between">
        <strong>
          {time(from)}
          {end && ' — ' + time(end)}
        </strong>
        <b>{title}</b>
      </div>
      <div className="wf-row between">
        北京时间<span>{caption}</span>
      </div>
    </div>
  )
}

export default function Schedule(props: WorkflowProps) {
  const person = props.customer || props.customers[0]
  return person ? (
    <AgentSchedule key={person.id} {...props} person={person} />
  ) : (
    <NoClient go={props.go} />
  )
}

import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { App, Button } from 'antd'
import { Plus, Sparkles, ChevronRight, PencilLine, CalendarClock, Cpu } from 'lucide-react'
import {
  type Appointment,
  type Customer,
  type Draft,
  type Go,
  type Handoff,
  type Session,
  type Task,
  read,
  stamp,
  api,
  dayTime,
} from '../shared/api'
import { Heading, DraftBadge, LinkButton, Busy, Mode } from '../shared/ui'
import { useWorkspace } from '../shared/workspace'
type Entry = {
  id: string
  cid?: string
  title: string
  at: string
  kind: string
  status: string
  name: string
  mode?: string
}
export default function Workbench({
  session,
  customers,
  go,
  all,
  showModels,
}: {
  session: Session
  customers: Customer[]
  go: Go
  all: boolean
  showModels: boolean
}) {
  const [tab, setTab] = useState(all ? '待处理' : '优先任务'),
    [chosen, setChosen] = useState('')
  const task = useQuery({ queryKey: ['/tasks'], queryFn: read<Task[]>('/tasks') })
  const appointments = useQuery({
    queryKey: ['/appointments'],
    queryFn: read<Appointment[]>('/appointments'),
  })
  const drafts = useQuery({
    queryKey: ['/drafts'],
    queryFn: read<(Draft & { name?: string })[]>('/drafts'),
  })
  const hands = useQuery({ queryKey: ['/handoffs'], queryFn: read<Handoff[]>('/handoffs') })
  const { message, modal } = App.useApp()
  const { examples } = useWorkspace()
  const error = task.error || appointments.error || drafts.error || hands.error
  if (error)
    return (
      <Busy
        error={error}
        retry={() => {
          ;[task, appointments, drafts, hands].forEach((q) => void q.refetch())
        }}
      />
    )
  if (!task.data || !appointments.data || !drafts.data || !hands.data) return <Busy />
  const now = stamp(session.now),
    day = now.slice(0, 10),
    hour = Number(now.slice(11, 13)),
    today = (at: string) => stamp(at).startsWith(day)
  const pending: Entry[] = task.data
    .filter((t) => t.status === 'pending')
    .map((t) => ({
      id: t.id,
      cid: t.customer_id,
      title: t.title,
      at: t.due_at,
      name: t.customer_name,
      kind: 'task',
      status: stamp(t.due_at) < now ? '已逾期' : '待跟进',
    }))
    .sort((a, b) => a.at.localeCompare(b.at))
  const soon = pending.filter((t) => today(t.at)),
    late = pending.filter((t) => t.status === '已逾期')
  const visits: Entry[] = appointments.data
    .filter((a) => a.status === 'scheduled' && stamp(a.end_at) > now)
    .map((a) => ({
      id: a.id,
      cid: a.customer_id,
      name: a.customer_name,
      at: a.start_at,
      title: a.listing_name + ' · 预约带看',
      status: '已预约',
      kind: 'visit',
    }))
  const open: Entry[] = drafts.data.map((d) => ({
    id: d.id,
    cid: d.customer_id || undefined,
    at: d.created_at,
    name: customers.find((c) => c.id === d.customer_id)?.name || d.name || '新客户',
    kind: 'draft',
    mode: d.mode,
    title: d.text || '手工录入的需求',
    status: '待审核',
  }))
  const incoming: Entry[] = hands.data
    .filter((h) => h.status === 'pending' && session.user.id === h.to_id)
    .map((h) => ({
      id: h.id,
      name: h.customer_name,
      at: h.created_at,
      title: h.from_name + ' 发起的交接',
      status: '待接手',
      kind: 'handoff',
    }))
  const lin = examples && customers.find((c) => c.id === 'C-024')
  const example: Entry[] =
    lin &&
    !pending.some((t) => t.cid === lin.id) &&
    !task.data.some((t) => t.customer_id === lin.id) &&
    lin.version === 2
      ? [
          {
            id: 'advice',
            cid: lin.id,
            name: lin.name,
            at: '2026-12-25T09:30:00+08:00',
            title: '核实周末看房时间',
            kind: 'advice',
            status: '跟进建议',
          },
        ]
      : []
  const queue = [...pending, ...example, ...visits].sort((a, b) => a.at.localeCompare(b.at))
  const items = (
    {
      今日待跟进: soon,
      已逾期: late,
      今日带看: visits.filter((t) => today(t.at)),
      待审核草稿: open,
      待接手: incoming,
      按时间: queue,
      待处理: [...pending, ...visits, ...open, ...incoming],
    } as Record<string, Entry[]>
  )[tab] || [...queue, ...incoming, ...open]
  const row =
    items.find((t) => t.id === chosen) || items.find((t) => examples && t.cid === 'C-024') || items[0]
  const picked = customers.find((c) => c.id === row?.cid)
  const date = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: 'long',
    day: 'numeric',
    weekday: 'short',
  }).format(new Date(session.now))
  const cards = [
    ['今日待跟进', soon.length, soon.length ? '按到期时间排列' : '今日暂无到期任务'],
    ['已逾期', late.length, late.length ? '请优先安排跟进' : '暂无逾期'],
    ['今日带看', visits.filter((t) => today(t.at)).length, '按预约时间查看'],
    ['待审核草稿', open.length, '核对后才写入档案'],
  ] as const
  function change(key: string) {
    setChosen('')
    setTab(key)
  }
  function enter(r: Entry) {
    if (r.kind === 'draft') go('P04', r.cid, 'draft:' + r.id)
    else if (r.kind === 'handoff') go('P08', undefined, r.id)
    else go('P06', r.cid, r.kind === 'advice' ? 'reminder' : r.id)
  }
  function discard(r: Entry) {
    modal.confirm({
      title: '拒绝这份草稿？',
      content: '原档案不变，拒绝后不能再编辑本稿。',
      okText: '确认拒绝',
      cancelText: '返回',
      async onOk() {
        try {
          await api('/drafts/' + r.id + '/reject', 'POST', {
            revision: drafts.data?.find((d) => d.id === r.id)?.revision,
          })
          await drafts.refetch()
        } catch (e) {
          message.error((e as Error).message)
        }
      },
    })
  }
  return (
    <>
      <Heading
        title={
          all
            ? '我的待办'
            : session.user.name +
              '，' +
              (hour < 11 ? '早上好' : hour < 13 ? '中午好' : hour < 18 ? '下午好' : '晚上好')
        }
        desc={
          <>
            {date}　 /　 {now.slice(11)} 演示时间　 /　 {late.length} 项跟进已逾期
          </>
        }
        actions={
          <>
            {showModels && (
              <Button icon={<Cpu size={17} />} onClick={() => go('models', undefined, 'requirements')}>
                真实模型提取
              </Button>
            )}
            <Button type="primary" icon={<Plus size={19} />} onClick={() => go('P04')}>
              新建客户需求
            </Button>
          </>
        }
      />
      <div className="stats">
        {cards.map(([key, n, desc]) => (
          <button
            key={key}
            className={(key === tab ? 'selected ' : '') + (key === '已逾期' && n ? 'red' : '')}
            onClick={() => change(key)}
          >
            <strong>{n}</strong>
            <span>
              <b>{key}</b>
              <small>{desc}</small>
            </span>
          </button>
        ))}
      </div>
      {all && (
        <div className="tabBar">
          {['待处理', '按时间', '待接手', '待审核草稿'].map((v) => (
            <button onClick={() => change(v)} aria-pressed={v === tab} key={v}>
              {v}
              {v === '待接手' && ' ' + incoming.length}
            </button>
          ))}
        </div>
      )}
      <div className="homeGrid">
        <section className="panel">
          <div className="between panelTop">
            <h2>{tab}</h2>
            {!all && (
              <LinkButton onClick={() => go('tasks')}>
                全部待办　{pending.length + open.length + incoming.length + visits.length}
              </LinkButton>
            )}
          </div>
          <div className="taskGrid colNames">
            <span>时间</span>
            <span>客户</span>
            <span>跟进事项</span>
            <span>状态</span>
          </div>
          {items.map((t) => (
            <button
              key={t.id}
              className={'taskGrid row ' + (row?.id === t.id ? 'chosen' : '')}
              onClick={() => setChosen(t.id)}
            >
              <span className="num">
                {today(t.at) ? stamp(t.at).slice(11) : dayTime(t.at).slice(0, 5)}
              </span>
              <b>{t.name}</b>
              <span>
                {t.mode === 'live' && '真实模型 · '}
                {t.title}
              </span>
              <strong
                className={t.status === '已逾期' ? 'red' : t.kind === 'advice' ? 'bronze' : 'green'}
              >
                {t.status}
              </strong>
              <ChevronRight size={16} />
            </button>
          ))}
          {!items.length && <div className="empty">暂无{tab}记录</div>}
        </section>
        <aside className="advice">
          <div className="between">
            <h3>
              <Sparkles size={19} /> {row?.kind === 'draft' ? '草稿核对' : '跟进建议'}
            </h3>
            {row?.mode ? (
              <Mode mode={row.mode} />
            ) : (
              examples && row?.cid === 'C-024' && session.mode === 'replay' && <DraftBadge />
            )}
          </div>
          {row ? (
            <>
              <h2>
                {row.name} <small>{row.cid}</small>
              </h2>
              <p className="sub">
                {row.cid === 'C-024' && row.kind === 'advice'
                  ? '“周末可能有时间看房，周五才能确定。”'
                  : row.title}
              </p>
              {row.kind === 'advice' ? (
                <>
                  <b>建议先询问时段，再联系房东。</b>
                  <blockquote>
                    您好，上次说今天再确认周末看房时间。您哪天方便？我再和房东核对一下。
                  </blockquote>
                  <p className="hint">尚未发送，未创建预约或提醒。</p>
                  <Button icon={<CalendarClock size={16} />} onClick={() => enter(row)}>
                    创建周五提醒
                  </Button>
                </>
              ) : row.kind === 'draft' ? (
                <p>核对原话和选中的字段，确认后才会写入客户档案。</p>
              ) : (
                <p>核对{row.kind === 'handoff' ? '待接手摘要' : '任务和客户信息'}后再继续。</p>
              )}
              <div className="adviceActions">
                {picked && (
                  <button className="text-link" onClick={() => go('P03', picked.id)}>
                    客户档案
                  </button>
                )}
                {row.kind === 'draft' && <Button onClick={() => discard(row)}>拒绝</Button>}
                <Button
                  type="primary"
                  icon={<PencilLine size={16} />}
                  onClick={() => (row.kind === 'advice' ? go('P06', row.cid, 'message') : enter(row))}
                >
                  {row.kind === 'draft'
                    ? '继续审核'
                    : row.kind === 'handoff'
                      ? '查看交接'
                      : row.kind === 'advice'
                        ? '核对沟通草稿'
                        : '处理任务'}
                </Button>
              </div>
              {picked && <LinkButton onClick={() => go('P04', picked.id)}>核对需求</LinkButton>}
            </>
          ) : (
            <p>选择一项任务查看下一步，或到客户档案查看需求。</p>
          )}
        </aside>
      </div>
    </>
  )
}

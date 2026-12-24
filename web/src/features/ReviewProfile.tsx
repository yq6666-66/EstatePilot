import { useState, Fragment, useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'
import { App, Alert, Button, Checkbox, Input, Modal, Select } from 'antd'
import {
  Check,
  Info,
  MessageSquareText,
  Pencil,
  PencilLine,
  Sparkles,
  Clock3,
  ArrowRight,
} from 'lucide-react'
import {
  type Customer,
  type Draft,
  type Example,
  type Go,
  type Profile,
  type Preview,
  type Session,
  api,
  preview,
  read,
  dayTime,
  money,
  stamp,
} from '../shared/api'
import { Heading, DraftBadge, Badge, Review, Busy } from '../shared/ui'
import { blank, describe, keys, labels, hasChange, mergeSelected, type Key } from './profile'
import { FieldEditor } from './FieldEditor'
import { useWorkspace } from '../shared/workspace'
type Editable = Draft & { name?: string; selected?: Key[] }
type Source = { id: string; text: string; pending: string[]; occurred_at: string }
const paths: Record<string, string> = {
  budget: '月租',
  rooms: '户型',
  cat: '携猫',
  commute: '通勤',
  destination: '目的地',
  exception: '预算例外',
  deadline: '任务期限',
  all: '影响范围待核实',
}
export default function ReviewProfile({
  customer: c,
  session,
  go,
  refresh,
  action,
}: {
  customer: Customer | null
  session: Session
  go: Go
  refresh: () => void
  action?: string
}) {
  const examples = useQuery({ queryKey: ['/examples'], queryFn: read<Example[]>('/examples') })
  const sourcePath = '/customers/' + c?.id + '/sources'
  const sources = useQuery({ queryKey: [sourcePath], queryFn: read<Source[]>(sourcePath), enabled: !!c })
  const base = c?.profile || blank
  const [d, setD] = useState<Editable | null>(null)
  const [name, setName] = useState(c?.name || ''),
    [raw, setRaw] = useState<string | null>(null),
    [busy, setBusy] = useState(false)
  const [sel, select] = useState<Key[]>([]),
    [focus, choose] = useState<Key | null>(null),
    [edit, editing] = useState<Key | null>(null)
  const [check, setCheck] = useState<Preview | null>(null),
    [topic, setTopic] = useState(''),
    [error, setError] = useState('')
  const [register, showRegister] = useState(false),
    [affected, affect] = useState(['all']),
    [reason, setReason] = useState('')
  const [source, sourceId] = useState<string | null>(null),
    [decide, setDecide] = useState(false)
  const { message } = App.useApp()
  const manual = action === 'manual' || session.mode === 'manual'
  const workspace = useWorkspace()
  const text =
    raw ??
    (manual
      ? ''
      : examples.data?.find(
          (v) =>
            v.id ===
            (!c
              ? 'first'
              : workspace.examples && c.id === 'C-024'
                ? c.profile.max_rent
                  ? 'metro'
                  : 'update'
                : 'none'),
        )?.text || '')
  const prof = d?.profile || blank
  const merged = mergeSelected(base, prof, sel)
  const replay = d?.mode === 'replay'
  const changes = keys.filter((k) => !!d?.evidence[k] || hasChange(prof, base, k))
  const [expand, setExpand] = useState(false)
  const rows = expand || !replay ? keys : changes
  const active = focus ? d?.evidence[focus] || '' : ''
  const pending = sources.data?.filter((x) => x.pending.length > 0) || []
  const src = pending.find((x) => x.id === source)
  const [saving, saveDraft] = useState(false)
  function init(row: Editable) {
    const changed = keys.filter((k) => hasChange(row.profile, base, k))
    setD(row)
    setRaw(row.text)
    setName(row.name || c?.name || '')
    select(row.selected ?? changed.filter((k) => k !== 'exception'))
    choose(row.profile.exception ? 'exception' : changed[0] || null)
    editing(null)
    setError('')
  }
  useEffect(() => {
    if (action?.startsWith('draft:')) {
      let alive = true
      api<Editable>('/drafts/' + action.slice(6))
        .then((r) => {
          if (alive) init(r)
        })
        .catch((e) => {
          if (alive) setError(e.message)
        })
      return () => {
        alive = false
      }
    }
  }, [action])
  async function load(mode: string) {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      const item = await api<Editable>('/drafts', 'POST', { mode, text, customer_id: c?.id })
      init({ ...item, name })
      refresh()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  function toggle(k: Key, on: boolean) {
    if (k === 'exception' && on && prof.exception && !merged.max_rent) {
      message.warning('请先选入通常上限')
      return
    }
    select((old) =>
      on
        ? [...new Set([...old, k])]
        : old.filter((x) => x !== k && (k !== 'max_rent' || x !== 'exception')),
    )
  }
  function apply(p: Profile, k: Key) {
    if (!d) return
    setD({ ...d, profile: p })
    toggle(k, true)
    editing(null)
    choose(k)
    if (k === 'max_rent' && !p.max_rent) select((prev) => prev.filter((f) => f !== 'exception'))
    setError('')
  }
  async function persist() {
    if (!d) return
    saveDraft(true)
    try {
      const saved = await api<Editable>('/drafts/' + d.id, 'PATCH', {
        revision: d.revision,
        profile: prof,
        name,
        selected: sel,
      })
      setD(saved)
      refresh()
      message.success('已暂存，可从工作台的待审核草稿继续')
    } catch (e) {
      setError((e as Error).message)
    } finally {
      saveDraft(false)
    }
  }
  async function inspect(kind: string) {
    if (kind === 'profile.save' && !name.trim()) {
      setError('请填写虚构客户称呼。')
      return
    }
    const payload =
      kind === 'profile.save'
        ? { text: d?.text, name, profile: merged, draft_id: d?.id, source_ids: src ? [src.id] : [] }
        : kind === 'source.register'
          ? { text, occurred_at: session.now, affected_paths: affected }
          : { source_id: src?.id, reason, decision: 'unchanged', paths: src?.pending }
    try {
      setBusy(true)
      setError('')
      const value = await preview(kind, c, payload)
      showRegister(false)
      setDecide(false)
      setTopic(kind)
      setCheck(value)
    } catch (e) {
      const msg = (e as Error).message
      setError(msg)
      message.warning(msg)
    } finally {
      setBusy(false)
    }
  }
  const stale = d && d.version !== (c?.version || 0)
  const nameField = !c && (
    <label className="nameField">
      客户称呼
      <Input
        maxLength={40}
        placeholder="输入虚构称呼，例如叶女士"
        value={name}
        onChange={(e) => setName(e.target.value)}
      />
    </label>
  )
  if (examples.isPending) return <Busy />
  const sourceNum = (c?.history.length || 0) + 1
  const current = d?.text || ''
  const idx = active ? current.indexOf(active) : -1
  function returnToInput() {
    setD(null)
    setError('')
    setExpand(false)
    editing(null)
    setRaw(null)
    choose(null)
  }
  return (
    <>
      <Heading
        title={c ? c.name + ' · 需求核对' : '新建客户需求'}
        code={c?.id}
        desc={
          '住宅租赁　 /　 ' +
          (c ? '档案 v' + c.version : '首次咨询') +
          '　 /　 ' +
          stamp(session.now).slice(0, 10)
        }
        actions={
          d ? (
            <Button disabled={!!edit} icon={<PencilLine size={16} />} onClick={returnToInput}>
              返回录入
            </Button>
          ) : (
            c && <Button onClick={() => go('P03', c.id)}>查看档案</Button>
          )
        }
      />
      {error && <Alert type="warning" showIcon message={error} style={{ marginBottom: 16 }} />}
      {stale && <Alert type="error" message="档案已更新，这份草稿不能再提交。请按最新依据重新核对。" />}
      {!d ? (
        <div className="split">
          <aside className="source pad">
            <h2>{c ? '沟通原文' : '录入说明'}</h2>
            {c ? (
              <>
                <div className="timeline">
                  {c.history.slice(-4).map((v, i) => (
                    <article key={i}>
                      <small>{dayTime(v.at)}</small>
                      <div>{v.text}</div>
                    </article>
                  ))}
                </div>
                {pending.map((s) => (
                  <div className="pendingSource" key={s.id}>
                    <b>待复核 · {s.pending.map((k) => paths[k]).join('、')}</b>
                    <p>{s.text}</p>
                    <Button
                      onClick={() => {
                        sourceId(s.id)
                        setRaw(s.text)
                      }}
                    >
                      载入回复
                    </Button>{' '}
                    <Button
                      onClick={() => {
                        sourceId(s.id)
                        setDecide(true)
                      }}
                    >
                      核实无影响
                    </Button>
                  </div>
                ))}
              </>
            ) : (
              <>
                <p>粘贴虚构客户的对话，或选用内置样例。手工录入支持自由填写。</p>
                <h3>确认之前</h3>
                <p>“三千左右”保留为目标价。猫是否随住、周末能否看房仍需核实。</p>
                <p className="hint">
                  <Info size={16} />
                  请勿填写真实姓名、联系方式或地址。
                </p>
              </>
            )}
          </aside>
          <section className="panel pad inputPanel">
            <h2>{c ? '补充客户回复' : '客户需求录入'}</h2>
            {nameField}
            {!manual && (
              <>
                <h3>选择回放样例</h3>
                <div className="actions">
                  {examples.data?.map((ex) => (
                    <Button
                      key={ex.id}
                      type={text === ex.text ? 'primary' : 'default'}
                      onClick={() => {
                        sourceId(null)
                        setError('')
                        setRaw(ex.text)
                      }}
                    >
                      {ex.title}
                    </Button>
                  ))}
                </div>
              </>
            )}
            <label>
              客户原话
              <Input.TextArea
                rows={6}
                maxLength={5000}
                showCount
                value={text}
                onChange={(e) => {
                  setRaw(e.target.value)
                  sourceId(null)
                }}
                placeholder="输入或粘贴模拟对话，可直接使用手工表单"
              />
            </label>
            <p className="hint">
              <Info size={15} />
              {src
                ? '当前回复已登记，确认改档时将同时复核该条依据。'
                : '仅粘贴不会更新档案。' +
                  (c ? '如会影响旧建议或交接，可先单独登记。' : '确认保存后才建立客户档案。')}
            </p>
            <div className="actions">
              {c && (
                <Button onClick={() => showRegister(true)} disabled={!text.trim() || !!src}>
                  登记新回复
                </Button>
              )}
              <Button
                type={manual ? 'primary' : 'default'}
                icon={<Pencil size={15} />}
                loading={busy}
                onClick={() => load('manual')}
              >
                手工录入
              </Button>
              {!manual && (
                <Button
                  type="primary"
                  icon={<Sparkles size={16} />}
                  disabled={!text.trim()}
                  loading={busy}
                  onClick={() => load('replay')}
                >
                  生成核对草稿
                </Button>
              )}
            </div>
          </section>
        </div>
      ) : (
        <>
          <div className="split">
            <aside className="source pad">
              <div className="between">
                <h2>沟通原文</h2>
                <span className="sub">{sourceNum} 条记录</span>
              </div>
              <div className="history">
                {c?.history.slice(-2).map((h, i) => (
                  <article key={i}>
                    <div>
                      <small>{String(Math.max(1, sourceNum - 2) + i).padStart(2, '0')}</small>
                      <b>{name}</b>
                      <time>{dayTime(h.at)}</time>
                    </div>
                    <p>{h.text}</p>
                  </article>
                ))}
                <article>
                  <div>
                    <small className="marked">{String(sourceNum).padStart(2, '0')}</small>
                    <b>{name || '新客户'}</b>
                    <time>{dayTime(d.created_at)}</time>
                  </div>
                  <p>
                    {idx >= 0 ? (
                      <>
                        {current.slice(0, idx)}
                        <mark>{active}</mark>
                        {current.slice(idx + active.length)}
                      </>
                    ) : (
                      current || '手工填写，未附原话'
                    )}
                  </p>
                </article>
              </div>
              {idx >= 0 && focus && (
                <div className="hint green">
                  <MessageSquareText size={16} />
                  已定位{labels[focus]}的原话
                </div>
              )}
            </aside>
            <section className="panel pad">
              <div className="between">
                <h2>变更核对　{replay ? <DraftBadge /> : <Badge>手工录入</Badge>}</h2>
                <span className="sub" aria-live="polite">
                  {sel.length} 项已选 / {changes.filter((k) => !sel.includes(k)).length} 项待审核
                </span>
              </div>
              {nameField}
              <div className="fieldRow captions">
                <span />
                <span>字段</span>
                <span>原档案</span>
                <span />
                <span>建议值</span>
                <span>依据</span>
              </div>
              {rows.map((k) => (
                <Fragment key={k}>
                  <div className={'fieldRow ' + (focus === k ? 'focused' : '')}>
                    <Checkbox
                      aria-label={'选入' + labels[k]}
                      checked={sel.includes(k)}
                      disabled={!!edit || (k === 'exception' && !prof.exception && !base.exception)}
                      onChange={(e) => toggle(k, e.target.checked)}
                    />
                    <b>{labels[k]}</b>
                    <span className="before">{describe(base, k)}</span>
                    <ArrowRight size={15} className="before" />
                    <button
                      disabled={!!edit}
                      className="fieldVal"
                      onClick={() => {
                        choose(k)
                        editing(k)
                      }}
                    >
                      {k === 'exception' && prof.exception ? '有条件放宽' : describe(prof, k)}
                    </button>
                    {d.evidence[k] ? (
                      <button className="proof" aria-label={'定位' + labels[k]} onClick={() => choose(k)}>
                        {String(sourceNum).padStart(2, '0')}
                      </button>
                    ) : (
                      <small>手工</small>
                    )}
                    <button
                      disabled={!!edit}
                      aria-label={'修改' + labels[k]}
                      onClick={() => {
                        choose(k)
                        editing(k)
                      }}
                    >
                      <Pencil size={16} />
                    </button>
                  </div>
                  {edit === k ? (
                    <FieldEditor
                      field={k}
                      profile={prof}
                      cancel={() => editing(null)}
                      save={(p) => apply(p, k)}
                    />
                  ) : (
                    k === 'exception' &&
                    prof.exception && (
                      <>
                        <div className="decision">
                          <div>
                            <b>通常上限</b>
                            <strong>{merged.max_rent ? money(merged.max_rent) : '未选'}</strong> 元 / 月
                          </div>
                          <div>
                            <b>满足条件时</b>
                            <strong>{money(prof.exception.max_rent)}</strong> 元 / 月
                          </div>
                          <div>
                            <b>适用条件</b>步行到{prof.exception.destination}
                            <br />
                            不超过 {prof.exception.minutes} 分钟
                          </div>
                        </div>
                        <div className="between condition">
                          <span>
                            {sel.includes(k) ? '已选入草稿，尚未保存' : '例外待审核，本次暂不保存。'}
                          </span>
                          <div className="actions">
                            <button className="text-link" disabled={!!edit} onClick={() => editing(k)}>
                              修改条件
                            </button>
                            <Button
                              disabled={!!edit}
                              icon={<Check size={16} />}
                              onClick={() => toggle(k, !sel.includes(k))}
                            >
                              {sel.includes(k) ? '撤销采纳' : '采纳例外'}
                            </Button>
                          </div>
                        </div>
                      </>
                    )
                  )}
                </Fragment>
              ))}
              {replay && (
                <Button type="link" onClick={() => setExpand(!expand)} disabled={!!edit}>
                  {expand ? '收起其他字段' : '查看或补充全部字段'}
                </Button>
              )}
              {d.questions.length > 0 && (
                <div className="questions">
                  <b>
                    <MessageSquareText size={16} />
                    建议补问
                  </b>
                  <span>{d.questions.slice(0, 2).join(' ')}</span>
                </div>
              )}
            </section>
          </div>
          <div className="stickyFooter">
            <span className="hint">
              <Clock3 size={16} />
              保存档案不会发送消息或创建预约。
            </span>
            <div className="actions">
              <Button type="text" loading={saving} disabled={!!edit || !!stale} onClick={persist}>
                暂存草稿
              </Button>
              <Button
                type="primary"
                loading={busy}
                disabled={!!edit || !sel.length || !!stale || saving}
                onClick={() => inspect('profile.save')}
              >
                确认保存 {sel.length} 项修改
              </Button>
            </div>
          </div>
        </>
      )}
      <Modal
        title="登记新回复"
        open={register}
        onCancel={() => showRegister(false)}
        onOk={() => inspect('source.register')}
        okButtonProps={{ disabled: !affected.length }}
        okText="核对影响范围"
      >
        <p>登记后会暂停相关旧依据的使用，正在等待接收的交接申请将失效。</p>
        <Select
          mode="multiple"
          style={{ width: '100%' }}
          options={Object.entries(paths).map(([value, label]) => ({ value, label }))}
          value={affected}
          onChange={affect}
        />
      </Modal>
      <Modal
        title="确认对原条件无影响"
        open={decide}
        onCancel={() => setDecide(false)}
        onOk={() => inspect('source.review')}
        okButtonProps={{ disabled: !reason.trim() }}
        okText="核对结论"
      >
        <p>{src?.text}</p>
        <Input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="填写核实依据" />
      </Modal>
      {check && (
        <Review
          value={check}
          title={topic === 'profile.save' ? '保存前复核' : '核对新依据'}
          button={topic === 'profile.save' ? '确认写入档案' : '确认登记结论'}
          onClose={() => setCheck(null)}
          onDone={(r) => {
            setCheck(null)
            refresh()
            if (topic === 'profile.save') go('P03', r.customer_id)
            else {
              if (topic === 'source.register') sourceId(String(r.result.source_id))
              setReason('')
            }
          }}
        >
          <h2>
            {name}　{c?.id}
          </h2>
          {topic === 'profile.save' ? (
            <>
              <dl className="facts">
                {sel.map((k) => (
                  <div key={k}>
                    <dt>{labels[k]}</dt>
                    <dd>{describe(merged, k)}</dd>
                  </div>
                ))}
              </dl>
              <p>未选字段保持原值。不会自动创建提醒、预约或发件。</p>
            </>
          ) : (
            <>
              <p>{topic === 'source.register' ? text : src?.text}</p>
              <p>
                {topic === 'source.register'
                  ? '影响范围　' + affected.map((k) => paths[k]).join('、')
                  : '核实无影响　' + reason}
              </p>
            </>
          )}
        </Review>
      )}
    </>
  )
}

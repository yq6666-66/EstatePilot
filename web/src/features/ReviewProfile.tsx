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
  Cpu,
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
import { Heading, Mode, Review, Busy } from '../shared/ui'
import { blank, describe, keys, labels, hasChange, mergeSelected, type Key } from './profile'
import { FieldEditor } from './FieldEditor'
import { useWorkspace } from '../shared/workspace'
type Editable = Draft & {
  name?: string
  selected?: Key[]
  unverified?: string[]
  origin?: {
    model: string
    version: string
    prompt: string
    elapsed_ms: number | null
    case_id: string
    revision: number
  }
}
const fieldNames: Record<string, string> = { ...labels, rooms_required: '硬性户型' }
const exampleHints: Record<string, string> = {
  first: '“三千左右”是目标价。猫是否随住、周末能否看房仍需核实。',
  update: '客户已确认猫会随住，只看两居。通常上限为 3,200 元，放宽到 3,500 元需满足步行条件。',
  metro: '客户平时坐地铁去云港中心。请分开核对日常通勤方式和步行条件。',
  full: '客户已确认猫会随住，只看两居。周末能否看房要等周五确认。步行到云港中心不超过 15 分钟时，月租上限才可放宽到 3,500 元。',
}
function needsReview(d: Editable, k: Key) {
  return d.unverified?.includes(k) || (k === 'rooms' && d.unverified?.includes('rooms_required'))
}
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
  showModels,
}: {
  customer: Customer | null
  session: Session
  go: Go
  refresh: () => void
  action?: string
  showModels: boolean
}) {
  const examples = useQuery({ queryKey: ['/examples'], queryFn: read<Example[]>('/examples') })
  const sourcePath = '/customers/' + c?.id + '/sources'
  const sources = useQuery({ queryKey: [sourcePath], queryFn: read<Source[]>(sourcePath), enabled: !!c })
  const base = c?.profile || blank
  const [d, setD] = useState<Editable | null>(null)
  const [opening, setOpening] = useState(!!action?.startsWith('draft:'))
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
  const { message, modal } = App.useApp()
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
  const live = d?.mode === 'live'
  const changes = keys.filter((k) =>
    live ? hasChange(prof, base, k) || needsReview(d, k) : !!d?.evidence[k] || hasChange(prof, base, k),
  )
  const [expand, setExpand] = useState(false)
  const rows = expand || !replay ? keys : changes
  const remaining = changes.filter(
    (k) => !sel.includes(k) && (k !== 'rooms' || hasChange(prof, base, k) || (d && needsReview(d, k))),
  )
  const active = focus ? d?.evidence[focus] || '' : ''
  const pending = sources.data?.filter((x) => x.pending.length > 0) || []
  const src = pending.find((x) => x.id === source)
  const [saving, saveDraft] = useState(false)
  const locked = busy || saving || !!edit
  function init(row: Editable) {
    if (row.status !== 'open' || row.customer_id !== (c?.id ?? null)) {
      setError('草稿已处理或关联客户不符，请返回工作台核对。')
      return
    }
    const changed = keys.filter((k) => hasChange(row.profile, base, k))
    setD(row)
    setRaw(row.text)
    setName(row.name || c?.name || '')
    select(
      row.selected?.filter((k) => k !== 'rooms' || changed.includes(k)) ??
        changed.filter(
          (k) =>
            k !== 'exception' &&
            !needsReview(row, k) &&
            !(k === 'max_rent' && base.exception && needsReview(row, 'exception')),
        ),
    )
    choose(changed.includes('exception') ? 'exception' : changed[0] || null)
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
        .finally(() => {
          if (alive) setOpening(false)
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
  function toggle(k: Key, on: boolean, proposed = prof) {
    if (k === 'rooms' && !hasChange(proposed, base, k)) on = false
    if (k === 'exception' && on && proposed.exception && !merged.max_rent) {
      message.warning('请先选入通常上限')
      return
    }
    if (
      live &&
      k === 'exception' &&
      on &&
      proposed.exception &&
      merged.max_rent &&
      proposed.exception.max_rent <= merged.max_rent
    ) {
      message.warning('例外上限需高于通常上限，请先修改条件。')
      return
    }
    select((old) => {
      const resetException = k === 'max_rent' && (live || !on || !proposed.max_rent)
      const retained = resetException ? old.filter((x) => x !== 'exception') : old
      return on ? [...new Set([...retained, k])] : retained.filter((x) => x !== k)
    })
  }
  function apply(p: Profile, k: Key) {
    if (!d) return
    setD({ ...d, profile: p })
    toggle(k, live ? hasChange(p, base, k) && (k !== 'exception' || !p.exception) : true, p)
    editing(null)
    choose(k)
    setError('')
  }
  function reject(draft: Editable) {
    modal.confirm({
      title: '拒绝这份草稿？',
      content: '拒绝后不能再编辑或转入这份草稿。原档案和已产生的模型费用不变。',
      okText: '确认拒绝',
      okButtonProps: { danger: true },
      cancelText: '返回',
      async onOk() {
        try {
          await api('/drafts/' + draft.id + '/reject', 'POST', { revision: draft.revision })
          refresh()
          go('P02')
        } catch (e) {
          setError((e as Error).message)
        }
      },
    })
  }
  async function persist() {
    if (!d) return
    saveDraft(true)
    setError('')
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
      message.warning('请填写虚构客户称呼。')
      return
    }
    const payload =
      kind === 'profile.save'
        ? {
            text: d?.text,
            name,
            profile: merged,
            draft_id: d?.id,
            draft_revision: d?.revision,
            source_ids: src ? [src.id] : [],
          }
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
        disabled={busy || saving}
        onChange={(e) => setName(e.target.value)}
      />
    </label>
  )
  if (opening || (!d && examples.isPending)) return <Busy />
  const sourceNum = (c?.history.length || 0) + 1
  const current = d?.text || ''
  const example = examples.data?.find((ex) => ex.text === (d ? current : text).trim())?.id
  // Only the built-in conversation has known turn boundaries. Preserve arbitrary notes verbatim.
  const turns = replay && example === 'full' ? current.trim().split('\n') : [current]
  function turnOf(evidence?: string) {
    if (evidence) {
      for (let i = turns.length - 1; i >= 0; i--) {
        if (turns[i].includes(evidence)) return i
      }
    }
    return -1
  }
  const activeTurn = turnOf(active)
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
          live ? (
            <Button danger disabled={locked} onClick={() => reject(d)}>
              拒绝草稿
            </Button>
          ) : d ? (
            <Button disabled={locked} icon={<PencilLine size={16} />} onClick={returnToInput}>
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
                <p>
                  {exampleHints[example || ''] ??
                    '请按原话区分硬性条件、偏好和待确认事项。未提及的内容可留空。'}
                </p>
                <p className="hint">
                  <Info size={16} />
                  请勿填写真实姓名、联系方式或地址。
                </p>
              </>
            )}
          </aside>
          <section className="panel pad inputPanel">
            <h2>{c ? '补充客户回复' : '客户需求录入'}</h2>
            {showModels && (
              <div className="model-entry">
                <p className="sub">
                  本页支持样例回放和手工录入。真实模型仅处理模型中心已核准的虚构案例，不会带入本页内容。
                </p>
                <Button
                  icon={<Cpu size={16} />}
                  disabled={busy}
                  onClick={() => go('models', undefined, 'requirements')}
                >
                  真实模型提取
                </Button>
              </div>
            )}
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
                <span className="sub">{sourceNum + turns.length - 1} 条记录</span>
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
                {turns.map((part, i) => {
                  const idx = i === activeTurn ? part.indexOf(active) : -1
                  return (
                    <article key={sourceNum + i}>
                      <div>
                        <small className={i === activeTurn || turns.length === 1 ? 'marked' : ''}>
                          {String(sourceNum + i).padStart(2, '0')}
                        </small>
                        <b>{live ? '虚构案例' : name || '新客户'}</b>
                        {turns.length > 1 ? (
                          <span className="sub">第 {i + 1} 轮</span>
                        ) : (
                          <time>{dayTime(d.created_at)}</time>
                        )}
                      </div>
                      <p>
                        {idx >= 0 ? (
                          <>
                            {part.slice(0, idx)}
                            <mark>{active}</mark>
                            {part.slice(idx + active.length)}
                          </>
                        ) : (
                          part || '手工填写，未附原话'
                        )}
                      </p>
                    </article>
                  )
                })}
              </div>
              {activeTurn >= 0 && focus && (
                <div className="hint green">
                  <MessageSquareText size={16} />
                  已定位{labels[focus]}的原话
                </div>
              )}
              {live &&
                focus === 'rooms' &&
                d.evidence.rooms_required &&
                d.evidence.rooms_required !== active && (
                  <p className="hint">硬性户型依据　“{d.evidence.rooms_required}”</p>
                )}
              {live && d.origin && (
                <div className="model-origin">
                  <b>
                    <Cpu size={16} /> {d.origin.model} · {d.origin.version}
                  </b>
                  <span>
                    案例 {d.origin.case_id} · v{d.origin.revision}
                  </span>
                  <span>
                    提示词 {d.origin.prompt}
                    {d.origin.elapsed_ms != null &&
                      '　/　' + (d.origin.elapsed_ms / 1000).toFixed(2) + ' 秒'}
                  </span>
                </div>
              )}
            </aside>
            <section className="panel pad">
              <div className="between">
                <h2>
                  变更核对　
                  <Mode mode={d.mode} />
                </h2>
                <span className="sub" aria-live="polite">
                  {sel.length} 项已选 / {remaining.length} 项待审核
                </span>
              </div>
              {live && (
                <div className="model-instructions">
                  {!!d.unverified?.length && (
                    <Alert
                      type="warning"
                      showIcon
                      message={'模型待核项　' + d.unverified.map((k) => fieldNames[k] || k).join('、')}
                      description="模型可能漏提了条件，或原话不足以支持结论。请对照原文，核实后再手工补充。"
                    />
                  )}
                  <p className="sub">
                    点击依据编号定位原话，点击建议值修改。
                    {c ? '未选字段沿用原档案。' : '未选字段不写入。'}预算例外需单独采纳。
                  </p>
                </div>
              )}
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
                      disabled={
                        locked ||
                        ((live || k === 'rooms') && !hasChange(prof, base, k)) ||
                        (k === 'exception' && !prof.exception && !base.exception)
                      }
                      onChange={(e) => toggle(k, e.target.checked)}
                    />
                    <b>{labels[k]}</b>
                    <span className="before">{describe(base, k)}</span>
                    <ArrowRight size={15} className="before" />
                    <button
                      disabled={locked}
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
                        {String(sourceNum + Math.max(0, turnOf(d.evidence[k]))).padStart(2, '0')}
                      </button>
                    ) : (
                      <small>
                        {!live || hasChange(prof, base, k)
                          ? '手工'
                          : needsReview(d, k)
                            ? '待核'
                            : c
                              ? '沿用'
                              : '未提'}
                      </small>
                    )}
                    <button
                      disabled={locked}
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
                    prof.exception &&
                    (!live || hasChange(prof, base, k)) && (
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
                            {sel.includes(k)
                              ? '已选入草稿，尚未保存'
                              : base.exception
                                ? '未采纳新例外，保留原条件。'
                                : '例外待审核，本次暂不保存。'}
                          </span>
                          <div className="actions">
                            <button className="text-link" disabled={locked} onClick={() => editing(k)}>
                              修改条件
                            </button>
                            <Button
                              disabled={locked}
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
                  <span>{(live ? d.questions : d.questions.slice(0, 2)).join(' ')}</span>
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
              <Button type="text" loading={saving} disabled={!!edit || !!stale || busy} onClick={persist}>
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
              {live && (
                <p className="sub model-summary">
                  真实模型草稿　{d.origin?.model}　/　核对以下 {sel.length} 项后写入
                  {c ? '现有档案' : '新档案'}。
                </p>
              )}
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

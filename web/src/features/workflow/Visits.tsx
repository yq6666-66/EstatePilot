import { useWorkspace } from '../../shared/workspace'
import ModelSubmission from '../ModelSubmission'
import { useState } from 'react'
import { ChevronRight, ImageOff, ListPlus, Save, Sparkles, X } from 'lucide-react'
import { api, money } from '../../shared/api'
import type { Customer, Listing } from '../../shared/api'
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
import { iso, local, moment, toError } from './models'
import type { Appointment, Visit, WorkflowProps } from './models'

type Feedback = { listing_id: string; feedback: string; attitude: string }
type Notes = { items: Feedback[]; raw: string; visited: string; revision: number }
const emptyItem = (listing_id: string): Feedback => ({ listing_id, feedback: '', attitude: '' })
const comments = (item: Feedback) => [item.attitude, item.feedback.trim()].filter(Boolean).join(' · ')

function VisitEditor({
  person,
  homes,
  previous,
  stored,
  visitTime,
  ...props
}: WorkflowProps & {
  person: Customer
  homes: Listing[]
  previous: Visit[]
  stored: Notes
  visitTime?: string
}) {
  const { session, go } = props
  const workspace = useWorkspace()
  const [items, setItems] = useState<Feedback[]>(() =>
    stored.items.length ? stored.items : [emptyItem(homes[0].id)],
  )
  const [current, setCurrent] = useState(0)
  const [raw, setRaw] = useState(stored.raw)
  const [visited, setVisited] = useState(local(stored.visited || visitTime || session.now))
  const [busy, setBusy] = useState(false)
  const [edited, setEdited] = useState(false)
  const [problem, setProblem] = useState('')
  const [saved, setSaved] = useState(
    stored.revision ? '已恢复上次暂存的草稿，请核对场次与带看时间。' : '',
  )
  const [hint, setHint] = useState('')
  const [unresolved, setUnresolved] = useState(false)
  const [draft, setDraft] = useState<Notes | undefined>(stored.revision ? stored : undefined)
  const [justSaved, setJustSaved] = useState(false)
  const [returned, setReturned] = useState<Visit[]>([])
  const review = useReview(props, () => {
    setEdited(false)
    setDraft(undefined)
    setSaved('')
    setRaw('')
    setHint('')
    setProblem('')
    setUnresolved(false)
    setItems([emptyItem(homes[0].id)])
    setCurrent(0)
    setJustSaved(true)
    setVisited(local(session.now))
    api<Visit[]>('/visits')
      .then((list) => setReturned(list.filter((v) => v.customer_id === person.id)))
      .catch((err) => setProblem(toError(err)))
  })
  const active = items[current]
  const listing = (id: string) => homes.find((h) => h.id === id)!
  const home = listing(active.listing_id)
  const addable = homes.filter((h) => !items.some((t) => t.listing_id === h.id))
  const ready =
    items.length <= 20 &&
    items.every((i) => i.feedback.trim() && comments(i).length <= 2000) &&
    visited &&
    !unresolved
  const notes = returned.length ? returned : previous
  const leave = () => !edited || window.confirm('未提交的带看反馈将被清空，仍要离开？')
  useUnsaved(edited)
  function dirty() {
    setSaved('')
    setEdited(true)
    setProblem('')
    setJustSaved(false)
  }
  function update(item: Feedback) {
    setItems(items.map((old, i) => (i === current ? item : old)))
    dirty()
  }
  async function hold() {
    if (busy || !edited || !visited) return
    setBusy(true)
    setProblem('')
    try {
      const next = await api<Notes>('/visit-drafts/' + person.id, 'PUT', {
        items,
        raw,
        visited: iso(visited),
        revision: draft?.revision || 0,
      })
      setDraft(next)
      setEdited(false)
      setSaved('草稿已暂存 · 版本 ' + next.revision + '，未计入正式带看。')
    } catch (err) {
      setProblem(toError(err))
    } finally {
      setBusy(false)
    }
  }
  function restore() {
    if (!draft) return
    if (!saved && !window.confirm('恢复后将放弃上次暂存后的修改，是否继续？')) return
    setItems(draft.items)
    setVisited(local(draft.visited))
    setRaw(draft.raw)
    setCurrent(0)
    setEdited(false)
    setSaved('已恢复上次暂存。')
    setProblem('')
    setHint('')
    setUnresolved(false)
  }
  async function split() {
    if (!raw.trim() || busy) return
    if (
      items.some((t) => t.feedback || t.attitude) &&
      !window.confirm('整理将替换当前逐套草稿，是否继续？')
    )
      return
    setBusy(true)
    setProblem('')
    try {
      const r = await api<{
        items: Pick<Feedback, 'listing_id' | 'feedback'>[]
        questions: string[]
        suggestion: string
      }>('/suggestions', 'POST', { kind: 'viewing', customer_id: person.id, text: raw.trim() })
      const draftItems = r.items.filter((i) => listing(i.listing_id)).map((i) => ({ ...i, attitude: '' }))
      setUnresolved(Boolean(r.questions.length) || draftItems.length !== r.items.length)
      if (draftItems.length > 20) {
        setProblem('一场最多登记 20 套，请拆分整理。')
        return
      }
      if (draftItems.length) {
        setItems(draftItems)
        setCurrent(0)
        dirty()
      }
      setHint(['本地规则草稿', r.suggestion, ...r.questions].filter(Boolean).join(' · '))
    } catch (err) {
      setProblem(toError(err))
    } finally {
      setBusy(false)
    }
  }
  function check() {
    if (!ready || busy) return
    const payload = {
      visited_at: iso(visited),
      draft_revision: draft?.revision || 0,
      items: items.map((i) => ({ listing_id: i.listing_id, feedback: comments(i) })),
    }
    void review.start({
      customer: person,
      action: 'visit.create',
      payload,
      title: '逐套核对',
      approve: '确认保存 ' + items.length + ' 套反馈',
      scope: '记录为一次完成带看，不会新建跟进任务或改变全局需求。',
      details: (
        <>
          <ReviewPeople customer={person} user={session.user.name} />
          <div className="wf-note">带看时间　{moment(iso(visited))}　北京时间</div>
          {items.map((i) => (
            <div className="wf-spaced" key={i.listing_id}>
              <div className="wf-rule" />
              <div className="wf-row">
                <strong>{listing(i.listing_id).name}</strong>
                <span className="wf-id">{i.listing_id}</span>
                {i.attitude && <span className="wf-status">{i.attitude}</span>}
              </div>
              <div className="wf-quote">{i.feedback}</div>
            </div>
          ))}
        </>
      ),
      success: '已保存本次带看记录',
    })
  }
  return (
    <section className="wf-page">
      <Heading
        title="带看记录"
        caption={workspace.store + '　 /　' + session.user.name + '　 /　北京时间'}
      >
        <div className="wf-picker">
          <ClientPicker
            customer={person}
            customers={props.customers}
            onSelect={(c) => {
              if (!busy && leave()) go('P07', c.id)
            }}
          />
        </div>
        <button
          className="wf-button"
          disabled={busy}
          onClick={() => {
            if (leave()) go('P06', person.id)
          }}
        >
          跟进日程
        </button>
      </Heading>
      {review.alert}
      {justSaved && (
        <div className="wf-row">
          <button className="wf-button" onClick={() => go('P06', person.id, 'reminder')}>
            创建后续提醒
          </button>
          <button className="wf-button" onClick={() => go('P04', person.id)}>
            核对需求变化
          </button>
          <button className="wf-button" onClick={() => go('P08', person.id)}>
            团队交接
          </button>
        </div>
      )}
      {problem && <Banner kind="danger">{problem}</Banner>}
      <div className="wf-duo">
        <section className="wf-panel wf-pad wf-body wf-editor">
          <div className="wf-sticky">
            <div className="wf-row between">
              <div className="wf-row">
                <h2>{person.name}</h2>
                <span className="wf-id">{person.id}</span>
                <span>共 {items.length} 套</span>
              </div>
              <button
                className="wf-button link"
                disabled={!edited || busy || !visited || review.blocked || unresolved}
                onClick={hold}
              >
                <Save size={16} />
                暂存
              </button>
            </div>
            <div className="wf-tabs">
              {items.map((it, i) => (
                <button key={it.listing_id} aria-pressed={i === current} onClick={() => setCurrent(i)}>
                  {listing(it.listing_id).name}　{it.listing_id}
                </button>
              ))}
            </div>
          </div>
          {draft && (
            <div className="wf-row between">
              <span className="wf-note">{saved || '暂存后有新修改'}</span>
              {!saved && (
                <button className="wf-button link" disabled={busy} onClick={restore}>
                  恢复暂存
                </button>
              )}
            </div>
          )}
          {!draft && edited && <div className="wf-note">仅保留在本页，离开前请暂存。</div>}
          <label className="wf-row wf-visited">
            <span>带看时间</span>
            <input
              className="wf-input"
              disabled={busy}
              type="datetime-local"
              max={local(session.now)}
              value={visited}
              onChange={(e) => {
                setVisited(e.target.value)
                dirty()
              }}
            />
          </label>
          <div className="wf-property">
            {['A-032', 'B-107'].includes(home.id) ? (
              <img src={'/rooms/' + home.id + '.svg'} alt={home.name + '室内示意'} className="wf-room" />
            ) : (
              <div className="wf-row wf-note">
                <ImageOff size={17} />
                暂无室内示意图
              </div>
            )}
            <div className="wf-spaced">
              <div className="wf-row between">
                <h2>
                  {home.name} <span className="wf-id">{home.id}</span>
                </h2>
                <strong>{money(home.rent)} 元 / 月</strong>
              </div>
              <div className="wf-row">
                <div className="grow">
                  <select
                    className="wf-input"
                    aria-label="本套房源"
                    disabled={busy}
                    value={home.id}
                    onChange={(e) => {
                      if (
                        (active.feedback || active.attitude) &&
                        !window.confirm('切换房源会清除当前这套的草稿，继续吗？')
                      )
                        return
                      update(emptyItem(e.target.value))
                    }}
                  >
                    {[home, ...addable].map((h) => (
                      <option key={h.id} value={h.id}>
                        {h.name}　{h.id}　{h.area}
                      </option>
                    ))}
                  </select>
                </div>
                {items.length > 1 && (
                  <button
                    className="wf-button link danger"
                    disabled={busy}
                    onClick={() => {
                      if (
                        (active.feedback || active.attitude) &&
                        !window.confirm('确认从本次带看草稿移除此房源？')
                      )
                        return
                      setItems(items.filter((_, i) => i !== current))
                      setCurrent(0)
                      dirty()
                    }}
                  >
                    <X size={15} />
                    移除
                  </button>
                )}
              </div>
            </div>
          </div>
          <label className="wf-label">
            <span>客户反馈</span>
            <textarea
              className="wf-input"
              disabled={busy}
              value={active.feedback}
              placeholder="仅记录当前这套房的反馈"
              maxLength={1980}
              onChange={(e) => update({ ...active, feedback: e.target.value })}
            />
          </label>
          {comments(active).length > 2000 && (
            <Banner kind="warn">本套反馈过长，请精简到 2000 字以内。</Banner>
          )}
          <div className="wf-row">
            <span>客户态度</span>
            <div className="wf-row wf-choices grow">
              {['感兴趣', '待考虑', '不考虑'].map((t) => (
                <button
                  className="wf-button"
                  key={t}
                  disabled={busy}
                  aria-pressed={active.attitude === t}
                  onClick={() => update({ ...active, attitude: t === active.attitude ? '' : t })}
                >
                  {t}
                </button>
              ))}
            </div>
          </div>
          {visited > local(session.now) && <Banner kind="warn">带看时间不能晚于当前演示时间。</Banner>}
          <div className="wf-row between wf-visit-actions">
            <button
              className="wf-button"
              disabled={!addable.length || items.length >= 20 || busy}
              onClick={() => {
                setItems([...items, emptyItem(addable[0].id)])
                setCurrent(items.length)
                dirty()
              }}
            >
              <ListPlus size={17} />
              再记一套
            </button>
            <span className="wf-note">
              已填 {items.filter((i) => i.feedback.trim()).length} / {items.length} 套
            </span>
            <button
              className="wf-button primary"
              disabled={review.blocked || !ready || visited > local(session.now) || busy}
              onClick={check}
            >
              逐套核对 <ChevronRight size={16} />
            </button>
          </div>
        </section>
        <div className="wf-body">
          <section className="wf-panel wf-pad wf-body">
            <h2>从口述整理</h2>
            <label className="wf-label">
              <span>粘贴模拟客户的带看反馈，逐套指定房源。</span>
              <textarea
                className="wf-input"
                rows={4}
                maxLength={3000}
                placeholder="栖桐苑临街太吵，澜庭里采光不错，想再问问押金。"
                disabled={busy}
                value={raw}
                onChange={(e) => {
                  setRaw(e.target.value)
                  dirty()
                  setHint('')
                }}
              />
            </label>
            <div className="wf-row between">
              {session.mode === 'replay' && (
                <button
                  className="wf-button link"
                  disabled={busy}
                  onClick={() => {
                    if (raw && !window.confirm('用示例替换当前口述内容？')) return
                    setRaw('栖桐苑临街太吵。澜庭里采光不错，想再问问押金。')
                    dirty()
                    setHint('')
                  }}
                >
                  填入示例
                </button>
              )}
              <button className="wf-button" disabled={!raw.trim() || busy} onClick={split}>
                <Sparkles size={16} />
                {busy ? '整理中…' : '整理逐套反馈'}
              </button>
            </div>
            <ModelSubmission
              task="viewing"
              materials={[{ label: '本次带看口述', text: raw }]}
              listings={homes}
              disabled={busy || review.blocked}
            />
            {hint && <Banner>{hint}</Banner>}
            {unresolved && (
              <Banner kind="warn">
                部分口述无法归属房源。请补充编号后重新整理，或手工核对逐套反馈。
                <button className="wf-button link" onClick={() => setUnresolved(false)}>
                  我已手工核对
                </button>
              </Banner>
            )}
          </section>
          <section className="wf-panel">
            <div className="wf-panel-header">
              <h2>历史带看</h2>
              <span className="wf-note">{notes.length} 场</span>
            </div>
            {notes.length === 0 && <div className="wf-empty">尚未保存带看记录</div>}
            {notes.map((v) => (
              <div key={v.id} className="wf-pad wf-spaced">
                <div className="wf-note">
                  {moment(v.visited_at)}　{v.items.length} 套
                </div>
                {v.items.map((it) => (
                  <div key={it.listing_id}>
                    <strong>
                      {it.listing_name}　<span className="wf-id">{it.listing_id}</span>
                    </strong>
                    <p>{it.feedback}</p>
                  </div>
                ))}
              </div>
            ))}
          </section>
        </div>
      </div>
      {review.drawer}
    </section>
  )
}

export default function Visits(props: WorkflowProps) {
  const person = props.customer || props.customers[0]
  const request = useLoad(person?.id || '', async () => {
    if (!person) return
    const [homes, visits, appts, picks, stored] = await Promise.all([
      api<Listing[]>('/listings'),
      api<Visit[]>('/visits'),
      api<Appointment[]>('/appointments'),
      api<{ listing_ids: string[] }>('/recommendation-lists/' + person.id),
      api<Notes>('/visit-drafts/' + person.id),
    ])
    const forClient = appts.filter((a) => a.customer_id === person.id && a.status === 'scheduled')
    const current = forClient.find((a) => a.id === props.initialAction)
    const ids = new Set([
      ...(current ? [current.listing_id] : []),
      ...forClient.map((a) => a.listing_id),
      ...picks.listing_ids,
      'A-032',
      'B-107',
    ])
    const sorted = [...ids]
      .flatMap((id) => homes.filter((h) => h.id === id))
      .concat(homes.filter((h) => !ids.has(h.id)))
    if (stored.items.some((i) => !homes.some((h) => h.id === i.listing_id)))
      throw new Error('暂存中包含当前不可读取的房源，请先核对房源权限。')
    return {
      homes: sorted,
      previous: visits.filter((v) => v.customer_id === person.id),
      stored,
      visitTime: current?.start_at,
    }
  })
  if (!person) return <NoClient go={props.go} />
  if (request.error) return <Failure error={request.error} retry={request.reload} />
  if (!request.data) return <Banner>正在读取带看记录…</Banner>
  if (!request.data.homes.length) return <Banner kind="warn">暂无可供记录的房源。</Banner>
  return <VisitEditor key={person.id} {...props} person={person} {...request.data} />
}

import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Input, Select } from 'antd'
import { api, read, stamp, type Listing, type Preview, type Session } from '../shared/api'
import { Review } from '../shared/ui'
import { FieldEditor } from '../features/FieldEditor'
import { blank, describe, keys, labels, hasChange, type Key } from '../features/profile'
import { Field } from './common'
import type { Shared } from './Sharing'

export default function Delegate({
  session,
  c,
  action,
  label,
  done,
}: {
  session: Session
  c: Shared
  action: string
  label: string
  done: () => void
}) {
  const [text, input] = useState(''),
    [slot, setSlot] = useState(''),
    [end, setEnd] = useState(''),
    [listing, choose] = useState<string>()
  const [name, rename] = useState(c.name),
    [profile, edit] = useState({ ...blank, ...c.profile }),
    [key, field] = useState<Key>()
  const [review, show] = useState<Preview | null>(null),
    [err, warn] = useState(''),
    [busy, setBusy] = useState(false)
  const book = action === 'appointment.create',
    save = action === 'profile.save'
  const homes = useQuery({
    queryKey: ['/listings'],
    queryFn: read<Listing[]>('/listings'),
    enabled: book,
  })
  const query = useQueryClient()
  const changes = keys.filter((k) => hasChange(profile, { ...blank, ...c.profile }, k))
  const ready =
    text.trim() &&
    (book
      ? listing && slot && end > slot
      : !save || (!key && name.trim() && (changes.length || name !== c.name)))
  async function prepare() {
    if (!ready) return
    setBusy(true)
    warn('')
    try {
      const payload = book
        ? {
            listing_id: listing,
            start_at: slot + ':00+08:00',
            end_at: end + ':00+08:00',
            agreement: text,
          }
        : save
          ? { name, profile, text }
          : { text, listing_ids: [] }
      show(
        await api<Preview>('/actions/preview', 'POST', {
          customer_id: c.id,
          version: c.version,
          action,
          payload,
        }),
      )
    } catch (e) {
      warn((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="ep-fields">
      <h3>代办 · {label}</h3>
      {book && (
        <>
          <p>当前演示时间　{stamp(session.now)} 北京时间</p>
          {homes.error && <Alert type="error" message={homes.error.message} />}
          <Field label="预约房源">
            <Select
              aria-label="预约房源"
              showSearch
              optionFilterProp="label"
              options={(homes.data || [])
                .filter((h) => h.available)
                .map((h) => ({ value: h.id, label: h.name + ' · ' + h.id }))}
              value={listing}
              onChange={choose}
            />
          </Field>
          <Field label="开始时间">
            <Input
              type="datetime-local"
              aria-label="开始时间"
              value={slot}
              min={stamp(session.now).replace(' ', 'T')}
              onChange={(e) => setSlot(e.target.value)}
            />
          </Field>
          <Field label="结束时间">
            <Input
              type="datetime-local"
              aria-label="结束时间"
              value={end}
              min={slot}
              onChange={(e) => setEnd(e.target.value)}
            />
          </Field>
        </>
      )}
      {save && (
        <>
          <Field label="客户称呼">
            <Input
              aria-label="客户称呼"
              value={name}
              maxLength={40}
              onChange={(e) => rename(e.target.value)}
            />
          </Field>
          <Field label="待修改字段">
            <Select
              aria-label="待修改字段"
              value={key}
              onChange={field}
              options={keys.map((k) => ({ value: k, label: labels[k] + ' · ' + describe(profile, k) }))}
            />
          </Field>
          {key && (
            <FieldEditor
              key={key}
              field={key}
              profile={profile}
              save={(p) => {
                edit(p)
                field(undefined)
              }}
              cancel={() => field(undefined)}
            />
          )}
          {changes.map((k) => (
            <div key={k}>
              {labels[k]}　{describe(profile, k)}
            </div>
          ))}
        </>
      )}
      <Field label={book ? '客户确认依据' : save ? '手工变更说明' : '模拟消息正文'}>
        <Input.TextArea
          aria-label="代办内容"
          value={text}
          maxLength={2000}
          rows={3}
          onChange={(e) => input(e.target.value)}
        />
      </Field>
      {err && <Alert type="error" message={err} />}
      <Button type="primary" loading={busy} disabled={!ready} onClick={prepare}>
        核对代办
      </Button>
      {review && (
        <Review
          key={review.action_id}
          value={review}
          title={'核对代办 · ' + label}
          button={'确认' + label}
          onClose={() => show(null)}
          onDone={() => {
            void query.invalidateQueries()
            done()
          }}
        >
          <div className="ep-fields">
            <h3>
              {name}　{c.id}
            </h3>
            <p>
              代办人　{session.user.name}　负责人　{c.owner_name}
            </p>
            {book && (
              <p>
                {listing}　{slot} 至 {end} 北京时间
              </p>
            )}
            {save &&
              changes.map((k) => (
                <p key={k}>
                  {labels[k]}　{describe(profile, k)}
                </p>
              ))}
            <p>{text}</p>
            <p>仅写入模拟环境，客户负责人不变。</p>
          </div>
        </Review>
      )}
    </section>
  )
}

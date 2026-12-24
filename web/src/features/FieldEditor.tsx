import { useState } from 'react'
import { Button, Input, InputNumber, Checkbox, Select, Switch, Alert } from 'antd'
import type { Profile } from '../shared/api'
import { labels, type Key } from './profile'
export function FieldEditor({
  field: k,
  profile,
  save,
  cancel,
}: {
  field: Key
  profile: Profile
  save: (p: Profile) => void
  cancel: () => void
}) {
  const [p, update] = useState(profile)
  const [warn, setWarn] = useState('')
  const e = p.exception ?? { destination: '', transport: '步行', minutes: 15, max_rent: 3500 }
  function editException(patch: Partial<typeof e>) {
    update({ ...p, exception: { ...e, ...patch } })
  }
  function submit() {
    if (
      k === 'exception' &&
      (!p.exception || !e.destination.trim() || e.minutes < 1 || !p.max_rent || e.max_rent <= p.max_rent)
    )
      return setWarn('先核实通常上限，并填写目的地、正整数分钟数和较高的例外上限。')
    save(p)
  }
  const num = ['rooms', 'target', 'max_rent', 'commute', 'cat_count'].includes(k)
  return (
    <div className="fieldEditor">
      <strong>修改{labels[k]}</strong>
      <div className="inputs">
        {k === 'exception' ? (
          <>
            <label>
              目的地
              <Input
                aria-label="例外目的地"
                value={e.destination}
                onChange={(v) => editException({ destination: v.target.value })}
                placeholder="请核实地点"
              />
            </label>
            <label>
              出行方式
              <Input value="步行" readOnly />
            </label>
            <label>
              最长用时（分钟）
              <InputNumber
                aria-label="最长用时"
                min={1}
                precision={0}
                value={e.minutes}
                onChange={(v) => editException({ minutes: v || 0 })}
              />
            </label>
            <label>
              例外上限（元/月）
              <InputNumber
                aria-label="例外上限"
                min={1}
                precision={0}
                value={e.max_rent}
                onChange={(v) => editException({ max_rent: v || 0 })}
              />
            </label>
          </>
        ) : k === 'cat' ? (
          <Select
            aria-label="宠物随住"
            value={p.cat === null ? 0 : p.cat ? 1 : 2}
            options={['随住待确认', '必须允许养猫', '猫不随住'].map((label, value) => ({ value, label }))}
            onChange={(v) => update({ ...p, cat: v === 0 ? null : v === 1 })}
          />
        ) : k === 'metro' ? (
          <Switch
            checked={p.metro}
            checkedChildren="近地铁"
            unCheckedChildren="未指定"
            onChange={(v) => update({ ...p, metro: v })}
          />
        ) : num ? (
          <>
            <InputNumber
              autoFocus
              aria-label={labels[k]}
              placeholder="未提供"
              precision={0}
              min={k === 'cat_count' ? 0 : 1}
              value={p[k] as number | null}
              onChange={(v) =>
                update({ ...p, [k]: v, ...(k === 'rooms' && !v ? { rooms_required: false } : {}) })
              }
            />
            {k === 'rooms' && (
              <Checkbox
                disabled={!p.rooms}
                checked={p.rooms_required}
                onChange={(v) => update({ ...p, rooms_required: v.target.checked })}
              >
                只接受该户型
              </Checkbox>
            )}
          </>
        ) : (
          <Input
            autoFocus
            aria-label={labels[k]}
            value={String(p[k])}
            maxLength={120}
            onChange={(v) => update({ ...p, [k]: v.target.value })}
            onPressEnter={submit}
          />
        )}
      </div>
      {warn && <Alert type="warning" message={warn} />}
      <div className="actions">
        {k === 'exception' && profile.exception && (
          <Button danger onClick={() => save({ ...p, exception: null })}>
            移除例外
          </Button>
        )}
        <Button onClick={cancel}>取消</Button>
        <Button type="primary" onClick={submit}>
          应用到草稿
        </Button>
      </div>
    </div>
  )
}

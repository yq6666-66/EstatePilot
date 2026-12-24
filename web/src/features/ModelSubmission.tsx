import { createContext, useContext, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Checkbox, Input, Modal } from 'antd'
import { FileCheck2 } from 'lucide-react'
import { api, ApiError, type Listing } from '../shared/api'
import './modelSubmission.css'

const tasks = {
  advisor: '房源推荐说明',
  viewing: '带看记录',
  follow_up: '跟进草稿',
  handover: '交接摘要',
}
type Material = { label: string; text: string }
type Props = {
  task: keyof typeof tasks
  materials: Material[]
  redact?: string[]
  listings?: Pick<Listing, 'name' | 'id'>[]
  disabled?: boolean
}
export const ModelAccess = createContext<{ tasks: string[]; redact: string[] } | null>(null)

// Redact locally before showing a copy. The server independently checks all submissions.
function prepare(text: string, names: string[], listings: Props['listings'] = []) {
  const normalized = text
    .normalize('NFKC')
    .replace(/\p{Cf}/gu, '')
    .replace(/[‐‑‒–—−]/g, '-')
  let copy = normalized
    .replace(/[\w.+-]+@[\w.-]+\.[a-z]+/gi, '〔已隐去〕')
    .replace(/(?:微信号?|联系电话|手机号?|电话|vx)\s*[:是]?\s*[\w-]{6,}/gi, '〔已隐去〕')
    .replace(/\d{17}[\dXx]|(?:\+?86[- ]?)?1[3-9](?:[- ]?\d){9}|0\d{2,3}[- ]\d{7,8}/g, '〔已隐去〕')
    .replace(/(?:联系人|收件人|经纪人|姓名)\s*:\s*[\p{L}\d_-]+/gu, '〔已隐去〕')
    .replace(/(?:路|街|巷)\s*\d+\s*号|\d+\s*[栋幢号座]\s*(?:楼)?\d+\s*(?:单元|室)/g, '〔已隐去〕')
  for (const name of names) {
    if (name) copy = copy.replaceAll(name.normalize('NFKC'), '〔已隐去〕')
  }
  let count = 0
  for (const home of listings) {
    if (!copy.includes(home.id) && !copy.includes(home.name)) continue
    const label = '房源' + ('甲乙丙丁戊己庚辛壬癸'[count] || String(count + 1))
    count += 1
    copy = copy.replaceAll(home.id, label).replaceAll(home.name, label)
  }
  copy = copy
    .replace(/[\p{Script=Han}]{1,2}(?:先生|女士|小姐)/gu, '〔已隐去〕')
    .replace(/[a-z]{1,10}-[a-z0-9-]{3,}/gi, '〔已隐去〕')
  return copy === normalized ? text : copy
}

export default function ModelSubmission({ task, materials, redact = [], listings, disabled }: Props) {
  const access = useContext(ModelAccess)
  const [open, setOpen] = useState(false)
  if (!access?.tasks.includes(task)) return null
  const choices = materials.filter((m) => m.text.trim())
  return (
    <>
      <Button
        htmlType="button"
        icon={<FileCheck2 size={16} />}
        disabled={disabled || !choices.length}
        onClick={() => setOpen(true)}
      >
        送审虚构案例
      </Button>
      {open && (
        <SubmissionDialog
          task={task}
          materials={choices}
          redact={[...access.redact, ...redact]}
          listings={listings}
          close={() => setOpen(false)}
        />
      )}
    </>
  )
}

function SubmissionDialog({
  task,
  materials,
  redact = [],
  listings,
  close,
}: Props & { close: () => void }) {
  const client = useQueryClient()
  const [selected, choose] = useState<number[]>([])
  const [source, edit] = useState('')
  const [edited, setEdited] = useState(false)
  const [agreed, agree] = useState(false)
  const [pending, wait] = useState(false)
  const [error, warn] = useState('')
  const [unknown, setUnknown] = useState(false)
  const [sent, done] = useState<{ id: string; revision: number }>()
  const locked = pending || unknown
  const text = source.trim()
  const unsafe = prepare(text, redact, listings) !== text
  const invalid = unsafe || text.length > 2000 || text.length < 4 || !selected.length
  function update(value: string) {
    edit(value)
    agree(false)
    warn('')
  }
  function pick(indices: number[]) {
    const content = materials
      .filter((_, i) => indices.includes(i))
      .map((m) => m.text.trim())
      .join('\n')
    choose(indices)
    update(prepare(content, redact, listings))
    setEdited(false)
  }
  async function submit() {
    if (!agreed || locked || invalid) return
    wait(true)
    warn('')
    try {
      const result = await api<{ id: string; revision: number }>('/models/cases', 'POST', {
        task,
        source: text,
        fictional: true,
      })
      done(result)
      void client.invalidateQueries({ queryKey: ['/models'] })
    } catch (e) {
      if (e instanceof ApiError && (!e.status || e.status >= 500)) {
        setUnknown(true)
        warn('提交结果待查。请先到模型中心核对案例，避免重复提交。')
      } else warn((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Modal
      open
      width={580}
      className="model-submission"
      title={'送审虚构案例 · ' + tasks[task]}
      maskClosable={false}
      closable={!pending}
      keyboard={!pending}
      onCancel={close}
      footer={
        sent ? (
          <Button type="primary" onClick={close}>
            完成
          </Button>
        ) : undefined
      }
      okText="提交平台审核"
      cancelText="取消"
      okButtonProps={{ disabled: invalid || !agreed || unknown }}
      cancelButtonProps={{ disabled: pending }}
      confirmLoading={pending}
      onOk={submit}
    >
      {sent ? (
        <Alert
          showIcon
          type="success"
          message={'已提交平台审核 · ' + sent.id + ' · v' + sent.revision}
          description="本页业务草稿未变。审核通过后，前往「模型中心 → 案例体验」选择该版本，手动生成并复核结果。"
        />
      ) : (
        <div className="model-materials" onChange={(e) => e.stopPropagation()}>
          <p className="sub">仅提交下方副本给平台人工审核。本次不会调用模型、发送消息或修改业务记录。</p>
          <b>选择材料</b>
          <Checkbox.Group
            aria-label="选择材料"
            options={materials.map((m, i) => ({ value: i, label: m.label }))}
            value={selected}
            disabled={locked || edited}
            onChange={pick}
          />
          <div className="between">
            <label htmlFor="submission-copy">送审副本</label>
            {edited && (
              <Button type="link" disabled={locked} onClick={() => pick([])}>
                清空并重新选择
              </Button>
            )}
          </div>
          <Input.TextArea
            id="submission-copy"
            aria-label="送审副本"
            value={source}
            rows={6}
            disabled={!selected.length || locked}
            placeholder="勾选材料后，请核对并编辑副本，去除姓名、联系方式、具体地址与内部编号。"
            onChange={(e) => {
              update(e.target.value)
              setEdited(true)
            }}
          />
          <small>{text.length} / 2000 字，至少 4 字。审核通过后，在模型中心手动生成并复核。</small>
          {unsafe && (
            <Alert type="warning" showIcon message="副本中疑似有个人资料或内部编号，请移除后再送审。" />
          )}
          <Checkbox
            checked={agreed}
            disabled={invalid || locked}
            onChange={(e) => agree(e.target.checked)}
          >
            我已核对副本，确认内容虚构且不含姓名、联系方式、具体地址和内部编号。
          </Checkbox>
          {error && <Alert type="warning" showIcon message={error} />}
        </div>
      )}
    </Modal>
  )
}

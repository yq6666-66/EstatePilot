import { useRef, useState, type ReactNode } from 'react'
import { useQuery, type QueryKey } from '@tanstack/react-query'
import { Alert, App, Button, Checkbox, Form, Input, InputNumber, Modal, Select, Tabs, Tag } from 'antd'
import { Link2, Plus, RefreshCw } from 'lucide-react'
import { api, modelRun, stamp, type Profile, type Draft, type Customer } from '../shared/api'
import { describe, labels } from './profile'
import { Empty, Field, Panel } from '../portal/common'
import './modelCenter.css'

type ReviewTarget = { customers: Customer[]; openDraft: (draft: Draft) => void }
type Props = {
  platform: boolean
  admin: boolean
  tenant: string
  modelKey: QueryKey
  startWithCases: boolean
  review?: ReviewTarget
}
type Model = {
  key: string
  vendor: string
  model: string
  version: string
  enabled: boolean
  connected: boolean
  has_key?: boolean
  connection_url?: string | null
  input_price: number
  output_price: number
}
type Policy = { available: string[]; routes: Record<string, string>; budget: string; ceiling: string }
type Space = Policy & { id: string; name: string; kind: string }
type Budget = { attempts: number; budget?: string; spent: string; held: string; available?: string }
type Grant = {
  workspace: string
  username: string
  expires: string
  valid: boolean
  revoked: boolean
  attempts: number
  tasks: string[]
}
type Case = {
  id: string
  source: string
  revision: number
  state: string
  submitted: string
  task: string
}
type Recoverable = {
  attempt_id: string
  case_id: string
  revision: number
  model: string
  started: string
  task: string
  expires: string
}
type Run = {
  id: string
  task: string
  model: string
  version: string
  status: string
  started: string
  elapsed_ms: number | null
  charged: string | null
  held: string
}
type Data = {
  platform: boolean
  credential_storage?: boolean
  admin: boolean
  tenant: string
  vendors: Record<string, string>
  tasks: Record<string, string>
  spaces: Space[]
  catalog: Model[]
  policy: Policy
  invites: Grant[]
  presets: { id: string; title: string; source: string; task: string; revision: number }[]
  cases: Case[]
  recoverable: Recoverable[]
  runs: Run[]
  budget: Budget
  pools: Record<string, Budget>
  comparison: {
    model: string
    version: string
    count: number
    candidates: number
    timeouts: number
    latency: number | null
    held: string
    spent: string
  }[]
  audit: { id: string; action: string; at: string; actor: string; target: string }[]
}
export type { Data as ModelOverview }
type Save = (path: string, values: object, msg?: string) => Promise<boolean>
type Generate = (request: ReturnType<typeof modelRun>, fresh?: boolean) => Promise<void>
type Section = { data: Data; save: Save; busy: boolean }
const names: Record<string, string> = {
  trial: '特邀体验',
  integration: '开发联调',
  evaluation: '独立评测',
  pending: '待审核',
  rejected: '已退回',
  approved: '已通过',
  candidate: '已生成首稿',
  withheld: '权限变化',
  timeout: '超时',
  invalid: '格式异常',
  failed: '服务异常',
  reserved: '待结算',
  unknown_usage: '用量待核',
  probe: '连接测试',
  verified: '测试通过',
}
const options = (values: Record<string, string>) =>
  Object.entries(values).map(([value, label]) => ({ value, label }))
const currency = (v: string) =>
  '¥ ' + Number(v).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 9 })
const required = [{ required: true, message: '请补全该项' }]
const price = { min: 0.001, max: 1000, precision: 3 }
const cap = { min: 0, max: 3, precision: 4, step: 0.1 }
const modelChoice = (catalog: Model[]) =>
  catalog.map((m) => ({
    value: m.key,
    label:
      m.vendor +
      ' / ' +
      m.model +
      ' · ' +
      m.version +
      (!m.enabled ? '（停用）' : m.connected ? '' : '（未连接）'),
    disabled: !m.enabled,
  }))
function Rows({ labels, children }: { labels: string[]; children: ReactNode }) {
  return (
    <div className="mc-scroll">
      <table>
        <thead>
          <tr>
            {labels.map((x) => (
              <th key={x}>{x}</th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  )
}

function endpointHost(value: string) {
  if (!/^https:\/\//i.test(value) || /[\\\s?#@%=]/.test(value)) return ''
  try {
    return new URL(value).host
  } catch {
    return ''
  }
}

function ConnectionDialog({
  model: m,
  data: d,
  save,
  busy,
  close,
}: Section & { model: Model; close: () => void }) {
  const { modal } = App.useApp()
  const [address, setAddress] = useState(m.connection_url || '')
  const [accepted, agree] = useState(false)
  const [error, warn] = useState('')
  const secret = useRef<HTMLInputElement>(null)
  const pending = useRef(false)
  const url = address.trim()
  const host = endpointHost(url)
  const canReuse = m.has_key && m.connected && url === m.connection_url
  const ceiling =
    (8192 * Math.round(m.input_price * 1000) + 1024 * Math.round(m.output_price * 1000)) / 1e9
  const available = Number(d.pools.integration?.available ?? 0)
  const ready = d.credential_storage && ceiling <= available
  function disconnect() {
    if (secret.current) secret.current.value = ''
    agree(false)
    modal.confirm({
      title: '断开 ' + m.model + ' 的连接？',
      content:
        '将删除此模型保存的地址和密钥。所有使用它的空间将停止真实调用，模型登记、历史费用与回执仍会保留。',
      okText: '确认断开',
      okButtonProps: { danger: true },
      cancelText: '返回',
      onOk: async () => {
        if (await save('disconnect', { model_key: m.key, confirmed: true }, '已断开连接并删除密钥'))
          close()
      },
    })
  }
  async function submit() {
    if (busy || pending.current || !accepted || !ready || !secret.current) return
    if (!host) return warn('请填写完整的 HTTPS 地址，去掉账号、查询参数和片段。')
    const token = secret.current.value
    if (!token && !canReuse) return warn('请为该服务地址输入 API Key。')
    if (token && !/^[!-~]{8,4096}$/.test(token))
      return warn('API Key 应由 8 至 4096 个英文字母、数字或半角符号组成，不能包含空格。')
    // Keep the secret outside React state, saved form data and the query cache.
    secret.current.value = ''
    pending.current = true
    agree(false)
    warn('')
    try {
      if (
        await save('connection', {
          model_key: m.key,
          base_url: url,
          api_key: token || null,
          confirmed: true,
        })
      ) {
        close()
      } else {
        warn('请核对连接状态与账单。密钥输入已清空，再次测试会发起新请求。')
      }
    } finally {
      pending.current = false
    }
  }
  return (
    <Modal
      open
      className="mc-connect"
      width={560}
      title={m.has_key ? '管理连接' : '配置连接'}
      closable={!busy}
      keyboard={!busy}
      maskClosable={false}
      onCancel={close}
      footer={
        <div className="mc-connect-buttons">
          {m.has_key && (
            <Button danger type="link" disabled={busy} onClick={disconnect}>
              断开连接
            </Button>
          )}
          <Button disabled={busy} onClick={close}>
            关闭
          </Button>
          <Button type="primary" disabled={!accepted || !ready} loading={busy} onClick={submit}>
            测试并保存
          </Button>
        </div>
      }
    >
      <div className="mc-connect-body">
        <div className="mc-connect-model">
          <b>
            {d.vendors[m.vendor]} · {m.model}
          </b>
          <small>
            版本 {m.version}
            {!m.enabled ? ' · 已停用，测试成功后仍需启用' : ''}
          </small>
        </div>
        <div>
          <label htmlFor="mc-url">服务地址 URL</label>
          <Input
            id="mc-url"
            type="url"
            autoComplete="off"
            spellCheck={false}
            placeholder="https://api.example.com/v1"
            maxLength={512}
            value={address}
            disabled={!d.credential_storage || busy}
            onChange={(e) => {
              const clear = !!(address && secret.current?.value)
              if (clear && secret.current) secret.current.value = ''
              setAddress(e.target.value)
              agree(false)
              warn(clear ? '地址已变更，请重新输入对应密钥。' : '')
            }}
            aria-describedby="mc-url-help"
          />
          <small id="mc-url-help">
            填写 OpenAI 兼容服务的公网 HTTPS 地址，保留版本路径，或使用以 /chat/completions
            结尾的完整地址。请勿附加密钥或查询参数。
          </small>
        </div>
        <div>
          <label htmlFor="mc-secret">API Key</label>
          <input
            id="mc-secret"
            ref={secret}
            type="password"
            autoComplete="new-password"
            spellCheck={false}
            maxLength={4096}
            disabled={!d.credential_storage || busy}
            placeholder={canReuse ? '留空复测原密钥，输入新密钥可更换' : '输入服务商提供的密钥'}
            aria-describedby="mc-secret-help"
            onChange={() => {
              agree(false)
              warn('')
            }}
          />
          <small id="mc-secret-help">
            {m.has_key && !canReuse ? '当前地址需重新输入密钥。' : ''}
            测试成功后由服务端加密保存，已存密钥无法查看。
          </small>
        </div>
        <div className="mc-connect-cost">
          <div>
            本次最高预留 <b>{currency(String(ceiling))}</b>
          </div>
          <div>
            联调可用 <b>{currency(String(available))}</b>
          </div>
          <small>
            按 8,192 输入和 1,024 输出 Token
            预留。仅发送一次固定测试消息，按实际用量结算。费用未知时暂不释放额度。
          </small>
        </div>
        {!d.credential_storage ? (
          <Alert type="warning" showIcon message="服务端尚未就绪，暂不能保存或测试密钥。" />
        ) : ceiling > available ? (
          <Alert type="warning" showIcon message="联调余额不足，请先核对价卡和待核费用。" />
        ) : (
          <Checkbox checked={accepted} disabled={busy} onChange={(e) => agree(e.target.checked)}>
            我已核对价卡与服务地址，同意向 <b>{host || '此服务'}</b> 发送密钥并进行一次计费测试。
          </Checkbox>
        )}
        {error && <Alert type="warning" showIcon message={error} />}
      </div>
    </Modal>
  )
}

function Catalog({ data: d, save, busy }: Section) {
  const [edit, setEdit] = useState<Model | null | undefined>(undefined)
  const [connecting, setConnection] = useState('')
  const connection = d.catalog.find((m) => m.key === connecting)
  const [form] = Form.useForm()
  const { modal } = App.useApp()
  function toggle(m: Model) {
    const { vendor, model, version, input_price, output_price } = m
    const impacted = d.spaces.flatMap((s) =>
      Object.entries(s.routes)
        .filter(([, key]) => key === m.key)
        .map(([task]) => s.name + ' · ' + d.tasks[task]),
    )
    modal.confirm({
      title: (m.enabled ? '停用 ' : '启用 ') + m.model + '？',
      content:
        m.enabled && impacted.length
          ? '以下任务会暂停，需改选模型。' + impacted.join('，')
          : '仅修改模型配置，现有回执与费用将保留。',
      okText: '确认',
      cancelText: '取消',
      onOk: () =>
        save('catalog', { vendor, model, version, input_price, output_price, enabled: !m.enabled }),
    })
  }
  return (
    <Panel
      title="模型目录"
      note="先登记模型与人民币单价，再填写服务地址和 API Key 测试连接。"
      actions={
        <Button icon={<Plus size={16} />} disabled={busy} onClick={() => setEdit(null)} type="primary">
          登记模型
        </Button>
      }
    >
      <div className="mc-catalog">
        {d.catalog.length ? (
          <Rows labels={['服务商', '模型 / 版本', '输入单价', '输出单价', '状态', '操作']}>
            {d.catalog.map((m) => (
              <tr key={m.key}>
                <td>{d.vendors[m.vendor]}</td>
                <td>
                  <b>{m.model}</b>
                  <small>{m.version}</small>
                </td>
                <td data-label="输入">{m.input_price}</td>
                <td data-label="输出">{m.output_price}</td>
                <td>
                  <Tag color={m.connected && m.enabled ? 'green' : undefined}>
                    {!m.enabled ? '已停用' : m.connected ? '已接入' : m.has_key ? '需重连' : '未连接'}
                  </Tag>
                </td>
                <td>
                  <Button
                    type="link"
                    icon={<Link2 size={15} />}
                    disabled={busy}
                    onClick={() => setConnection(m.key)}
                  >
                    {m.has_key ? '管理连接' : '配置连接'}
                  </Button>
                  <Button type="link" disabled={busy} onClick={() => setEdit(m)}>
                    编辑
                  </Button>
                  <Button type="link" danger={m.enabled} disabled={busy} onClick={() => toggle(m)}>
                    {m.enabled ? '停用' : '启用'}
                  </Button>
                </td>
              </tr>
            ))}
          </Rows>
        ) : (
          <Empty>尚未登记模型。可选服务商包括{Object.values(d.vendors).join('、')}。</Empty>
        )}
      </div>
      {connection && (
        <ConnectionDialog
          key={connection.key}
          model={connection}
          data={d}
          busy={busy}
          save={save}
          close={() => setConnection('')}
        />
      )}
      <Modal
        title={edit ? '编辑模型配置' : '登记模型'}
        open={edit !== undefined}
        destroyOnHidden
        onCancel={() => setEdit(undefined)}
        onOk={() => form.submit()}
        okText="保存配置"
        cancelText="取消"
        confirmLoading={busy}
      >
        <Form
          layout="vertical"
          form={form}
          preserve={false}
          initialValues={edit ?? { vendor: 'compatible' }}
          onFinish={async (v) => {
            const key = v.vendor + '/' + v.model.trim()
            if (!edit && d.catalog.some((entry) => entry.key === key)) {
              form.setFields([{ name: 'model', errors: ['该模型已登记，请在目录中编辑或配置连接。'] }])
              return
            }
            if (await save('catalog', { ...v, enabled: edit?.enabled ?? true })) {
              setEdit(undefined)
              if (!edit && d.credential_storage) setConnection(key)
            }
          }}
        >
          <Form.Item label="服务商" name="vendor" rules={required}>
            <Select disabled={!!edit} options={options(d.vendors)} />
          </Form.Item>
          <Form.Item
            label="模型标识"
            name="model"
            rules={[
              ...required,
              {
                pattern: /^(?!.*(?:\.\.|\/\/))[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,119}$/,
                message: '请使用服务商提供的模型 ID，例如 org/model:version',
              },
            ]}
          >
            <Input disabled={!!edit} placeholder="例如 org/model:version" maxLength={120} />
          </Form.Item>
          <Form.Item label="版本" name="version" rules={required}>
            <Input placeholder="使用字母、数字、点、下划线或连字符" maxLength={64} />
          </Form.Item>
          <div className="mc-pair">
            {['input', 'output'].map((t) => (
              <Form.Item
                key={t}
                label={(t === 'input' ? '输入' : '输出') + '单价（元 / 百万 Token）'}
                name={t + '_price'}
                rules={required}
              >
                <InputNumber {...price} />
              </Form.Item>
            ))}
          </div>
          <Alert
            showIcon
            type="info"
            message={
              !edit && d.credential_storage
                ? '保存后可继续配置连接。登记本身不会发起调用。'
                : '仅登记人民币价卡，请核对版本和单价。保存不会发起调用。'
            }
          />
        </Form>
      </Modal>
    </Panel>
  )
}

function Allocation({ data: d, save, busy, space }: { space: Space } & Section) {
  const [available, select] = useState(space.available)
  const [limit, setLimit] = useState<number | null>(Number(space.ceiling))
  return (
    <div className="mc-form">
      <Field label="可用模型">
        <Select
          aria-label="可用模型"
          mode="multiple"
          options={modelChoice(d.catalog)}
          value={available}
          onChange={select}
          placeholder="选择已登记并启用的模型"
        />
      </Field>
      <Field label="该空间的特邀体验上限（元）">
        <InputNumber aria-label="空间上限" {...cap} value={limit} onChange={setLimit} />
      </Field>
      <p className="sub">
        {space.kind === 'trial'
          ? '个人试用空间的五项任务将使用列表中的首个模型。'
          : '企业管理员可在授权范围内降低额度并为各任务选用模型。'}{' '}
        移除模型会清空相关分配。
      </p>
      <div>
        <Button
          type="primary"
          disabled={limit === null}
          loading={busy}
          onClick={() => save('allocation', { workspace: space.id, available, ceiling: limit })}
        >
          保存空间授权
        </Button>
      </div>
    </div>
  )
}

function Grants({ data: d, save, busy }: Section) {
  const [focus, choose] = useState('')
  const selected = d.spaces.find((s) => s.id === focus) || d.spaces[0]
  const { modal } = App.useApp()
  const [form] = Form.useForm()
  return (
    <>
      <Panel title="空间授权" note="本账本内的空间共享 3 元特邀体验额度。分配空间上限不会重置已用额度。">
        {!selected ? (
          <Empty>尚无可授权的空间。</Empty>
        ) : (
          <>
            <div className="mc-form">
              <Field label="企业或个人试用空间">
                <Select
                  aria-label="企业或个人试用空间"
                  value={selected.id}
                  onChange={choose}
                  showSearch
                  optionFilterProp="label"
                  options={d.spaces.map((s) => ({ value: s.id, label: s.name + ' · ' + s.id.slice(-8) }))}
                />
              </Field>
            </div>
            <Allocation
              key={JSON.stringify(selected)}
              data={d}
              save={save}
              busy={busy}
              space={selected}
            />
          </>
        )}
      </Panel>
      {selected && (
        <Panel
          title="特邀用户"
          note={
            '当前空间为 ' +
            selected.name +
            '。使用注册账号，不填写模拟经纪人姓名。修改特邀不会恢复已用次数。'
          }
        >
          <Form
            form={form}
            layout="vertical"
            initialValues={{ tasks: Object.keys(d.tasks), hours: 24, attempts: 5 }}
            onFinish={async (v) => {
              if (await save('invite', { workspace: selected.id, ...v }, '已保存特邀')) form.resetFields()
            }}
          >
            <div className="mc-pair">
              <Form.Item label="注册账号" name="username" rules={required}>
                <Input maxLength={32} />
              </Form.Item>
              <Form.Item name="tasks" label="可用任务" rules={required}>
                <Select mode="multiple" options={options(d.tasks)} />
              </Form.Item>
            </div>
            <div className="mc-pair">
              <Form.Item label="有效时长（小时）" name="hours" rules={required}>
                <InputNumber min={1} max={720} precision={0} />
              </Form.Item>
              <Form.Item label="累计请求次数上限" name="attempts" rules={required}>
                <InputNumber min={1} max={1000} precision={0} />
              </Form.Item>
            </div>
            <Button htmlType="submit" type="primary" loading={busy}>
              保存特邀
            </Button>
          </Form>
          {d.invites.some((x) => x.workspace === selected.id) && (
            <Rows labels={['账号', '有效期至', '次数上限', '状态', '操作']}>
              {d.invites
                .filter((x) => x.workspace === selected.id)
                .map((i) => (
                  <tr key={i.username}>
                    <td>{i.username}</td>
                    <td>{stamp(i.expires)}</td>
                    <td>{i.attempts}</td>
                    <td>{i.valid ? '有效' : i.revoked ? '已撤销' : '已过期'}</td>
                    <td>
                      <Button
                        danger
                        type="link"
                        disabled={!i.valid || busy}
                        onClick={() =>
                          modal.confirm({
                            title: '撤销 ' + i.username + ' 的特邀？',
                            content: '即刻停止该账号在当前空间的模型调用权限。',
                            cancelText: '取消',
                            okText: '撤销',
                            onOk: () =>
                              save(
                                'revoke',
                                { workspace: i.workspace, username: i.username },
                                '已撤销特邀',
                              ),
                          })
                        }
                      >
                        撤销
                      </Button>
                    </td>
                  </tr>
                ))}
            </Rows>
          )}
        </Panel>
      )}
    </>
  )
}
function Amounts({ b, title }: { b: Budget; title: string }) {
  return (
    <div className="mc-quota">
      <h3>{title}</h3>
      <small>累计 {b.attempts} 次请求</small>
      <dl>
        {[
          ['累计上限', b.budget],
          ['已结算', b.spent],
          ['待核费用', b.held],
          ['可用余额', b.available],
        ].map(([t, v]) =>
          v === undefined ? null : (
            <div key={t}>
              <dt>{t}</dt>
              <dd>{currency(v)}</dd>
            </div>
          ),
        )}
      </dl>
    </div>
  )
}
function Ledger({ data: d, save, busy }: Section) {
  const [item, check] = useState<Run | null>(null)
  const [form] = Form.useForm()
  return (
    <>
      <Panel title="费用与额度" note="人民币计费。待核请求保留最高预估金额，账单确认后释放差额。">
        <Amounts
          b={d.budget}
          title={d.platform ? '本账本首轮预算' : d.admin ? '企业特邀额度' : '当前账号用量'}
        />
        {Object.entries(d.pools).map(([k, v]) => (
          <Amounts key={k} title={names[k]} b={v} />
        ))}
      </Panel>
      <Panel title="调用明细" note="最近 30 条。超时补账不改变任务结果。">
        {d.runs.length ? (
          <Rows
            labels={[
              '开始时间',
              '任务',
              '模型 / 版本',
              '状态',
              '已结算',
              '待核费用',
              '耗时',
              ...(d.platform ? ['操作'] : []),
            ]}
          >
            {d.runs.map((r) => (
              <tr key={r.id}>
                <td>
                  {stamp(r.started)}
                  <small>{r.id}</small>
                </td>
                <td>{d.tasks[r.task] || names[r.task] || r.task}</td>
                <td>
                  {r.model}
                  <small>{r.version}</small>
                </td>
                <td>{names[r.status] || r.status}</td>
                <td>{r.charged === null ? '待核' : currency(r.charged)}</td>
                <td>{currency(r.held)}</td>
                <td>{r.elapsed_ms === null ? '—' : r.elapsed_ms + ' ms'}</td>
                {d.platform && (
                  <td>
                    {r.charged === null ? (
                      <Button type="link" onClick={() => check(r)}>
                        核账
                      </Button>
                    ) : (
                      '已核'
                    )}
                  </td>
                )}
              </tr>
            ))}
          </Rows>
        ) : (
          <Empty>还没有外部请求。固定回放不产生模型费用。</Empty>
        )}
      </Panel>
      <Modal
        open={!!item}
        title="核对供应商账单"
        okText="确认结算"
        cancelText="取消"
        onCancel={() => check(null)}
        destroyOnHidden
        confirmLoading={busy}
        onOk={() => form.submit()}
      >
        <p className="sub">
          {item?.id}　{item?.model} · {item?.version}
        </p>
        <Form
          layout="vertical"
          form={form}
          preserve={false}
          onFinish={async (v) => {
            if (
              await save(
                'reconcile',
                { attempt_id: item?.id, ...v, confirmed: true },
                '已按请求时的单价结算',
              )
            )
              check(null)
          }}
        >
          <Form.Item label="计费输入 Token 数" name="input_tokens" rules={required}>
            <InputNumber min={0} max={8192} precision={0} />
          </Form.Item>
          <Form.Item label="计费输出 Token 数" name="output_tokens" rules={required}>
            <InputNumber min={0} max={1024} precision={0} />
          </Form.Item>
          <Alert type="warning" showIcon message="按供应商实际账单填写，确认后不能再次修改。" />
        </Form>
      </Modal>
    </>
  )
}
function Analysis({ data: d }: Section) {
  return (
    <>
      <Panel
        title="模型运行对比"
        note="按模型与版本汇总实际调用，包含超时和失败。不同任务的运行量不能用来推断提取准确率。"
      >
        {d.comparison.length ? (
          <Rows
            labels={['模型 / 版本', '已发请求', '生成首稿', '超时', '平均耗时', '已结算', '待核费用']}
          >
            {d.comparison.map((r) => (
              <tr key={r.model + '/' + r.version}>
                <td>
                  {r.model}
                  <small>{r.version}</small>
                </td>
                <td>{r.count}</td>
                <td>{r.candidates}</td>
                <td>{r.timeouts}</td>
                <td>{r.latency === null ? '—' : r.latency + ' ms'}</td>
                <td>{currency(r.spent)}</td>
                <td>{currency(r.held)}</td>
              </tr>
            ))}
          </Rows>
        ) : (
          <Empty>尚无真实调用可比较。</Empty>
        )}
      </Panel>
      <Panel
        title="独立评测"
        note="正式评测使用隔离环境下的冻结题组和真人配对数据。这里的试用记录不进入评测成绩。"
      >
        <div className="mc-empty-metrics">
          {['字段准确率', '人工修改率', '配对节时率'].map((v) => (
            <div key={v}>
              <small>{v}</small>
              <b>待测</b>
            </div>
          ))}
        </div>
      </Panel>
      {(d.platform || d.admin) && (
        <Panel title="配置与审核记录" note="按北京时间显示最近的更改。">
          {d.audit.length ? (
            <Rows labels={['时间', '账号', '操作', '对象']}>
              {d.audit.map((a) => (
                <tr key={a.id}>
                  <td>{stamp(a.at)}</td>
                  <td>{a.actor}</td>
                  <td>{a.action}</td>
                  <td>{a.target}</td>
                </tr>
              ))}
            </Rows>
          ) : (
            <Empty>尚无配置变更。</Empty>
          )}
        </Panel>
      )}
    </>
  )
}
type Candidate = {
  suggestion?: string
  review_hints?: string[]
  evidence: Record<string, string> | string[]
  questions?: string[]
  profile?: Profile
  unverified?: string[]
}
const fieldNames: Record<string, string> = { ...labels, rooms_required: '硬性户型' }
const fieldOrder = [
  'target',
  'max_rent',
  'exception',
  'rooms',
  'rooms_required',
  'cat_count',
  'cat',
  'metro',
  'destination',
  'transport',
  'commute',
  'area',
  'move_in',
  'viewing',
] as const satisfies readonly (keyof Profile)[]
function Result({ candidate: c, receipt }: { candidate: Candidate; receipt?: Run }) {
  const evidence = Array.isArray(c.evidence) ? {} : c.evidence
  return (
    <div className="mc-output">
      {receipt && (
        <p className="sub">
          真实模型　{receipt.model} · {receipt.version}
          {receipt.elapsed_ms != null && '　·　' + (receipt.elapsed_ms / 1000).toFixed(2) + ' 秒'}
          {receipt.charged != null && '　·　按价卡估算 ' + currency(receipt.charged)}
        </p>
      )}
      {!!c.review_hints?.length && (
        <Alert type="warning" showIcon message="建议先核对" description={c.review_hints.join(' ')} />
      )}
      {c.suggestion && <p>{c.suggestion}</p>}
      {Array.isArray(c.evidence) ? (
        c.evidence.map((q, i) => <blockquote key={i}>{q}</blockquote>)
      ) : (
        <Rows labels={['字段', '候选值', '原话依据']}>
          {fieldOrder
            .filter((k) => evidence[k])
            .map((k) => (
              <tr key={k}>
                <td>{fieldNames[k]}</td>
                <td>
                  {k === 'rooms_required'
                    ? c.profile?.rooms_required
                      ? '是'
                      : '否'
                    : c.profile && describe(c.profile, k)}
                </td>
                <td>{evidence[k]}</td>
              </tr>
            ))}
        </Rows>
      )}
      {!!c.unverified?.length && (
        <Alert
          type="warning"
          showIcon
          message={'请对照原话再核实　' + c.unverified.map((k) => fieldNames[k] || k).join('、')}
          description="草稿可能漏掉了条件，或引用不足以支持这些字段。请先核对，再向客户确认。"
        />
      )}
      {!!c.questions?.length && <strong>建议追问</strong>}
      {c.questions?.map((q, i) => (
        <p key={i}>{q}</p>
      ))}
      <p className="sub">仅展示核准案例的候选内容，未改动任何业务记录。</p>
    </div>
  )
}
type Output = { candidate: Candidate; receipt: Run } | { recovery: Recoverable }
function ResultDialog({
  output,
  review,
  close,
  reload,
}: {
  output: Output
  review?: ReviewTarget
  close: () => void
  reload: () => void
}) {
  const [customerId, choose] = useState('')
  const [pending, saving] = useState(false)
  const [error, warn] = useState('')
  const run = 'recovery' in output ? output.recovery : output.receipt
  const canImport = !!review && run.task === 'requirements'
  const missing = customerId && !review?.customers.some((c) => c.id === customerId)
  async function transfer() {
    if (!review || !canImport || pending || missing) return
    saving(true)
    warn('')
    try {
      const draft = await api<Draft>('/drafts/from-model', 'POST', {
        attempt_id: 'attempt_id' in run ? run.attempt_id : run.id,
        customer_id: customerId || null,
      })
      review.openDraft(draft)
    } catch (e) {
      warn((e as Error).message)
      saving(false)
      reload()
    }
  }
  return (
    <Modal
      open
      className="mc-result"
      width={740}
      title="待核对草稿"
      closable={!pending}
      keyboard={!pending}
      maskClosable={false}
      onCancel={close}
      footer={
        <div className="mc-connect-buttons">
          <Button disabled={pending} onClick={close}>
            关闭
          </Button>
          {canImport && (
            <Button type="primary" disabled={!!missing} loading={pending} onClick={transfer}>
              转入需求核对
            </Button>
          )}
        </div>
      }
    >
      {canImport && (
        <div className="mc-target">
          <label htmlFor="mc-customer">关联客户</label>
          <Select
            id="mc-customer"
            aria-label="关联客户"
            showSearch
            optionFilterProp="label"
            value={customerId}
            disabled={pending}
            onChange={(id) => {
              choose(id)
              warn('')
            }}
            options={[
              { value: '', label: '新建客户' },
              ...review.customers.map((c) => ({ value: c.id, label: c.name + ' · ' + c.id })),
            ]}
          />
          <p className="sub">
            {customerId ? '未提及的字段沿用原档案。' : '下一步填写虚构客户称呼。'}
            仅转入草稿，核对并确认后才写入档案。
          </p>
          {'candidate' in output && (
            <p className="sub">关闭后可在「待转入的草稿」中找回，最长保留 24 小时，特邀到期即失效。</p>
          )}
          {(error || missing) && (
            <Alert type="warning" showIcon message={error || '客户已不可用，请重新选择。'} />
          )}
        </div>
      )}
      {!canImport && error && <Alert type="warning" showIcon message={error} />}
      {'candidate' in output ? (
        <Result candidate={output.candidate} receipt={output.receipt} />
      ) : (
        <div className="mc-case">
          <b>真实模型 · {output.recovery.model}</b>
          <p>
            案例 {output.recovery.case_id} · v{output.recovery.revision}　{stamp(output.recovery.started)}{' '}
            生成
          </p>
          <small>请在 {stamp(output.recovery.expires)} 前转入。不会再次调用模型。</small>
        </div>
      )}
    </Modal>
  )
}

export default function ModelCenter({
  platform,
  admin,
  tenant,
  modelKey,
  startWithCases,
  review,
}: Props) {
  const { message } = App.useApp()
  const [busy, saving] = useState(false)
  const [output, show] = useState<Output | null>(null)
  const q = useQuery({
    queryKey: modelKey,
    queryFn: () => api<Data>('/models'),
    retry: false,
  })
  const d = q.data
  const reload = (
    <Button
      aria-label="刷新模型中心"
      icon={<RefreshCw size={15} />}
      disabled={busy}
      loading={q.isFetching}
      onClick={() => void q.refetch()}
    >
      刷新
    </Button>
  )
  if (q.isError)
    return (
      <Alert
        message="无法读取模型中心"
        description={q.error.message}
        type="error"
        action={reload}
        showIcon
      />
    )
  if (!d) return <div className="ep-quiet">正在读取模型与额度…</div>
  const generate: Generate = async (request, fresh) => {
    if (busy) return
    saving(true)
    try {
      const { candidate, receipt } = await request.send<{ candidate: Candidate | null; receipt: Run }>(
        fresh,
      )
      if (candidate) show({ candidate, receipt })
      else if (receipt.status === 'candidate') {
        const hint =
          review && receipt.task === 'requirements'
            ? '请查看下方「待转入的草稿」或工作台已转入的草稿。'
            : '原回执不含正文，请在「用量与账单」核对。'
        void message.info('原请求已生成首稿。' + hint + ' 回执 ' + receipt.id, 9)
      } else if (receipt.status === 'reserved') {
        void message.info('原请求已受理，结果待查。请稍后用原编号重试。')
      } else {
        void message.warning(
          '未取得可用首稿，' + (names[receipt.status] || '请查阅调用明细') + '。可继续手工录入。',
        )
      }
    } catch (e) {
      void message.error((e as Error).message)
    } finally {
      await q.refetch()
      saving(false)
    }
  }
  const save: Save = async (path, values, msg = '已保存') => {
    if (busy) return false
    saving(true)
    try {
      const r = await api<{
        connected?: boolean
        message?: string
      }>('/models/' + path, 'POST', values)
      if (path === 'connection') {
        if (!r.connected) {
          void message.error(r.message || '测试未通过，请检查地址、密钥及模型名称。', 7)
          return false
        }
        void message.success(r.message || '已验证并保存连接。')
      } else void message.success(msg)
      return true
    } catch (e) {
      void message.error((e as Error).message)
      return false
    } finally {
      await q.refetch()
      saving(false)
    }
  }
  const props = { data: d, save, busy }
  const target = d.invites.some((i) => i.valid && i.tasks.includes('requirements')) ? review : undefined
  const enabled = d.catalog.filter((c) => c.enabled && c.connected).length
  const title = platform ? '平台模型管理' : admin ? '企业模型配置' : '模型体验'
  const tabs = [
    ...(d.platform
      ? [
          { key: 'catalog', label: '模型目录', children: <Catalog {...props} /> },
          { key: 'grants', label: '空间与特邀', children: <Grants {...props} /> },
          {
            key: 'review',
            label: '案例审核' + (d.cases.length ? '（' + d.cases.length + '）' : ''),
            children: <Review {...props} />,
          },
        ]
      : [
          ...(d.admin
            ? [
                {
                  key: 'routes',
                  label: '任务分配',
                  children: <Routing key={JSON.stringify(d.policy)} {...props} />,
                },
              ]
            : []),
          {
            key: 'cases',
            label: '案例体验',
            children: (
              <Cases
                {...props}
                generate={generate}
                recover={target && ((recovery) => show({ recovery }))}
              />
            ),
          },
        ]),
    { key: 'ledger', label: '用量与账单', children: <Ledger {...props} /> },
    { key: 'analysis', label: '运行对比', children: <Analysis {...props} /> },
  ]
  return (
    <div className="mc-center">
      <header className="between">
        <div>
          <h1>{title}</h1>
          <p className="sub">
            {platform
              ? '本账本汇总各企业与用途的费用。独立部署间不共享余额。'
              : admin
                ? '在平台授权范围内为各项业务分配模型。'
                : '仅使用核准的虚构案例。固定回放与真实调用分开记录。'}
          </p>
        </div>
        {reload}
      </header>
      <div className="mc-status">
        <Tag color={enabled ? 'green' : 'default'}>
          {enabled ? enabled + ' 个可用模型' : '暂无可用真实模型'}
        </Tag>
        <span>
          {enabled
            ? '提交前请核对服务商与案例版本。'
            : d.platform
              ? d.credential_storage
                ? '在模型目录中配置并测试连接，再分配空间额度和特邀资格。'
                : '服务端暂不能保存密钥，仍可登记模型和价卡。'
              : '可使用固定回放和手工录入，不会发起外部调用。'}
        </span>
        <span className="mc-ref">
          {platform ? '全平台' : tenant.slice(-8)}　·　{d.budget.attempts} 次请求
        </span>
      </div>
      <Tabs items={tabs} animated={false} defaultActiveKey={startWithCases ? 'cases' : undefined} />
      {output && (
        <ResultDialog
          output={output}
          review={target}
          close={() => show(null)}
          reload={() => void q.refetch()}
        />
      )}
    </div>
  )
}

function Routing({ data: d, save, busy }: Section) {
  const [routes, route] = useState(d.policy.routes)
  const [limit, setLimit] = useState<number | null>(Number(d.policy.budget))
  return (
    <Panel
      title="任务与模型"
      note={'企业授权上限 ' + currency(d.policy.ceiling) + '。未设置的任务仍可手工办理。'}
    >
      <div className="mc-form">
        {Object.entries(d.tasks).map(([key, label]) => (
          <div className="mc-route" key={key}>
            <span>{label}</span>
            <Select
              aria-label={label}
              value={routes[key]}
              placeholder="未分配"
              allowClear
              disabled={!d.catalog.length}
              options={modelChoice(d.catalog)}
              onChange={(v) => route({ ...routes, [key]: v })}
            />
          </div>
        ))}
        <Field label="本企业累计模型费用限额（元）">
          <InputNumber
            aria-label="企业费用限额"
            {...cap}
            value={limit}
            max={Number(d.policy.ceiling)}
            onChange={setLimit}
          />
        </Field>
        <div>
          <Button
            type="primary"
            loading={busy}
            disabled={limit === null || !d.catalog.length}
            onClick={() => save('routes', { routes, budget: limit })}
          >
            保存任务配置
          </Button>
        </div>
        {!d.catalog.length && <p className="sub">请先由平台管理员分配可用模型。</p>}
      </div>
    </Panel>
  )
}

function Review({ data: d, save, busy }: Section) {
  return (
    <Panel
      title="虚构案例审核"
      note="只审核用户同意提交的虚构文本。含真实个人信息、真实客户资料或可疑指令时请退回。"
    >
      {!d.cases.length ? (
        <Empty>当前没有待审核的案例。</Empty>
      ) : (
        d.cases.map((c) => (
          <article key={c.id} className="mc-case">
            <small>
              {d.tasks[c.task]}　/　{c.id} · v{c.revision}　{stamp(c.submitted)}
            </small>
            <p>{c.source}</p>
            {['approved', 'rejected'].map((decision) => (
              <Button
                key={decision}
                type={decision === 'approved' ? 'primary' : 'default'}
                loading={busy}
                onClick={() =>
                  save('review', { case_id: c.id, revision: c.revision, decision }, '已记录审核结果')
                }
              >
                {decision === 'approved' ? '通过此版本' : '退回'}
              </Button>
            ))}
          </article>
        ))
      )}
    </Panel>
  )
}

function Cases({
  data: d,
  save,
  busy,
  generate,
  recover,
}: Section & { generate: Generate; recover?: (r: Recoverable) => void }) {
  const { modal } = App.useApp()
  const [id, choose] = useState('')
  const [editing, edit] = useState<Case | null>(null)
  const [task, setTask] = useState('')
  const [text, setText] = useState('')
  const [checked, agree] = useState(false)
  const grant = d.invites[0]
  const allowed = options(d.tasks).filter((t) => grant?.tasks.includes(t.value))
  const selectedTask = editing?.task || allowed.find((t) => t.value === task)?.value || allowed[0]?.value
  const drafts = d.recoverable?.filter((r) => r.task === 'requirements') ?? []
  const all = [
    ...d.presets,
    ...d.cases
      .filter((c) => c.state === 'approved')
      .map((c) => ({ ...c, title: '自拟案例 ' + c.id.slice(-5) + ' · ' + d.tasks[c.task] })),
  ]
  const active = all.find((x) => x.id === id) ?? all.find((x) => grant?.tasks.includes(x.task)) ?? all[0]
  const request = modelRun(d.tenant, grant?.username ?? '', active)
  const pending = request.pending
  const selected = d.catalog.find((m) => m.key === d.policy.routes[active.task])
  // A manager sees workspace-wide usage, which cannot be deducted from a personal limit.
  const remaining = grant && !d.admin ? Math.max(0, grant.attempts - d.budget.attempts) : null
  const message = !grant?.valid
    ? '真实调用仅限有效特邀用户。'
    : remaining === 0 && !pending
      ? '本账号已用完特邀次数，请联系平台管理员。'
      : !grant.tasks.includes(active.task)
        ? '该任务不在特邀范围内。'
        : !selected
          ? '尚未分配模型。'
          : !selected.enabled
            ? '当前模型已停用。'
            : !selected.connected
              ? '尚未接入真实模型。'
              : ''
  return (
    <>
      <Panel
        title="案例体验"
        note={
          grant?.valid
            ? '特邀有效至 ' +
              stamp(grant.expires) +
              '，累计上限 ' +
              grant.attempts +
              ' 次' +
              (remaining == null ? '。' : '，还可申请 ' + remaining + ' 次。')
            : '可浏览预置虚构案例，在业务工作台使用固定回放或手工录入。'
        }
      >
        <div className="mc-form">
          <Select
            aria-label="选择虚构案例"
            value={active.id}
            onChange={choose}
            options={all.map((x) => ({ value: x.id, label: x.title }))}
          />
          <article className="mc-case">
            <small>
              {d.tasks[active.task]}　/　
              {selected
                ? d.vendors[selected.vendor] + ' · ' + selected.model + ' · ' + selected.version
                : '未分配'}
              　/　案例 v{active.revision}
            </small>
            <p>{active.source}</p>
          </article>
          {pending && !busy && (
            <Alert
              type="warning"
              showIcon
              message="上次生成结果待查"
              description="原编号重试会优先返回已有回执。若上次请求未被受理，将按当前配置生成一次。"
            />
          )}
          <div className="mc-connect-buttons">
            <Button type="primary" disabled={!!message} loading={busy} onClick={() => generate(request)}>
              {pending && !busy ? '用原编号重试' : '生成待核对草稿'}
            </Button>
            {pending && !busy && (
              <Button
                disabled={!!message || remaining === 0}
                onClick={() =>
                  modal.confirm({
                    title: '另发一次生成请求？',
                    content: '上次请求可能已计费。另发请求会使用新编号，可能再次扣费并占用一次特邀额度。',
                    okText: '确认另发',
                    cancelText: '取消',
                    onOk: () => generate(request, true),
                  })
                }
              >
                另发新请求
              </Button>
            )}
          </div>
          <p className="sub">{message || '仅发送本次已核准的虚构案例，草稿不会自动写入客户档案。'}</p>
        </div>
      </Panel>
      {recover && drafts.length > 0 && (
        <Panel
          title="待转入的草稿"
          note="仅显示本账号尚未转入的需求草稿。转入后可从工作台继续审核，无需再次调用模型。"
        >
          {drafts.map((r) => (
            <article className="mc-recovery" key={r.attempt_id}>
              <div>
                <b>
                  {all.find((x) => x.id === r.case_id && x.revision === r.revision)?.title || r.case_id} ·
                  v{r.revision}
                </b>
                <span>
                  {r.model}　/　{stamp(r.started)} 生成
                </span>
                <small>{stamp(r.expires)} 前可转入</small>
              </div>
              <Button disabled={busy} onClick={() => recover(r)}>
                继续转入
              </Button>
            </article>
          ))}
        </Panel>
      )}
      {grant?.valid && allowed.length > 0 && (
        <Panel
          title="自拟虚构案例"
          note="按特邀范围选择任务。提交后须经审核才可调用模型，修改原文需重新审核。"
        >
          <div className="mc-form">
            {editing && (
              <div>
                编辑 {editing.id} · v{editing.revision}{' '}
                <Button
                  type="link"
                  onClick={() => {
                    edit(null)
                    setText('')
                    agree(false)
                  }}
                >
                  取消编辑
                </Button>
              </div>
            )}
            <Field label="任务">
              <Select
                aria-label="自拟案例任务"
                value={selectedTask}
                disabled={!!editing || busy}
                options={allowed}
                onChange={(value) => {
                  setTask(value)
                  agree(false)
                }}
              />
            </Field>
            <Input.TextArea
              aria-label={selectedTask === 'requirements' ? '虚构需求原话' : '虚构案例原话'}
              rows={4}
              value={text}
              disabled={busy}
              onChange={(e) => {
                setText(e.target.value)
                agree(false)
              }}
              maxLength={2000}
              placeholder="请勿提交真人对话、姓名、地址或任何联系方式。"
            />
            <Checkbox checked={checked} onChange={(e) => agree(e.target.checked)}>
              我确认文本为虚构内容，同意提交平台人工审核。
            </Checkbox>
            <div>
              <Button
                disabled={!checked || text.trim().length < 4 || !grant.tasks.includes(selectedTask)}
                loading={busy}
                onClick={async () => {
                  if (
                    await save(
                      'cases',
                      {
                        source: text,
                        task: selectedTask,
                        fictional: true,
                        case_id: editing?.id,
                        revision: editing?.revision,
                      },
                      '已提交审核',
                    )
                  ) {
                    edit(null)
                    setText('')
                    agree(false)
                  }
                }}
              >
                提交审核
              </Button>
            </div>
          </div>
          {d.cases.map((c) => (
            <article key={c.id} className="mc-case">
              <small>
                {d.tasks[c.task]}　/　{c.id} · v{c.revision}　{names[c.state]}
              </small>
              <p>{c.source}</p>
              <Button
                disabled={busy || !grant.tasks.includes(c.task)}
                onClick={() => {
                  edit(c)
                  setText(c.source)
                  agree(false)
                }}
              >
                修改并重新送审
              </Button>
            </article>
          ))}
        </Panel>
      )}
    </>
  )
}

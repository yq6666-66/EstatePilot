import { useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Alert, App, Button, Checkbox, Form, Input, InputNumber, Modal, Select, Tabs, Tag } from 'antd'
import { Plus, RefreshCw } from 'lucide-react'
import { api, stamp } from '../shared/api'
import { Empty, Field, Panel } from '../portal/common'
import './modelCenter.css'

type Props = { platform: boolean; admin: boolean; tenant: string; principal: string }
type Model = {
  key: string
  vendor: string
  model: string
  version: string
  enabled: boolean
  connected: boolean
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
type Case = { id: string; source: string; revision: number; state: string; submitted: string }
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
type Save = (path: string, values: object, msg?: string) => Promise<boolean>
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
    label: m.vendor + ' / ' + m.model + ' · ' + m.version + (m.enabled ? '' : '（停用）'),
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

function Catalog({ data: d, save, busy }: Section) {
  const [edit, setEdit] = useState<Model | null | undefined>(undefined)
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
      note="价格按每百万 Token 的人民币单价登记。密钥只在服务端配置。"
      actions={
        <Button icon={<Plus size={16} />} onClick={() => setEdit(null)} type="primary">
          登记模型
        </Button>
      }
    >
      {d.catalog.length ? (
        <Rows labels={['服务商', '模型 / 版本', '输入单价', '输出单价', '状态', '操作']}>
          {d.catalog.map((m) => (
            <tr key={m.key}>
              <td>{d.vendors[m.vendor]}</td>
              <td>
                <b>{m.model}</b>
                <small>{m.version}</small>
              </td>
              <td>{m.input_price}</td>
              <td>{m.output_price}</td>
              <td>{!m.enabled ? '已停用' : m.connected ? '已接入' : '已配置 · 未接入'}</td>
              <td>
                <Button type="link" onClick={() => setEdit(m)}>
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
          initialValues={edit ?? { vendor: 'bailian' }}
          onFinish={async (v) => {
            if (await save('catalog', { ...v, enabled: edit?.enabled ?? true })) setEdit(undefined)
          }}
        >
          <Form.Item label="服务商" name="vendor" rules={required}>
            <Select disabled={!!edit} options={options(d.vendors)} />
          </Form.Item>
          <Form.Item label="模型标识" name="model" rules={required}>
            <Input disabled={!!edit} placeholder="输入服务商提供的模型 ID" maxLength={64} />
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
          <Alert showIcon type="info" message="仅登记人民币价卡，请核对版本和单价。保存不会发起调用。" />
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
      <Panel title="空间授权" note="所有空间共享 3 元特邀体验额度。分配空间上限不会重置已用额度。">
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
          title={d.platform ? '首轮总预算' : d.admin ? '企业特邀额度' : '当前账号用量'}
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
                <td>{d.tasks[r.task] || r.task}</td>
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
  evidence: Record<string, string> | string[]
  questions?: string[]
  profile?: Record<string, unknown>
  unverified?: string[]
}
const fieldNames: Record<string, string> = {
  target: '目标租金',
  max_rent: '租金上限',
  rooms: '居室数',
  rooms_required: '必须满足户型',
  cat: '携猫',
  cat_count: '猫数量',
  metro: '地铁附近',
  commute: '通勤分钟',
  destination: '目的地',
  transport: '通勤方式',
  exception: '预算例外',
  area: '区域',
  move_in: '入住时间',
  viewing: '看房时间',
}
function Result({ candidate: c }: { candidate: Candidate }) {
  return (
    <div className="mc-output">
      {c.suggestion && <p>{c.suggestion}</p>}
      {Array.isArray(c.evidence) ? (
        c.evidence.map((q, i) => <blockquote key={i}>{q}</blockquote>)
      ) : (
        <Rows labels={['字段', '候选值', '原话依据']}>
          {Object.entries(c.evidence).map(([k, q]) => (
            <tr key={k}>
              <td>{fieldNames[k] || k}</td>
              <td>
                {typeof c.profile?.[k] === 'boolean'
                  ? c.profile[k]
                    ? '是'
                    : '否'
                  : typeof c.profile?.[k] === 'object'
                    ? JSON.stringify(c.profile[k])
                    : String(c.profile?.[k])}
              </td>
              <td>{q}</td>
            </tr>
          ))}
        </Rows>
      )}
      {!!c.unverified?.length && (
        <p>未能核实　{c.unverified.map((k) => fieldNames[k] || k).join('、')}</p>
      )}
      {c.questions?.map((q, i) => (
        <p key={i}>{q}</p>
      ))}
      <p className="sub">仅展示核准案例的候选内容，未改动任何业务记录。</p>
    </div>
  )
}
export default function ModelCenter({ platform, admin, tenant, principal }: Props) {
  const { message, modal } = App.useApp()
  const [busy, saving] = useState(false)
  const q = useQuery({
    queryKey: ['/models', tenant, principal, platform, admin],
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
  const save: Save = async (path, values, msg = '已保存') => {
    if (busy) return false
    saving(true)
    try {
      const r = await api<{ candidate?: Candidate; receipt?: Run }>('/models/' + path, 'POST', values)
      if (path === 'run') {
        if (r.candidate)
          modal.info({
            title: '待核对草稿',
            content: <Result candidate={r.candidate} />,
            width: 650,
            okText: '关闭',
          })
        else
          void message.warning(
            '未取得可用首稿，' +
              (names[r.receipt?.status || ''] || '请查阅调用明细') +
              '。可继续手工录入。',
          )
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
          { key: 'cases', label: '案例体验', children: <Cases {...props} /> },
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
              ? '计费按所有企业与所有环境累计。'
              : admin
                ? '在平台授权范围内为各项业务分配模型。'
                : '仅使用核准的虚构案例。固定回放与真实调用分开记录。'}
          </p>
        </div>
        {reload}
      </header>
      <div className="mc-status">
        <Tag color={enabled ? 'green' : 'default'}>
          {enabled ? enabled + ' 个已接入' : '真实模型未接入'}
        </Tag>
        <span>
          {enabled
            ? '提交前请核对服务商与案例版本。'
            : d.platform
              ? '可配置模型与分配额度，平台不会发起外部调用。'
              : '可使用固定回放和手工录入，不会发起外部调用。'}
        </span>
        <span className="mc-ref">
          {platform ? '全平台' : tenant.slice(-8)}　·　{d.budget.attempts} 次请求
        </span>
      </div>
      <Tabs items={tabs} animated={false} />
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
              {c.id} · v{c.revision}　{stamp(c.submitted)}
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

function Cases({ data: d, save, busy }: Section) {
  const [id, choose] = useState('')
  const [editing, edit] = useState<Case | null>(null)
  const [text, setText] = useState('')
  const [checked, agree] = useState(false)
  const grant = d.invites[0]
  const all = [
    ...d.presets,
    ...d.cases
      .filter((c) => c.state === 'approved')
      .map((c) => ({ ...c, title: '自拟案例 ' + c.id.slice(-5), task: 'requirements' })),
  ]
  const active = all.find((x) => x.id === id) ?? all[0]
  const selected = d.catalog.find((m) => m.key === d.policy.routes[active.task])
  const message = !grant?.valid
    ? '真实调用仅限有效特邀用户。'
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
            ? '特邀有效至 ' + stamp(grant.expires) + '，累计上限 ' + grant.attempts + ' 次。'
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
          <div>
            <Button
              type="primary"
              disabled={!!message}
              loading={busy}
              onClick={() =>
                save('run', { case_id: active.id, revision: active.revision, task: active.task })
              }
            >
              生成待核对草稿
            </Button>
          </div>
          <p className="sub">{message || '仅发送本次已核准的虚构案例，草稿不会自动写入客户档案。'}</p>
        </div>
      </Panel>
      {grant?.valid && grant.tasks.includes('requirements') && (
        <Panel title="自拟虚构需求" note="仅用于客户需求提取。修改已通过的版本后，必须重新审核。">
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
            <Input.TextArea
              aria-label="虚构需求原话"
              rows={4}
              value={text}
              onChange={(e) => setText(e.target.value)}
              maxLength={2000}
              placeholder="请勿提交真人对话、姓名、地址或任何联系方式。"
            />
            <Checkbox checked={checked} onChange={(e) => agree(e.target.checked)}>
              我确认文本为虚构内容，同意提交平台人工审核。
            </Checkbox>
            <div>
              <Button
                disabled={!checked || text.trim().length < 4}
                loading={busy}
                onClick={async () => {
                  if (
                    await save(
                      'cases',
                      {
                        source: text,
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
                {c.id} · v{c.revision}　{names[c.state]}
              </small>
              <p>{c.source}</p>
              <Button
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

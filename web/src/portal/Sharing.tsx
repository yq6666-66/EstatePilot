import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Checkbox, Drawer, Input, InputNumber, Select, Switch } from 'antd'
import { ChevronRight, RefreshCw, Shield, Plus, Search } from 'lucide-react'
import {
  api,
  read,
  stamp,
  type Customer,
  type Go,
  type Session,
  type Profile,
  type User,
} from '../shared/api'
import { Badge, Busy, Heading, roleName } from '../shared/ui'
import { describe, keys, labels } from '../features/profile'
import { Audit, Empty, Field, Panel, useAction, usePortal } from './common'
import Delegate from './Delegate'

const modes: Record<string, string> = {
  isolated: '门店独立',
  direct: '指定交接',
  region: '区域共享',
  company: '全企业共享',
}
const hints: Record<string, string> = {
  isolated: '禁止跨店交接和授权。',
  direct: '只向指定接手人提供交接摘要。',
  region: '同区域经纪人可看脱敏摘要并申请接手。',
  company: '本企业经纪人可看脱敏摘要并申请接手。',
}
const fields: Record<string, string> = {
  name: '客户称呼',
  budget: '预算',
  rooms: '户型',
  commute: '通勤时长',
  stage: '跟进阶段',
  history: '历史原文',
  profile: '完整需求',
}
export const actions: Record<string, string> = {
  'appointment.create': '预约带看',
  'message.send': '发送模拟消息',
  'profile.save': '修改档案',
}
const statuses: Record<string, string> = { active: '有效', revoked: '已撤销', expired: '已过期' }
type Filtered = {
  id: string
  name?: string
  stage?: string
  profile?: Partial<Profile>
  history?: Customer['history']
}
export type Shared = Filtered & {
  name: string
  owner_id: string
  owner_name: string
  store: string
  version: number
  actions: string[]
  fields: string[]
  can_request: boolean
  requested: boolean
}
type Permission = {
  id: string
  customer_id: string
  member_id?: string
  store?: string
  role?: string
  staff?: string
  ticket?: string
  fields: string[]
  actions?: string[]
  expires_at: string
  status: string
}
type View = {
  mode: string
  support_enabled: boolean
  support_available: boolean
  admin: boolean
  members: (User & { store: string })[]
  stores: { id: string; region: string; name: string }[]
  customers: Shared[]
  requests: {
    id: string
    customer_id: string
    requester_id: string
    requester_name: string
    created_at: string
  }[]
  grants: Permission[]
  tickets: Permission[]
  audit: { id: string; actor: string; event: string; subject: string; at: string }[]
}
type Props = { session: Session; customers: Customer[]; go: Go }
function Data({ c }: { c: Filtered }) {
  const p = c.profile || {}
  return (
    <div className="ep-fields">
      <h2>
        {c.name || '授权客户'} <small>{c.id}</small>
      </h2>
      {c.stage && <span>{c.stage}</span>}
      {keys.some((k) => k in p) && (
        <dl className="ep-facts">
          {keys
            .filter((k) => k in p)
            .map((k) => (
              <div key={k}>
                <dt>{labels[k]}</dt>
                <dd>
                  {k === 'rooms' && p.rooms && !('rooms_required' in p)
                    ? p.rooms + ' 居'
                    : describe(p as Profile, k)}
                </dd>
              </div>
            ))}
        </dl>
      )}
      {c.history?.map((item, i) => (
        <div key={i}>
          <small>{stamp(item.at)}</small>
          <p>{item.text}</p>
        </div>
      ))}
    </div>
  )
}
function Support() {
  const { portal } = usePortal()
  const client = useQueryClient()
  const [tenant, choose] = useState<string>(),
    [ticket, type] = useState('')
  const [scope, setScope] = useState<{ tenant: string; ticket: string }>()
  const [data, setData] = useState<{ customer: Filtered; expires_at: string }>()
  const [error, warn] = useState('')
  useEffect(() => {
    if (!scope) return
    let active = true,
      next = 0,
      expires = 0
    function stop() {
      if (active) {
        active = false
        setData(undefined)
        setScope(undefined)
      }
    }
    function hide() {
      if (document.hidden) stop()
    }
    async function check() {
      try {
        const result = await api<{ customer: Filtered; expires_at: string }>(
          '/sharing/support/read',
          'POST',
          { ticket: scope!.ticket },
          { 'X-Support-Tenant': scope!.tenant },
        )
        if (!active) return
        const left = Date.parse(result.expires_at) - Date.now()
        if (!(left > 0)) throw new Error('工单已到期。')
        setData(result)
        window.clearTimeout(expires)
        expires = window.setTimeout(stop, left)
        next = window.setTimeout(check, 10000)
      } catch (e) {
        if (active) {
          warn((e as Error).message)
          stop()
        }
      }
    }
    void check()
    document.addEventListener('visibilitychange', hide)
    return () => {
      active = false
      window.clearTimeout(next)
      window.clearTimeout(expires)
      document.removeEventListener('visibilitychange', hide)
    }
  }, [scope])
  return (
    <>
      <Heading
        title="工单查阅"
        desc="只读访问企业授权的字段。每次读取都会记录，离开标签页后自动关闭。"
        actions={
          <Button
            disabled={!!scope}
            icon={<RefreshCw size={16} />}
            onClick={() => client.invalidateQueries({ queryKey: ['/portal'] })}
          >
            刷新企业
          </Button>
        }
      />
      <div className="ep-stack">
        <Panel title="核对企业授权">
          <form
            className="ep-form"
            onSubmit={(e) => {
              e.preventDefault()
              if (scope || !tenant || !ticket.trim()) return
              warn('')
              setData(undefined)
              setScope({ tenant, ticket: ticket.trim() })
            }}
          >
            <Field label="授权企业">
              <Select
                aria-label="授权企业"
                showSearch
                optionFilterProp="label"
                value={tenant}
                disabled={!!scope}
                onChange={choose}
                placeholder="选择企业"
                options={portal.enterprises.map((e) => ({ value: e.id, label: e.name }))}
              />
            </Field>
            <Field label="工单编号">
              <Input
                aria-label="工单编号"
                required
                value={ticket}
                disabled={!!scope}
                maxLength={96}
                onChange={(e) => type(e.target.value)}
              />
            </Field>
            {scope ? (
              <Button
                key="stop"
                htmlType="button"
                onClick={(event) => {
                  // Closing a ticket must never re-submit the form as the buttons swap.
                  event.preventDefault()
                  setScope(undefined)
                  setData(undefined)
                }}
              >
                结束查阅
              </Button>
            ) : (
              <Button key="read" htmlType="submit" type="primary" disabled={!tenant || !ticket.trim()}>
                只读查阅
              </Button>
            )}
          </form>
        </Panel>
        {error && <Alert message={error} type="error" />}
        {scope &&
          (data ? (
            <Panel
              title={'工单 ' + scope.ticket}
              actions={<Badge>只读至 {stamp(data.expires_at)}</Badge>}
            >
              <div className="pad">
                <Data c={data.customer} />
              </div>
            </Panel>
          ) : (
            <Busy />
          ))}
      </div>
    </>
  )
}

function Rule({ v }: { v: View }) {
  const { pending, run, ask } = useAction()
  const [mode, set] = useState(v.mode),
    [support, toggle] = useState(v.support_enabled)
  return (
    <Panel title="企业共享规则" note="共享范围只在本企业生效。切换范围可能使原有交接和代办预览失效。">
      <div className="pad ep-fields">
        <div className="ep-choice">
          {Object.keys(modes).map((m) => (
            <button key={m} aria-pressed={m === mode} onClick={() => set(m)}>
              <b>{modes[m]}</b>
              <small>{hints[m]}</small>
            </button>
          ))}
        </div>
        <div className="between">
          <label className="actions">
            <Switch
              disabled={!v.support_available}
              checked={support}
              onChange={toggle}
              aria-label="允许支持工单"
            />
            {v.support_available ? '允许企业管理员签发临时只读工单' : '试用空间不开放支持工单'}
          </label>
          <Button
            type="primary"
            disabled={pending || (v.mode === mode && v.support_enabled === support)}
            onClick={() =>
              ask(
                '更新共享规则？',
                modes[mode] +
                  '。' +
                  hints[mode] +
                  (v.support_enabled && !support ? ' 此操作将同时撤销现有支持工单。' : ''),
                () =>
                  run('/sharing', { mode, support_enabled: support }, '共享规则已更新', false, 'PATCH'),
              )
            }
          >
            保存共享规则
          </Button>
        </div>
      </div>
    </Panel>
  )
}
function GrantForm({ v, support, close }: { v: View; support: boolean; close: () => void }) {
  const { pending, run, ask } = useAction()
  const [cid, pick] = useState<string>(),
    [scope, specify] = useState('member'),
    [member, choose] = useState<string>(),
    [role, category] = useState('agent'),
    [store, branch] = useState<string>()
  const [ticket, code] = useState(''),
    [staff, operator] = useState(''),
    [permissions, grant] = useState<string[]>([]),
    [allowed, allow] = useState<string[]>([]),
    [minutes, duration] = useState<number | null>(30)
  const company = scope === 'role',
    c = v.customers.find((row) => row.id === cid)
  const home = v.stores.find((s) => s.id === c?.store)
  const eligibleStores = v.stores.filter(
    (s) =>
      !c ||
      s.id === c.store ||
      v.mode === 'company' ||
      v.mode === 'direct' ||
      (v.mode === 'region' && home?.region === s.region),
  )
  const eligibleMembers = v.members.filter(
    (m) => m.id !== c?.owner_id && eligibleStores.some((s) => m.store === s.id),
  )
  const target = eligibleMembers.find((m) => m.id === member)
  const agent = (!company ? target?.role : role) === 'agent' && !support
  const effective = agent ? allowed : []
  const requiresFull =
    effective.includes('profile.save') &&
    (!permissions.includes('name') || !permissions.includes('profile'))
  const ready =
    c &&
    minutes &&
    (support
      ? ticket.trim() && staff.trim()
      : company
        ? eligibleStores.some((s) => s.id === store)
        : !!target) &&
    !requiresFull &&
    (permissions.length || effective.length)
  function send() {
    const payload = {
      customer_id: cid,
      minutes,
      fields: permissions,
      ...(support
        ? { ticket, staff }
        : { actions: effective, ...(company ? { store, role } : { member_id: member }) }),
    }
    const who = support
      ? staff
      : company
        ? v.stores.find((s) => s.id === store)?.name + ' · ' + roleName(role)
        : target?.name
    ask(
      '核对临时授权',
      <>
        <p>
          {c?.name} · {cid} / {who} · {minutes} 分钟
        </p>
        <p>字段　{permissions.map((f) => fields[f]).join('、') || '无额外字段'}</p>
        <p>操作　{effective.map((a) => actions[a]).join('、') || '只读'}</p>
      </>,
      async () => {
        if (!(await run('/sharing/' + (support ? 'tickets' : 'grants'), payload, '授权已生效')))
          return false
        close()
        return true
      },
    )
  }
  return (
    <Drawer
      open
      width={490}
      onClose={close}
      title={support ? '新增只读工单' : '新增临时授权'}
      footer={
        <div className="actions">
          <Button onClick={close}>取消</Button>
          <Button type="primary" disabled={!ready || pending} onClick={send}>
            复核授权
          </Button>
        </div>
      }
    >
      <div className="ep-fields">
        <Field label="客户档案">
          <Select
            aria-label="客户档案"
            showSearch
            optionFilterProp="label"
            placeholder="按客户编号、负责人查找"
            value={cid}
            onChange={(id) => {
              pick(id)
              choose(undefined)
              branch(undefined)
              allow([])
              grant([])
            }}
            options={v.customers.map((row) => ({
              value: row.id,
              label: row.name + ' · ' + row.id + ' · ' + row.owner_name,
            }))}
          />
        </Field>
        {support ? (
          <>
            <Field label="工单编号">
              <Input
                value={ticket}
                aria-label="工单编号"
                maxLength={96}
                onChange={(e) => code(e.target.value)}
              />
            </Field>
            <Field label="平台人员用户名">
              <Input
                value={staff}
                aria-label="平台人员用户名"
                maxLength={32}
                onChange={(e) => operator(e.target.value)}
              />
            </Field>
          </>
        ) : (
          <>
            <Field label="授权范围">
              <Select
                aria-label="授权范围"
                value={scope}
                onChange={(id) => {
                  specify(id)
                  allow([])
                }}
                options={[
                  { value: 'member', label: '指定成员' },
                  { value: 'role', label: '指定门店及角色' },
                ]}
              />
            </Field>
            {company ? (
              <>
                <Field label="门店">
                  <Select
                    aria-label="授权门店"
                    value={store}
                    disabled={!c}
                    onChange={branch}
                    options={eligibleStores.map((s) => ({ value: s.id, label: s.name }))}
                  />
                </Field>
                <Field label="角色">
                  <Select
                    aria-label="授权角色"
                    value={role}
                    onChange={(r) => {
                      category(r)
                      allow([])
                    }}
                    options={['agent', 'manager'].map((value) => ({ value, label: roleName(value) }))}
                  />
                </Field>
              </>
            ) : (
              <Field label="成员">
                <Select
                  aria-label="授权成员"
                  value={member}
                  disabled={!c}
                  placeholder={c ? '选择可授权的成员' : '请先选择客户档案'}
                  notFoundContent="当前共享规则下没有可授权成员"
                  onChange={(id) => {
                    choose(id)
                    allow([])
                  }}
                  showSearch
                  optionFilterProp="label"
                  options={eligibleMembers.map((m) => ({
                    value: m.id,
                    label: m.name + ' · ' + m.store_name + ' · ' + roleName(m.role),
                  }))}
                />
              </Field>
            )}
          </>
        )}
        <Field label="允许查看">
          <Checkbox.Group
            options={Object.entries(fields).map(([value, label]) => ({ value, label }))}
            value={permissions}
            onChange={grant}
          />
        </Field>
        {agent && (
          <Field label="允许代办">
            <Checkbox.Group
              options={Object.entries(actions).map(([value, label]) => ({ value, label }))}
              value={allowed}
              onChange={allow}
            />
          </Field>
        )}
        {requiresFull && <Alert type="warning" message="修改档案还需要授权客户称呼和完整需求。" />}
        <Field label="有效时长（分钟）">
          <InputNumber
            aria-label="有效时长"
            min={1}
            max={10080}
            precision={0}
            value={minutes}
            onChange={duration}
          />
        </Field>
        <p className="hint">
          <Shield size={17} />
          {support
            ? '平台人员仅能查阅上述字段，不可办理业务。'
            : '临时授权不改变客户负责人，每项代办仍须单独确认。'}
        </p>
      </div>
    </Drawer>
  )
}
function Grants({ v, support = false }: { v: View; support?: boolean }) {
  const { pending, run, ask } = useAction()
  const [open, show] = useState(false)
  const rows = support ? v.tickets : v.grants
  return (
    <Panel
      title={support ? '平台支持工单' : '成员临时授权'}
      note={
        support && !v.support_enabled
          ? '如需平台协助，请先开启上方的工单授权。'
          : '到期自动失效，客户转交后须重新授权。'
      }
      actions={
        <Button
          disabled={!v.customers.length || (support && !v.support_enabled)}
          onClick={() => show(true)}
          icon={<Plus size={16} />}
        >
          {support ? '新增工单' : '新增授权'}
        </Button>
      }
    >
      {rows.map((r) => (
        <div className="ep-item" key={r.id}>
          <div>
            <b>
              {support
                ? r.staff + ' · ' + r.ticket
                : r.member_id
                  ? v.members.find((m) => m.id === r.member_id)?.name || r.member_id
                  : v.stores.find((s) => s.id === r.store)?.name + ' · ' + roleName(r.role || '')}
            </b>
            <small>
              {r.customer_id}　{statuses[r.status]}
            </small>
          </div>
          <div>
            {[...r.fields.map((f) => fields[f]), ...(r.actions || []).map((a) => actions[a])].join('、')}
            <small>有效至 {stamp(r.expires_at)}</small>
          </div>
          {r.status === 'active' && (
            <Button
              disabled={pending}
              onClick={() =>
                ask('撤销临时权限？', r.customer_id + ' · 立即终止此项授权。', () =>
                  run(
                    '/sharing/' + (support ? 'tickets' : 'grants') + '/' + r.id + '/revoke',
                    {},
                    '临时权限已撤销',
                  ),
                )
              }
            >
              撤销
            </Button>
          )}
        </div>
      ))}
      {!rows.length && <Empty>{!v.customers.length ? '暂无可授权的客户档案。' : '暂无记录'}</Empty>}
      {open && <GrantForm {...{ v, support }} close={() => show(false)} />}
    </Panel>
  )
}

function SharedDirectory({ v, customers, session, go }: { v: View } & Props) {
  const { pending, run, ask } = useAction()
  const [q, search] = useState(''),
    [selected, pick] = useState(''),
    [action, act] = useState('')
  const rows = v.customers.filter((c) =>
    (c.name + c.owner_name + c.id).toLowerCase().includes(q.trim().toLowerCase()),
  )
  const c = v.customers.find((c) => c.id === selected)
  return (
    <>
      {!!v.requests.length && (
        <Panel title="待处理接手申请" note="发起交接并由接手人确认后，才转移客户与未完成事项。">
          {v.requests.map((r) => (
            <div className="ep-item" key={r.id}>
              <div>
                <b>{customers.find((c) => c.id === r.customer_id)?.name || r.customer_id}</b>
                <small>{r.customer_id}</small>
              </div>
              <span>
                {r.requester_name} 申请接手<small>{stamp(r.created_at)}</small>
              </span>
              <div className="actions">
                <Button
                  disabled={pending}
                  onClick={() =>
                    ask('拒绝本次申请？', r.requester_name + ' · ' + r.customer_id, () =>
                      run('/sharing/requests/' + r.id + '/decline', {}, '已拒绝申请'),
                    )
                  }
                >
                  拒绝
                </Button>
                <Button
                  type="primary"
                  onClick={() => go('P08', r.customer_id, 'accept:' + r.requester_id)}
                >
                  准备交接
                </Button>
              </div>
            </div>
          ))}
        </Panel>
      )}
      <Panel
        title={'可见客户 · ' + rows.length}
        actions={
          <Input
            aria-label="搜索共享客户"
            style={{ width: 220, maxWidth: '100%' }}
            value={q}
            onChange={(e) => search(e.target.value)}
            allowClear
            prefix={<Search size={16} />}
            placeholder="客户编号、负责人"
          />
        }
      >
        {rows.map((row) => (
          <button
            className="ep-item ep-client"
            key={row.id}
            onClick={() => {
              pick(row.id)
              act('')
            }}
          >
            <div>
              <strong>{row.name}</strong>
              <small>{row.id}</small>
            </div>
            <div>
              {row.owner_name} · {v.stores.find((s) => s.id === row.store)?.name || row.store}
              <small>
                {row.stage || '阶段未授权'}　
                {row.actions.length
                  ? '可代办 ' + row.actions.length + ' 项'
                  : row.requested
                    ? '已申请接手'
                    : '只读'}
              </small>
            </div>
            <span>
              {[
                row.profile?.rooms ? row.profile.rooms + ' 居' : '',
                row.profile?.target ? '约 ' + row.profile.target + ' 元/月' : '',
              ]
                .filter(Boolean)
                .join(' · ') || '查看授权内容'}
            </span>
            <ChevronRight size={17} />
          </button>
        ))}
        {!rows.length && (
          <Empty>
            {q ? '未找到匹配记录。' : '暂无可见的共享客户。收到的指定交接可在团队交接页查看。'}
          </Empty>
        )}
      </Panel>
      {c && (
        <Drawer open title="共享客户详情" width={510} onClose={() => pick('')}>
          <div className="ep-fields">
            <Data c={c} />
            <div>负责人　{c.owner_name}</div>
            <div className="actions">
              {c.can_request && (
                <Button
                  disabled={pending || c.requested}
                  type="primary"
                  onClick={() => run('/sharing/requests', { customer_id: c.id }, '已提交接手申请')}
                >
                  {c.requested ? '已申请接手' : '申请接手'}
                </Button>
              )}
              {c.actions.map((a) => (
                <Button key={a} onClick={() => act(a)}>
                  {actions[a]}
                </Button>
              ))}
            </div>
            {c.actions.includes(action) && (
              <Delegate
                key={[c.id, c.version, action].join('-')}
                {...{ session, action, c }}
                label={actions[action]}
                done={() => {
                  act('')
                  pick('')
                }}
              />
            )}
          </div>
        </Drawer>
      )}
    </>
  )
}

function Access(props: Props) {
  const {
    data: v,
    error,
    refetch,
  } = useQuery({
    queryKey: ['/sharing'],
    queryFn: read<View>('/sharing'),
    refetchInterval: 10000,
    staleTime: 0,
    gcTime: 0,
  })
  const [tab, pick] = useState('customers')
  if (!v || error) return <Busy error={error} retry={refetch} />
  return (
    <>
      <Heading
        title="客户共享"
        desc={modes[v.mode] + '　/　' + hints[v.mode]}
        actions={
          <Button icon={<RefreshCw size={16} />} onClick={() => refetch()}>
            刷新
          </Button>
        }
      />
      <div className="ep-stack">
        {v.admin && (
          <div className="tabBar">
            {[
              ['customers', '客户与申请'],
              ['permissions', '规则与授权'],
              ['logs', '审计记录'],
            ].map(([key, title]) => (
              <button key={key} aria-pressed={key === tab} onClick={() => pick(key)}>
                {title}
              </button>
            ))}
          </div>
        )}
        {tab === 'customers' || !v.admin ? (
          <SharedDirectory {...props} v={v} />
        ) : tab === 'permissions' ? (
          <>
            <Rule key={v.mode + String(v.support_enabled)} v={v} />
            <Grants v={v} />
            {v.support_available && <Grants v={v} support />}
          </>
        ) : (
          <Audit logs={v.audit.map((a) => ({ ...a, action: a.event }))} />
        )}
      </div>
    </>
  )
}
export default function Sharing(props: Props) {
  const { portal } = usePortal()
  return portal.platform ? <Support /> : <Access {...props} />
}

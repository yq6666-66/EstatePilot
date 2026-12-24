import { useState } from 'react'
import { Button, Checkbox, Input, Modal, Select } from 'antd'
import { useQueryClient } from '@tanstack/react-query'
import { ArrowUpRight, Building2, LandPlot, Plus, RefreshCw, UserPlus, Users } from 'lucide-react'
import { Badge, Heading, roleName } from '../shared/ui'
import { stamp, type Session, type Go } from '../shared/api'
import { Audit, Empty, Field, Panel, useAction, usePortal, type Invitation, type Member } from './common'

const decisions: Record<string, string> = {
  pending: '待审核',
  approved: '已通过',
  rejected: '已拒绝',
  accepted: '已开通',
  revoked: '已撤销',
  expired: '已过期',
}
const demoRoles = [
  ['zhou', '周宁 · 经纪人'],
  ['xu', '许然 · 经纪人'],
  ['manager', '沈知远 · 店经理'],
]
function terms(inv: Invitation) {
  if (!inv.role || !inv.store_name) return '请与邀请人核实门店和权限'
  return [inv.store_name, roleName(inv.role), inv.admin ? '企业管理员' : '普通成员'].join(' · ')
}

function Invites() {
  const { portal } = usePortal()
  const { pending, run, ask } = useAction()
  return (
    <Panel title="已发邀请" note="对方在「空间与账号」确认后生效。">
      {portal.issued.map((inv) => (
        <div className="ep-item" key={inv.id}>
          <div>
            <b>{inv.name}</b>
            <small>{terms(inv)}</small>
          </div>
          <div>
            {inv.username}
            <small>有效至 {stamp(inv.expires_at)}</small>
          </div>
          <Button
            disabled={pending}
            onClick={() =>
              ask('撤销邀请？', inv.username + ' 将无法再接受「' + terms(inv) + '」的邀请。', () =>
                run('revoke', { id: inv.id }, '已撤销邀请'),
              )
            }
          >
            撤销邀请
          </Button>
        </div>
      ))}
      {!portal.issued.length && <Empty>暂无等待接受的邀请</Empty>}
    </Panel>
  )
}

function Applications() {
  const { portal } = usePortal()
  const { pending, run, ask } = useAction()
  const [name, update] = useState(''),
    [username, assign] = useState('')
  const platform = portal.platform
  function review(id: string, name: string, approve: boolean) {
    ask(
      (approve ? '通过' : '拒绝') + '入驻申请？',
      name + (approve ? ' · 将向申请人发出首位管理员邀请。' : ' · 此次申请将结束。'),
      () => run('review', { id, approve }, approve ? '已向申请人发出邀请' : '已拒绝申请'),
    )
  }
  return (
    <>
      <Panel title={platform ? '企业入驻审核' : '我的入驻申请'}>
        {portal.applications.map((a) => (
          <div className="ep-item" key={a.id}>
            <b>{a.name}</b>
            <span>{a.username}</span>
            {platform && a.status === 'pending' ? (
              <div className="actions">
                <Button disabled={pending} onClick={() => review(a.id, a.name, false)}>
                  拒绝
                </Button>
                <Button disabled={pending} type="primary" onClick={() => review(a.id, a.name, true)}>
                  通过申请
                </Button>
              </div>
            ) : (
              <Badge kind={a.status === 'pending' ? 'warn' : 'muted'}>
                {decisions[a.status] || a.status}
              </Badge>
            )}
          </div>
        ))}
        {!portal.applications.length && <Empty>{platform ? '暂无企业提交申请' : '暂无申请记录'}</Empty>}
      </Panel>
      <Panel
        title={platform ? '邀请企业入驻' : '申请开通企业'}
        note={
          platform
            ? '邀请指定的注册账号担任企业首位管理员。'
            : '审核通过后接受邀请，获取独立企业空间。个人试用数据不会迁入。'
        }
      >
        <form
          className="ep-form"
          onSubmit={async (e) => {
            e.preventDefault()
            const send = async () => {
              if (
                await run(
                  platform ? 'onboard' : 'apply',
                  platform ? { name, username } : { name },
                  platform ? '已发出入驻邀请' : '申请已提交',
                )
              ) {
                update('')
                assign('')
                return true
              }
              return false
            }
            if (platform) ask('发出管理员邀请？', username + ' 将获得 ' + name + ' 的管理员邀请。', send)
            else await send()
          }}
        >
          <Field label="企业名称">
            <Input
              aria-label="企业名称"
              required
              maxLength={40}
              placeholder="输入虚构企业名称"
              value={name}
              onChange={(e) => update(e.target.value)}
            />
          </Field>
          {platform && (
            <Field label="管理员用户名">
              <Input
                aria-label="管理员用户名"
                required
                maxLength={32}
                value={username}
                onChange={(e) => assign(e.target.value)}
              />
            </Field>
          )}
          <Button
            type="primary"
            htmlType="submit"
            loading={pending}
            disabled={!name.trim() || (platform && !username.trim())}
          >
            {platform ? '发送管理员邀请' : '提交入驻申请'}
          </Button>
        </form>
      </Panel>
    </>
  )
}

function Spaces({ session, go }: { session: Session; go: Go }) {
  const { portal, space } = usePortal()
  const { pending, run, ask } = useAction()
  const client = useQueryClient()
  const trial = portal.spaces.some((s) => s.kind === 'trial')
  return (
    <>
      <Panel
        title="我的空间"
        note={
          portal.spaces.length
            ? '切换空间或角色会刷新已打开的页面，请先保存进度。'
            : '账号已可用。你可以接受企业邀请，也可以提交入驻申请。'
        }
      >
        {portal.spaces.map((s) => (
          <div className="ep-item" key={s.id}>
            <div className="ep-leading">
              {s.kind === 'trial' ? <LandPlot size={23} /> : <Building2 size={23} />}
              <div>
                <strong>{s.name}</strong>
                <small>
                  {s.store_name || s.store}
                  {s.admin ? ' · 管理员' : ''}
                </small>
              </div>
            </div>
            <div>
              {s.expires_at ? (
                <>
                  <span>{portal.guest ? '临时体验' : '个人试用'}</span>
                  <small>到期 {stamp(s.expires_at)}</small>
                </>
              ) : (
                '企业空间'
              )}
            </div>
            {s.id === space?.id ? (
              <Badge>当前空间</Badge>
            ) : (
              <Button
                icon={<ArrowUpRight size={16} />}
                disabled={pending}
                onClick={() => run('switch', { id: s.id }, '', true)}
              >
                进入空间
              </Button>
            )}
          </div>
        ))}
        {!trial && !portal.guest && (
          <div className="ep-quiet between">
            {portal.trial_full ? (
              <>
                <div>
                  <strong>个人试用名额暂满</strong>
                  <p className="sub">稍后可再试，加入企业不占用试用名额。</p>
                </div>
                <Button
                  icon={<RefreshCw size={16} />}
                  onClick={() => client.invalidateQueries({ queryKey: ['/portal'] })}
                >
                  刷新名额
                </Button>
              </>
            ) : (
              <Button disabled={pending} onClick={() => run('trial', {}, '', true)}>
                创建个人试用空间
              </Button>
            )}
          </div>
        )}
        {space?.kind === 'trial' && (
          <div className="ep-demo-roles">
            <div>
              <b>切换试用角色</b>
              <p className="sub">当前展示 {session.user.name} 的视角，试用数据在本空间内保留。</p>
            </div>
            <div className="actions">
              {demoRoles.map(([id, name]) => (
                <Button
                  key={id}
                  type={id === session.user.id ? 'primary' : 'default'}
                  aria-pressed={id === session.user.id}
                  disabled={pending}
                  onClick={() =>
                    id === session.user.id
                      ? go(id === 'manager' ? 'P09' : 'P02')
                      : run('switch', { id: space.id, account_id: id }, '', true)
                  }
                >
                  {name}
                </Button>
              ))}
            </div>
          </div>
        )}
      </Panel>
      {portal.guest ? (
        <aside className="advice">
          <h2>正在使用临时空间</h2>
          <p>游客可以切换模拟角色。退出后注册试用账号，即可申请开通企业或接受企业邀请。</p>
          <Button onClick={() => run('logout', {}, '', true)}>退出游客体验</Button>
        </aside>
      ) : (
        <>
          <Panel title="收到的邀请" note="只接受你认识的企业邀请。接受后将进入该企业。">
            {portal.invitations.map((inv) => (
              <div className="ep-item" key={inv.token}>
                <div>
                  <b>{inv.name}</b>
                  <small>{terms(inv)}</small>
                </div>
                <small>有效至 {stamp(inv.expires_at)}</small>
                <Button
                  type="primary"
                  disabled={pending}
                  onClick={() =>
                    ask(
                      '加入 ' + inv.name + '？',
                      <>
                        <p>{terms(inv)}</p>
                        <p>确认后进入企业空间，个人试用数据不会迁入。</p>
                      </>,
                      () => run('accept', { token: inv.token }, '', true),
                    )
                  }
                >
                  接受邀请
                </Button>
              </div>
            ))}
            {!portal.invitations.length && <Empty>暂无待确认邀请</Empty>}
          </Panel>
          <Applications />
        </>
      )}
    </>
  )
}

function MemberEdit({ member, close }: { member: Member; close: () => void }) {
  const { portal } = usePortal()
  const { pending, run } = useAction()
  const [admin, change] = useState(member.admin),
    [enabled, enable] = useState(member.enabled),
    [successor, transfer] = useState<string>()
  const candidates = portal.members.filter(
    (m) =>
      m.store === member.store && m.account_id !== member.account_id && m.role === 'agent' && m.enabled,
  )
  return (
    <Modal
      open
      title={'管理成员 · ' + member.name}
      okText="确认变更"
      cancelText="取消"
      confirmLoading={pending}
      onCancel={close}
      onOk={async () => {
        if (
          await run(
            'member',
            { username: member.username, enabled, admin, successor: enabled ? undefined : successor },
            '成员设置已更新',
            portal.principal === member.username,
          )
        )
          close()
      }}
    >
      <div className="ep-fields">
        <Checkbox checked={enabled} onChange={(e) => enable(e.target.checked)}>
          允许访问本企业
        </Checkbox>
        <Checkbox checked={admin} disabled={!enabled} onChange={(e) => change(e.target.checked)}>
          企业管理员
        </Checkbox>
        {!enabled && member.role === 'agent' && (
          <Field label="接管经纪人">
            <Select
              aria-label="接管经纪人"
              value={successor}
              onChange={transfer}
              allowClear
              placeholder="仍有客户时必须指定"
              options={candidates.map((m) => ({
                value: m.account_id,
                label: m.name + ' · ' + m.username,
              }))}
            />
          </Field>
        )}
        <p className="sub">
          {!enabled
            ? '停用后立即失去企业访问权限。请核实未结业务的接管人。'
            : '最后一位管理员退出前，需先完成管理员交接。'}
        </p>
      </div>
    </Modal>
  )
}

function Members({ action }: { action?: string }) {
  const { portal, space } = usePortal()
  const { pending, run, ask } = useAction()
  const [storeName, setStoreName] = useState(''),
    [region, setRegion] = useState('')
  const [username, setUser] = useState(''),
    [store, setStore] = useState(space?.store),
    [role, setRole] = useState('agent'),
    [admin, setAdmin] = useState(false)
  const [chosen, manage] = useState<Member>()
  const [tab, select] = useState(action === 'stores' ? 'stores' : 'staff')
  if (!space?.admin) return <Empty>无权管理本企业的成员。</Empty>
  function invite() {
    ask(
      '邀请成员加入企业？',
      username +
        ' · ' +
        portal.stores.find((s) => s.id === store)?.name +
        ' · ' +
        roleName(role) +
        (admin ? ' · 企业管理员' : ''),
      async () => {
        if (!(await run('invite', { username, store, role, admin }, '已向该账号发出邀请'))) return false
        setUser('')
        setAdmin(false)
        return true
      },
    )
  }
  return (
    <>
      <div className="tabBar">
        {[
          ['staff', '成员与邀请'],
          ['stores', '门店与房源'],
          ['logs', '操作记录'],
        ].map(([id, label]) => (
          <button key={id} aria-pressed={id === tab} onClick={() => select(id)}>
            {label}
          </button>
        ))}
      </div>
      {tab === 'staff' ? (
        <>
          <Panel title={'企业成员 · ' + portal.members.length}>
            {portal.members.map((m) => (
              <div className="ep-item" key={m.account_id}>
                <div className="ep-leading">
                  <span className="headBadge">{m.name[0]}</span>
                  <div>
                    <b>{m.name}</b>　{!m.enabled && <Badge kind="warn">已停用</Badge>}
                    <small>{m.username}</small>
                  </div>
                </div>
                <span>
                  {portal.stores.find((s) => s.id === m.store)?.name || m.store} · {roleName(m.role)}
                  {m.admin ? ' · 管理员' : ''}
                </span>
                <Button onClick={() => manage(m)}>管理成员</Button>
              </div>
            ))}
          </Panel>
          <Panel title="添加成员" note="按用户名邀请已注册的账号，待本人接受。">
            <div className="ep-form">
              <Field label="用户名">
                <Input
                  aria-label="成员用户名"
                  value={username}
                  maxLength={32}
                  onChange={(e) => setUser(e.target.value)}
                />
              </Field>
              <Field label="所属门店">
                <Select
                  aria-label="所属门店"
                  value={store}
                  onChange={setStore}
                  options={portal.stores.map((s) => ({ value: s.id, label: s.name }))}
                />
              </Field>
              <Field label="业务角色">
                <Select
                  aria-label="业务角色"
                  value={role}
                  onChange={setRole}
                  options={['agent', 'manager'].map((value) => ({ value, label: roleName(value) }))}
                />
              </Field>
              <Checkbox checked={admin} onChange={(e) => setAdmin(e.target.checked)}>
                授予企业管理权
              </Checkbox>
              <Button
                type="primary"
                disabled={!username.trim() || !store || pending}
                icon={<UserPlus size={16} />}
                onClick={invite}
              >
                发出邀请
              </Button>
            </div>
          </Panel>
          <Invites />
          {chosen && <MemberEdit member={chosen} close={() => manage(undefined)} />}
        </>
      ) : tab === 'stores' ? (
        <>
          <Panel
            title={'企业门店 · ' + portal.stores.length}
            note="使用相同区域名称将门店分组，供区域共享规则使用。"
          >
            {portal.stores.map((s) => (
              <div className="ep-item" key={s.id}>
                <b>{s.name}</b>
                <span>{s.region}</span>
                <span>
                  <Users size={16} /> {portal.members.filter((m) => m.store === s.id && m.enabled).length}{' '}
                  人
                </span>
              </div>
            ))}
            <form
              className="ep-form"
              onSubmit={async (e) => {
                e.preventDefault()
                if (await run('stores', { name: storeName, region }, '已创建门店')) {
                  setStoreName('')
                  setRegion('')
                }
              }}
            >
              <Field label="新门店名称">
                <Input
                  aria-label="新门店名称"
                  value={storeName}
                  maxLength={32}
                  onChange={(e) => setStoreName(e.target.value)}
                />
              </Field>
              <Field label="所属区域">
                <Input
                  aria-label="所属区域"
                  value={region}
                  placeholder="例如 总部"
                  maxLength={24}
                  onChange={(e) => setRegion(e.target.value)}
                />
              </Field>
              <Button
                type="primary"
                htmlType="submit"
                loading={pending}
                disabled={!storeName.trim() || !region.trim()}
                icon={<Plus size={16} />}
              >
                创建门店
              </Button>
            </form>
          </Panel>
          <Panel title="合成房源库" note="向当前企业加载 300 套虚构房源。">
            <div className="ep-quiet">
              <Button
                disabled={pending}
                onClick={() =>
                  ask('载入模拟房源？', space.name + ' · 仅用于模拟业务。', () =>
                    run('seed', {}, '模拟房源已载入'),
                  )
                }
              >
                载入模拟房源
              </Button>
            </div>
          </Panel>
        </>
      ) : (
        <Audit logs={portal.logs} />
      )}
    </>
  )
}

export default function Organization({
  page,
  session,
  go,
  action,
}: {
  page: string
  session: Session
  go: Go
  action?: string
}) {
  const { portal, space } = usePortal()
  const client = useQueryClient()
  return (
    <>
      <Heading
        title={portal.platform ? '平台运营' : page === 'members' ? '门店与成员' : '空间与账号'}
        desc={
          portal.platform
            ? '审核企业申请，向指定管理员发出邀请。平台账号不可办理企业业务。'
            : page === 'members'
              ? space?.name
              : portal.guest
                ? '游客体验'
                : '登录账号 · ' + portal.principal
        }
        actions={
          <Button
            icon={<RefreshCw size={16} />}
            onClick={() => client.invalidateQueries({ queryKey: ['/portal'] })}
          >
            刷新
          </Button>
        }
      />
      <div className="ep-stack">
        {portal.platform ? (
          <>
            <Applications />
            <Invites />
            <Panel title={'已开通企业 · ' + portal.enterprises.length}>
              {portal.enterprises.map((e) => (
                <div className="ep-item" key={e.id}>
                  <b>{e.name}</b>
                  <span className="meta">{e.id}</span>
                </div>
              ))}
              {!portal.enterprises.length && <Empty>尚未开通企业</Empty>}
            </Panel>
            <Audit logs={portal.logs} />
          </>
        ) : page === 'members' ? (
          <Members action={action} />
        ) : (
          <Spaces {...{ session, go }} />
        )}
      </div>
    </>
  )
}

import { useEffect, useState, useContext, lazy, Suspense } from 'react'
import { App as Ant, Button, Input, Modal, Dropdown, Drawer, Select, Alert, Switch } from 'antd'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Bell,
  CalendarDays,
  ChevronDown,
  CircleHelp,
  Clock,
  Flag,
  Info,
  LayoutGrid,
  ListChecks,
  LogOut,
  Menu,
  Search,
  UserRound,
  ArrowRightLeft,
  ChartNoAxesCombined,
  House,
  SlidersHorizontal,
  ChartPie,
  Building2,
  Network,
  BookOpenCheck,
  Cpu,
  UsersRound,
  PanelsTopLeft,
  ArrowDownUp,
} from 'lucide-react'
import { Brand, Busy, Mode, roleName } from './shared/ui'
import {
  api,
  read,
  stamp,
  type User,
  type Session,
  type Customer,
  type Go,
  type Listing,
} from './shared/api'
import Workbench from './features/Workbench'
import { useInbox } from './features/useInbox'
import Customers from './features/Customers'
import ReviewProfile from './features/ReviewProfile'
import Matches from './features/Matches'
import type { ModelOverview } from './features/ModelCenter'
import { ModelAccess } from './features/ModelSubmission'
import { WorkspaceContext } from './shared/workspace'
import { channel, PortalContext, portalTitles, restart, type Portal } from './portal/common'
import EnterpriseLogin from './portal/Login'
const Organization = lazy(() => import('./portal/Organization'))
const Sharing = lazy(() => import('./portal/Sharing'))
const ModelCenter = lazy(() => import('./features/ModelCenter'))
const Receipts = lazy(() => import('./features/Receipts'))
const Workflow = lazy(() => import('./features/workflow'))
const sections = [
  [
    '工作空间',
    [
      ['P02', '工作台', LayoutGrid],
      ['tasks', '我的待办', ListChecks],
    ],
  ],
  [
    '业务管理',
    [
      ['P03', '客户档案', UserRound],
      ['P05', '房源库', House],
      ['P07', '带看记录', Flag],
      ['P06', '跟进日程', CalendarDays],
      ['P08', '团队交接', ArrowRightLeft],
    ],
  ],
  [
    '管理分析',
    [
      ['P09', '门店看板', ChartPie],
      ['P10', 'AI 效果', ChartNoAxesCombined],
    ],
  ],
] as const
const titles: Record<string, string> = Object.fromEntries(
  sections.flatMap((s) => s[1].map((x) => [x[0], x[1]])),
)
function Help({ enterprise }: { enterprise: boolean }) {
  return (
    <div className="help-body">
      <p>客户和房源均为虚构，样例回放使用固定草稿，请勿输入真实客户资料。</p>
      {enterprise && (
        <>
          <h3>进入企业空间</h3>
          <p>
            可先用游客身份体验。注册后，在「空间与账号」申请企业或接受邀请。个人试用空间连续闲置 7
            天后清理。企业权限与真实模型特邀资格单独授予。
          </p>
        </>
      )}
      <h3>第一次使用</h3>
      <p>
        以周宁进入工作台，选择林女士，点击「核对需求」。在变更核对中查看原话、采纳预算例外并确认保存。补充日常通勤后查看房源匹配。
      </p>
      <h3>后续操作</h3>
      <p>
        客户时间未定时可以单独建提醒。预约与发送需逐笔确认，仅写入演示日程和模拟发件箱。交接时切换为许然核对并接收。
      </p>
      <h3>手工模式</h3>
      <p>
        点击顶部运行模式切换。非固定样例可直接填写，所有变更仍需审核。演示时间可向后推进，不影响电脑时钟。
      </p>
    </div>
  )
}
function Login({ signed, help }: { signed: (s: Session) => void; help: () => void }) {
  const q = useQuery({ queryKey: ['/accounts'], queryFn: read<User[]>('/accounts') })
  const [id, choose] = useState('zhou'),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('')
  async function sign() {
    setBusy(true)
    setError('')
    try {
      signed(await api<Session>('/sessions', 'POST', { user_id: id }))
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <main className="login">
      <aside>
        <Brand />
        <div className="loginRule" />
        <h1>AI 房产经纪业务助手</h1>
        <p>RESIDENTIAL LEASING</p>
      </aside>
      <div className="loginForm">
        <div>
          <div className="between loginTop">
            <b>松石路店　 /　 演示环境</b>
            <button onClick={help}>
              <CircleHelp size={17} /> 帮助
            </button>
          </div>
          <h1>登录工作台</h1>
          <p className="sub">选择已授权的演示账号，查看对应角色的工作内容。</p>
          {q.data ? (
            <>
              <label htmlFor="loginAs">演示账号</label>
              <Select
                id="loginAs"
                className="accountSelect"
                value={id}
                onChange={choose}
                popupMatchSelectWidth
                options={q.data.map((u) => ({
                  value: u.id,
                  label: (
                    <span className="userItem">
                      <span className="headBadge">{u.name[0]}</span>
                      <span>
                        <b>{u.name}</b>
                        <small>{roleName(u.role)}　/　松石路店</small>
                      </span>
                    </span>
                  ),
                }))}
              />
              <div className="modeLine">
                <b>运行模式</b>
                <Mode mode="replay" />
              </div>
              <p className="loginNote">
                使用虚构客户和房源，按固定样例展示 AI 建议。
                <br />
                预约只写入演示日程，消息只写入模拟发件箱。
              </p>
              {error && <Alert type="error" message={error} />}
              <Button block type="primary" loading={busy} onClick={sign}>
                进入我的工作台
              </Button>
              <div className="hint">
                <Info size={16} />
                切换账号后，需重新登录并按新身份加载数据。
              </div>
            </>
          ) : (
            <Busy error={q.error} retry={() => q.refetch()} />
          )}
        </div>
      </div>
    </main>
  )
}
type Route = { page: string; id?: string; action?: string }
function Desk({
  session,
  update,
  exit,
  showHelp,
}: {
  session: Session
  update: (s: Session) => void
  exit: () => void
  showHelp: () => void
}) {
  const { message } = Ant.useApp(),
    client = useQueryClient()
  const { user, mode } = session,
    agent = user.role === 'agent'
  const portal = useContext(PortalContext)
  const space = portal?.spaces.find((s) => s.id === portal.active)
  const hasDesk = !portal || !!space
  const store = space?.store_name || space?.store || '松石路店'
  const hub = portal?.platform ? 'operations' : 'spaces'
  const extra = portal
    ? ([
        [hub, portal.platform ? Building2 : PanelsTopLeft],
        ...(space?.admin ? [['members', UsersRound] as const] : []),
        ...(space ? [['access', Network] as const] : []),
        ...(portal.platform ? [['support', BookOpenCheck] as const] : []),
        ...(space || portal.platform ? [['models', Cpu] as const] : []),
      ] as const)
    : []
  const [route, setRoute] = useState<Route>({
    page: !hasDesk ? hub : agent ? 'P02' : user.role === 'manager' ? 'P09' : 'P10',
  })
  const { page, id, action } = route
  const enterprisePage = !!portal && !!portalTitles[page]
  const [panel, setPanel] = useState(''),
    [search, setSearch] = useState(''),
    [clock, setClock] = useState(''),
    [large, setLarge] = useState(false)
  const cust = useQuery({
    queryKey: ['/customers'],
    queryFn: read<Customer[]>('/customers'),
    enabled: agent,
  })
  const customers = cust.data || [],
    customer = customers.find((c) => c.id === id) ?? null
  const modelAgent = agent && !!space && !portal?.platform && !portal?.guest
  const modelKey = ['/models', space?.id, portal?.principal, user.id, portal?.platform, space?.admin]
  const modelAccess = useQuery({
    queryKey: modelKey,
    queryFn: read<ModelOverview>('/models'),
    enabled: modelAgent && !enterprisePage,
    select: (d) => d.invites.find((i) => i.valid)?.tasks ?? [],
  })
  const modelTasks = modelAgent && !modelAccess.isError ? (modelAccess.data ?? []) : []
  const showModels = modelTasks.includes('requirements')
  const access = modelTasks.length
    ? {
        tasks: modelTasks,
        redact: [
          user.id,
          user.name,
          portal?.principal ?? '',
          ...customers.flatMap((c) => [c.name, c.id]),
          ...(portal?.members ?? []).flatMap((m) => [m.name, m.account_id, m.username]),
        ],
      }
    : null
  const inbox = useInbox(session, agent)
  const { pending } = inbox
  const homes = useQuery({
    queryKey: ['/listings'],
    queryFn: read<Listing[]>('/listings'),
    enabled: agent && panel === 'search',
  })
  const refresh = () => {
    void client.invalidateQueries()
  }
  const go: Go = (page, id, action) => {
    setPanel('')
    setSearch('')
    // Invitations and enterprise approvals can be accepted by another account while this desk is open.
    if (portal && [hub, 'members', 'support'].includes(page)) {
      void client.invalidateQueries({ queryKey: ['/portal'] })
    }
    // Another agent may have handed off a client while this desk was open.
    if (agent && (page === 'P02' || page === 'tasks')) {
      inbox.retry()
      void client.invalidateQueries({ queryKey: ['/customers'] })
    }
    setRoute({ page, id, action })
    window.scrollTo(0, 0)
  }
  const active = page === 'P04' ? 'P03' : page
  const openMode = () => {
    setClock(stamp(session.now).replace(' ', 'T'))
    setPanel('mode')
  }
  async function changeMode() {
    try {
      update(
        await api<Session>('/session/mode', 'PATCH', { mode: mode === 'manual' ? 'replay' : 'manual' }),
      )
      setPanel('')
      refresh()
    } catch (e) {
      message.error((e as Error).message)
    }
  }
  async function advance() {
    try {
      update(await api<Session>('/demo/clock', 'POST', { now: clock + ':00+08:00' }))
      setPanel('')
      refresh()
      message.success('演示时间已更新')
    } catch (e) {
      message.error((e as Error).message)
    }
  }
  const nav = (
    <>
      <Brand />
      <nav>
        {hasDesk &&
          sections.map(([name, items], i) =>
            i < 2 !== agent ? null : (
              <div key={name}>
                <div className="navTitle">{name}</div>
                {items.map(([key, label, I]) =>
                  user.role === 'evaluator' && key !== 'P10' ? null : (
                    <button
                      key={key}
                      title={label}
                      aria-label={label}
                      aria-current={active === key ? 'page' : undefined}
                      onClick={() => go(key)}
                    >
                      <I size={18} />
                      <span>{label}</span>
                      {key === 'tasks' && inbox.total !== null && <small>{inbox.total}</small>}
                    </button>
                  ),
                )}
              </div>
            ),
          )}
        {portal && (
          <div>
            <div className="navTitle">{portal.platform ? '管理控制台' : '组织协作'}</div>
            {extra.map(([key, Icon]) => (
              <button
                key={key}
                aria-label={portalTitles[key]}
                title={portalTitles[key]}
                aria-current={active === key ? 'page' : undefined}
                onClick={() => go(key)}
              >
                <Icon size={18} />
                <span>{portalTitles[key]}</span>
              </button>
            ))}
          </div>
        )}
      </nav>
      <div className="etch" />
      <Dropdown
        trigger={['click']}
        placement="topLeft"
        menu={{
          items: [
            ...(agent ? [{ key: 'receipts', label: '操作回执', icon: <ListChecks size={15} /> }] : []),
            { key: 'help', label: '使用帮助', icon: <CircleHelp size={15} /> },
            { key: 'prefs', label: '界面偏好', icon: <SlidersHorizontal size={15} /> },
            { key: 'exit', label: '切换账号 / 退出', icon: <LogOut size={15} /> },
          ],
          onClick: ({ key }) => {
            setPanel('')
            if (key === 'exit') exit()
            if (key === 'receipts') setPanel('receipts')
            if (key === 'help') showHelp()
            if (key === 'prefs') setPanel('prefs')
          },
        }}
      >
        <button className="person" aria-label="账号菜单">
          <span className="headBadge">{user.name[0]}</span>
          <span className="identity">
            <b>{user.name}</b>
            <small>
              {hasDesk ? store + ' · ' + roleName(user.role) : portal?.platform ? '平台运营' : '个人账号'}
            </small>
          </span>
          <ChevronDown size={15} />
        </button>
      </Dropdown>
    </>
  )
  const find = (s: string) => s.toLowerCase().includes(search.toLowerCase().trim())
  return (
    <WorkspaceContext.Provider
      value={{ store, examples: !portal || !!space?.sample, admin: !!space?.admin }}
    >
      <div className={'ep-shell' + (large ? ' large' : '') + (portal ? ' ep-cloud' : '')}>
        <aside className="side">{nav}</aside>
        <Drawer
          open={panel === 'menu'}
          width={258}
          onClose={() => setPanel('')}
          placement="left"
          closable={false}
          styles={{ body: { padding: 0 } }}
        >
          <aside className="side mobileSide">{nav}</aside>
        </Drawer>
        <main className="main">
          <header className="toolbar">
            <button className="mobile-menu" aria-label="菜单" onClick={() => setPanel('menu')}>
              <Menu size={21} />
            </button>
            <div className="crumb">
              {customer ? (
                <>
                  <button onClick={() => go('P03')}>客户档案</button>
                  <i>/</i>
                  <button onClick={() => go('P03', id)}>{customer.name}</button>
                </>
              ) : (
                <span>
                  {enterprisePage
                    ? portal.platform
                      ? '平台管理'
                      : '组织协作'
                    : agent
                      ? '工作空间'
                      : '管理分析'}
                </span>
              )}
              <i>/</i>
              <strong>{page === 'P04' ? '需求核对' : titles[page] || portalTitles[page]}</strong>
            </div>
            <div className="tools">
              {agent && (
                <button onClick={() => setPanel('search')} aria-label="搜索">
                  <Search size={17} />
                  <span>搜索</span>
                </button>
              )}
              {hasDesk && (
                <button onClick={openMode} aria-label="运行模式和演示时间">
                  <Clock size={16} />
                  {page === 'models' || (page === 'P04' && action?.startsWith('draft:'))
                    ? '录入设置'
                    : mode === 'manual'
                      ? '手工录入'
                      : '样例回放'}
                </button>
              )}
              {portal ? (
                <button
                  className="ep-space-name"
                  aria-label={portal.platform ? '平台运营' : '空间切换'}
                  onClick={() => go(hub)}
                >
                  <ArrowDownUp size={16} />
                  <b>{space?.name || portal.principal}</b>
                </button>
              ) : (
                <span>
                  松石路店
                  {session.instance && session.instance !== 'demo' ? ' · ' + session.instance : ''}
                </span>
              )}
              {agent && (
                <button aria-label="待办通知" onClick={() => setPanel('notice')}>
                  <Bell size={18} />
                </button>
              )}
            </div>
          </header>
          <div className="content">
            {enterprisePage ? (
              <Suspense fallback={<Busy />}>
                {page === 'models' ? (
                  <ModelCenter
                    platform={portal.platform}
                    admin={!!space?.admin}
                    tenant={space?.id || ''}
                    modelKey={modelKey}
                    startWithCases={action === 'requirements'}
                    review={
                      modelAgent
                        ? {
                            customers,
                            openDraft: (draft) => {
                              void client.invalidateQueries({ queryKey: ['/drafts'] })
                              void client.invalidateQueries({ queryKey: modelKey })
                              go('P04', draft.customer_id || undefined, 'draft:' + draft.id)
                            },
                          }
                        : undefined
                    }
                  />
                ) : page === 'access' || page === 'support' ? (
                  <Sharing {...{ go, session, customers }} />
                ) : (
                  <Organization key={page} {...{ page, go, session, action }} />
                )}
              </Suspense>
            ) : agent && (!cust.data || cust.error) ? (
              <Busy error={cust.error} retry={() => cust.refetch()} />
            ) : id && !customer && cust.isFetching ? (
              <Busy />
            ) : id && !customer ? (
              <div className="empty">
                当前无权查看该客户。<Button onClick={() => go('P02')}>回工作台</Button>
              </div>
            ) : (
              <Suspense fallback={<Busy />}>
                <ModelAccess.Provider value={access}>
                  <div key={[page, id, action, user.id].join(':')}>
                    {page === 'P02' || page === 'tasks' ? (
                      <Workbench
                        {...{ session, customers, go, showModels, inbox }}
                        all={page === 'tasks'}
                      />
                    ) : page === 'P03' ? (
                      <Customers {...{ customers, customer, go, refresh }} />
                    ) : page === 'P04' ? (
                      <ReviewProfile {...{ customer, go, refresh, session, action, showModels }} />
                    ) : page === 'P05' ? (
                      <Matches {...{ customers, customer, go, action }} />
                    ) : (
                      <Workflow
                        {...{ page, session, customer, customers, go, refresh }}
                        initialAction={action}
                      />
                    )}
                  </div>
                </ModelAccess.Provider>
              </Suspense>
            )}
          </div>
        </main>
        {agent && panel === 'receipts' && (
          <Suspense fallback={<Busy />}>
            <Receipts close={() => setPanel('')} refresh={refresh} />
          </Suspense>
        )}
        <Modal open={panel === 'prefs'} title="界面偏好" onCancel={() => setPanel('')} footer={null}>
          <div className="between">
            放大工作区
            <Switch checked={large} onChange={setLarge} />
          </div>
        </Modal>
        <Modal
          open={panel === 'mode'}
          title="运行模式与演示时间"
          onCancel={() => setPanel('')}
          footer={null}
        >
          <div className="between">
            <Mode mode={mode} />
            <Button onClick={changeMode}>切换为{mode === 'manual' ? '样例回放' : '手工录入'}</Button>
          </div>
          <p className="sub">仅影响后续录入。回放限内置对话，手工模式不调用模型。</p>
          {(!portal || space?.kind === 'trial') && (
            <>
              <h3>
                门店演示时间 <small>副本 {session.instance || 'demo'}</small>
              </h3>
              <div className="actions">
                <Input
                  aria-label="演示时间"
                  style={{ width: 234 }}
                  type="datetime-local"
                  value={clock}
                  onChange={(e) => setClock(e.target.value)}
                />
                <Button
                  disabled={!clock || clock <= stamp(session.now).replace(' ', 'T')}
                  onClick={advance}
                >
                  确认推进时间
                </Button>
              </div>
              <p className="hint">
                <Info size={16} />
                {portal
                  ? '仅影响当前试用空间，不改变到期时间。'
                  : '所有演示账号共用北京时间，只能向后推进。'}
              </p>
            </>
          )}
        </Modal>
        <Drawer
          open={panel === 'search' || panel === 'notice'}
          title={panel === 'search' ? '搜索工作空间' : '待办通知'}
          onClose={() => {
            setPanel('')
            setSearch('')
          }}
          width={430}
        >
          {panel === 'search' && (
            <>
              <Input
                allowClear
                autoFocus
                placeholder="客户、房源编号或跟进事项"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
              <h3>我的客户</h3>
              {customers
                .filter((c) => find(c.id + c.name))
                .map((c) => (
                  <button className="searchRow" key={c.id} onClick={() => go('P03', c.id)}>
                    {c.name}
                    <small>{c.id}</small>
                  </button>
                ))}
              <h3>门店房源</h3>
              {homes.data
                ?.filter((h) => find(h.id + h.name))
                .slice(0, 8)
                .map((h) => (
                  <button className="searchRow" key={h.id} onClick={() => go('P05', undefined, h.id)}>
                    {h.name}
                    <small>{h.id}</small>
                  </button>
                ))}
            </>
          )}
          <h3>待处理任务</h3>
          {pending
            .filter((t) => find(t.customer_name + t.title + t.id))
            .map((t) => (
              <button className="searchRow" key={t.id} onClick={() => go('P06', t.customer_id, t.id)}>
                {t.customer_name} · {t.title}
                <small>{stamp(t.due_at).slice(5)}</small>
              </button>
            ))}
          {!pending.length && <p>暂无待处理任务</p>}
        </Drawer>
      </div>
    </WorkspaceContext.Provider>
  )
}
export default function App() {
  const qc = useQueryClient(),
    { message } = Ant.useApp()
  const [help, setHelp] = useState(false)
  const boot = useQuery({ queryKey: ['/portal'], queryFn: read<Portal>('/portal'), staleTime: 20000 })
  const portal = boot.data?.enabled ? boot.data : null
  const enter = !!boot.data && (!portal || !!portal.active)
  const q = useQuery({
    queryKey: ['/session'],
    enabled: enter,
    queryFn: async () => {
      try {
        return await api<Session>('/session')
      } catch (e) {
        if (portal) throw e
        return null
      }
    },
  })
  const update = (s: Session) => qc.setQueryData(['/session'], s)
  function clear() {
    if (portal) {
      window.location.reload()
      return
    }
    qc.removeQueries({ predicate: (x) => x.queryKey[0] !== '/session' })
    qc.setQueryData(['/session'], null)
  }
  useEffect(() => {
    window.addEventListener('session-expired', clear)
    const c = portal && typeof BroadcastChannel !== 'undefined' ? new BroadcastChannel(channel) : null
    if (c) c.onmessage = () => window.location.reload()
    return () => {
      window.removeEventListener('session-expired', clear)
      c?.close()
    }
  })
  async function exit() {
    try {
      if (portal) {
        await api('/portal/logout', 'POST', {})
        restart()
        return
      }
      await api('/session', 'DELETE')
      clear()
    } catch {
      message.error('退出失败，请检查连接。')
    }
  }
  const identity = portal?.principal || (portal?.guest ? '游客' : '')
  const session = enter
    ? q.data
    : identity
      ? {
          user: { id: identity, name: identity, role: portal?.platform ? 'platform' : 'user' },
          now: '',
          mode: '',
          env: 'enterprise',
        }
      : null
  return (
    <PortalContext.Provider value={portal}>
      {boot.isLoading || q.isLoading ? (
        <Busy />
      ) : boot.error || q.error ? (
        <Busy error={boot.error || q.error} retry={() => window.location.reload()} />
      ) : session ? (
        <Desk
          key={[portal?.active, session.user.id].join(':')}
          session={session}
          update={update}
          exit={exit}
          showHelp={() => setHelp(true)}
        />
      ) : portal ? (
        <EnterpriseLogin help={() => setHelp(true)} />
      ) : (
        <Login signed={update} help={() => setHelp(true)} />
      )}
      <Modal open={help} onCancel={() => setHelp(false)} footer={null} title="使用帮助">
        <Help enterprise={!!portal} />
      </Modal>
    </PortalContext.Provider>
  )
}

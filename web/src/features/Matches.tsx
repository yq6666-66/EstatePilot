import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  Button,
  Drawer,
  App,
  Switch,
  Alert,
  Select,
  Input,
  Modal,
  InputNumber,
  Checkbox,
  Pagination,
} from 'antd'
import { ArrowRightLeft, Check, Info, Plus, SlidersHorizontal, UserRound } from 'lucide-react'
import { type Customer, type Go, type Match, type Profile, api, read, money } from '../shared/api'
import { Badge, Busy, Heading } from '../shared/ui'
import { describe } from './profile'
import ModelSubmission from './ModelSubmission'
import { matchMaterials } from './matchMaterials'
import { useWorkspace } from '../shared/workspace'
type Part = { field: string; points: number; weight: number; unknown: boolean }
type Item = Match & { score_parts?: Part[] }
type Result = { items: Item[]; match_id: string; versions: Record<string, string> }
type Rec = { listing_ids: string[]; version: number }
const groups = { fit: '符合条件', verify: '待核实', excluded: '已排除' }
const pet = (x: Item) => (x.cat === null ? '宠物政策未知' : x.cat ? '可养猫' : '禁止养猫')
const minutes = (v: number | null) => (v == null ? '未知' : v + ' 分钟')
const photo = (id: string) =>
  '/rooms/' +
  (['A-032', 'B-107', 'C-156'].includes(id)
    ? id
    : ['A-032', 'B-107', 'C-156'][Number(id.slice(-2)) % 3]) +
  '.svg'
function reason(r: Item) {
  return (r.reasons || []).join('。')
}
function comparison(r: Item) {
  return [
    ['月租', money(r.rent) + ' 元'],
    ['户型', r.rooms + ' 居 / ' + r.size + ' m²'],
    ['养宠', pet(r)],
    ['距站', r.metro_m == null ? '未知' : r.metro_m + ' 米'],
    ['日常通勤', minutes(r.commute)],
    ['步行到公司', minutes(r.walk)],
    ['分组', groups[r.group] || '未匹配'],
    ['偏好分', r.score?.toFixed(2) || '未评分'],
  ]
}
export default function Matches({
  customers,
  customer: c,
  go,
  action,
}: {
  customers: Customer[]
  customer: Customer | null
  go: Go
  action?: string
}) {
  const { message } = App.useApp()
  const { store, examples, admin } = useWorkspace()
  const [trial, setTrial] = useState<Profile | null>(null),
    [adjust, setAdjust] = useState(false),
    [budget, setBudget] = useState(c?.profile.max_rent)
  const [group, setGroup] = useState('all'),
    [filter, search] = useState(action || ''),
    [page, index] = useState(1),
    [compare, pick] = useState<string[]>([]),
    [detail, show] = useState<Item | null>(null),
    [comparing, compareNow] = useState(false),
    [diff, differences] = useState(false),
    [saving, save] = useState(false)
  const [sort, order] = useState('rank')
  const result = useQuery<Result>({
    queryKey: ['matches', c?.id, c?.version, trial],
    queryFn: () =>
      c
        ? api<Result>('/matches/preview', 'POST', {
            customer_id: c.id,
            version: c.version,
            profile: trial,
          })
        : api<Item[]>('/listings').then((items) => ({ items, match_id: '', versions: {} })),
    staleTime: Infinity,
  })
  const url = '/recommendation-lists/' + c?.id
  const rec = useQuery({ queryKey: [url], queryFn: read<Rec>(url), enabled: !!c })
  const list = rec.data?.listing_ids || [],
    all = result.data?.items || []
  const filtered = all.filter(
    (r) =>
      (r.id + r.name + r.area).toLowerCase().includes(filter.trim().toLowerCase()) &&
      (group === 'all' || group === r.group),
  )
  if (sort === 'price') filtered.sort((a, b) => a.rent - b.rent)
  const visible = filtered.slice((page - 1) * 10, page * 10)
  const units = compare.map((id) => all.find((x) => x.id === id)).filter((x): x is Item => !!x)
  const shown = visible
    .filter((r) => r.group === 'fit')
    .map((r) => r.id)
    .join(',')
  useEffect(() => {
    if (!trial && result.data?.match_id && shown)
      api('/matches/' + result.data.match_id + '/impressions', 'POST', {
        listing_ids: shown.split(','),
      }).catch(() => message.warning('展示记录未保存，请刷新核对档案版本。'))
  }, [shown, result.data?.match_id, trial])
  async function toggle(r: Item) {
    if (!rec.data || saving || !result.data || trial) return
    const ids = list.includes(r.id) ? list.filter((x) => x !== r.id) : [...list, r.id]
    save(true)
    try {
      await api(url + '/items', 'PUT', {
        listing_ids: ids,
        version: rec.data.version,
        match_id: result.data.match_id,
      })
      await rec.refetch()
      message.success('推荐清单已更新，未发送消息')
    } catch (e) {
      message.error((e as Error).message)
      void rec.refetch()
    } finally {
      save(false)
    }
  }
  const p = trial || c?.profile
  const choose = (v: Profile | null) => {
    setTrial(v)
    setGroup('all')
    index(1)
    pick([])
    setAdjust(false)
  }
  return (
    <>
      <Heading
        title={c ? '房源匹配' : '房源库'}
        code={c?.id}
        desc={
          c
            ? c.name +
              '　/　档案 v' +
              c.version +
              '　/　' +
              (trial ? '临时试算' : c.profile.exception ? '已保存预算例外' : '按已确认需求匹配')
            : store + '　 /　 ' + all.length + ' 套模拟房源'
        }
        actions={
          <>
            {c && (
              <>
                <Button icon={<UserRound size={16} />} onClick={() => go('P03', c.id)}>
                  查看档案
                </Button>
                <Button
                  icon={<SlidersHorizontal size={16} />}
                  onClick={() => {
                    setBudget(p?.max_rent)
                    setAdjust(true)
                  }}
                >
                  调整试算
                </Button>
              </>
            )}
            <Select
              aria-label="选择匹配客户"
              showSearch
              optionFilterProp="label"
              style={{ minWidth: 156 }}
              placeholder="为客户匹配房源"
              value={c?.id}
              onChange={(id) => go('P05', id)}
              options={customers.map((v) => ({ value: v.id, label: v.name + ' · ' + v.id }))}
            />
          </>
        }
      />
      {p && (
        <div className="summaryGrid">
          {[
            [
              '硬性条件',
              [
                p.rooms_required && describe(p, 'rooms'),
                p.cat && '可养猫',
                p.max_rent && '通常不超过 ' + money(p.max_rent) + ' 元',
              ]
                .filter(Boolean)
                .join('、') || '未设置',
            ],
            ['预算例外', describe(p, 'exception')],
            [
              '通勤偏好',
              [p.metro && '靠近地铁', p.transport, p.commute && '希望 ≤ ' + p.commute + ' 分钟']
                .filter(Boolean)
                .join(' · ') || '未设置',
            ],
          ].map(([key, value]) => (
            <div key={key}>
              <b>{key}</b>
              {value}
            </div>
          ))}
        </div>
      )}
      {trial && (
        <Alert
          type="warning"
          message="正在试算，未修改正式档案。不能加入推荐或预约。"
          action={<Button onClick={() => choose(null)}>退出试算</Button>}
        />
      )}
      <div className="between matchFilters">
        <div className="tabBar">
          {c &&
            Object.entries({ all: '全部', ...groups }).map(([key, label]) => (
              <button
                key={key}
                onClick={() => {
                  setGroup(key)
                  index(1)
                }}
                aria-pressed={group === key}
              >
                {label}　{key === 'all' ? all.length : all.filter((x) => x.group === key).length}
              </button>
            ))}
        </div>
        <div className="actions">
          <Input
            placeholder="搜索小区、编号或区域"
            value={filter}
            allowClear
            style={{ width: 200 }}
            onChange={(e) => {
              search(e.target.value)
              index(1)
            }}
          />
          <Select
            aria-label="排序"
            value={sort}
            onChange={(s) => {
              order(s)
              index(1)
            }}
            options={[
              { label: c ? '匹配分优先' : '默认排序', value: 'rank' },
              { label: '租金从低到高', value: 'price' },
            ]}
          />
        </div>
      </div>
      {result.error ? (
        <Alert type="warning" message={result.error.message} />
      ) : result.isPending ? (
        <Busy />
      ) : (
        <section className="panel">
          <div className="matchRow colNames">
            <span>对比</span>
            <span>房源</span>
            <span>月租（元）</span>
            <span>户型与宠物</span>
            <span>通勤与地铁</span>
            <span>匹配分</span>
            <span>分组与依据</span>
            <span>操作</span>
          </div>
          {visible.map((r) => (
            <div className="matchRow row" key={r.id}>
              <Checkbox
                aria-label={'对比' + r.name}
                checked={compare.includes(r.id)}
                disabled={r.group === 'excluded' || (!compare.includes(r.id) && compare.length >= 3)}
                onChange={(v) =>
                  pick(v.target.checked ? [...compare, r.id] : compare.filter((id) => id !== r.id))
                }
              />
              <button className="roomName" onClick={() => show(r)}>
                <b>{r.name}</b>
                <small>{r.id}</small>
              </button>
              <strong className="rent">{money(r.rent)}</strong>
              <span>
                {r.rooms} 居 / {r.size} m²<small>{pet(r)}</small>
              </span>
              <span>
                {c ? minutes(r.commute) : r.area}
                <small>{r.metro_m == null ? '距站未知' : '距站 ' + r.metro_m + ' 米'}</small>
              </span>
              <b className="green">{r.score?.toFixed(2) || '—'}</b>
              <div className="basis">
                <Badge kind={r.group === 'verify' ? 'warn' : r.group === 'fit' ? '' : 'muted'}>
                  {c ? groups[r.group] : r.available ? '可租' : '已下架'}
                </Badge>
                <button onClick={() => show(r)}>{reason(r) || '查看房源信息'}</button>
              </div>
              {c && r.group === 'fit' && !trial ? (
                <Button
                  disabled={!rec.data || saving}
                  icon={list.includes(r.id) ? <Check size={15} /> : <Plus size={15} />}
                  onClick={() => toggle(r)}
                >
                  {list.includes(r.id) ? '移出清单' : '加入推荐清单'}
                </Button>
              ) : (
                <button className="text-link" onClick={() => show(r)}>
                  查看详情
                </button>
              )}
            </div>
          ))}
          {!visible.length && (
            <div className="empty">
              {!all.length && !examples ? (
                admin ? (
                  <>
                    企业房源库为空。
                    <Button type="link" onClick={() => go('members', undefined, 'stores')}>
                      前往载入模拟房源
                    </Button>
                  </>
                ) : (
                  '企业房源库为空，请联系企业管理员载入模拟房源。'
                )
              ) : (
                '当前条件下没有房源。请核对筛选条件或查看待核实项。'
              )}
            </div>
          )}
        </section>
      )}
      {filtered.length > 10 && (
        <Pagination
          style={{ marginTop: 16 }}
          align="end"
          simple
          current={page}
          total={filtered.length}
          pageSize={10}
          onChange={index}
        />
      )}
      <div className="stickyFooter">
        <span className="hint">
          <Info size={16} />
          最多对比三套，待核实房源不能推荐或预约。
        </span>
        <div className="actions">
          {c && !trial && result.data?.match_id && !result.isError && (
            <ModelSubmission
              task="advisor"
              materials={matchMaterials(all, c.profile)}
              key={result.data.match_id}
            />
          )}
          {c && !trial && (
            <Button onClick={() => go('P06', c.id, 'message')}>核对沟通草稿 · {list.length} 套</Button>
          )}
          <Button type="text" disabled={!compare.length} onClick={() => pick([])}>
            清空选择
          </Button>
          <Button
            icon={<ArrowRightLeft size={16} />}
            type="primary"
            disabled={units.length < 2}
            onClick={() => compareNow(true)}
          >
            对比 {units.length} 套
          </Button>
        </div>
      </div>
      <Drawer width={480} title="房源详情与依据" open={!!detail} onClose={() => show(null)}>
        {detail && (
          <>
            <img className="roomArt" alt="室内示意" src={photo(detail.id)} />
            <h2>
              {detail.name} <small>{detail.id} · 室内示意</small>
            </h2>
            <dl className="facts">
              {comparison(detail).map(([k, v]) => (
                <div key={k}>
                  <dt>{k}</dt>
                  <dd>{v}</dd>
                </div>
              ))}
            </dl>
            <p>{reason(detail)}</p>
            {detail.score_parts?.map((a) => (
              <p key={a.field}>
                {(
                  { rent: '租金', metro: '近地铁', commute: '通勤', area: '区域' } as Record<
                    string,
                    string
                  >
                )[a.field] || a.field}{' '}
                · 权重 {a.weight} · {a.unknown ? '未知，暂计 0' : a.points.toFixed(2)} 分
              </p>
            ))}
            <p className="hint">{Object.values(result.data?.versions || {}).join(' / ')}</p>
            {c && !trial && detail.group === 'verify' && (
              <Button
                onClick={() => {
                  const title = `核实${detail.name}（${detail.id}）· ${reason(detail)}`
                  go('P06', c.id, `verify:${c.id}:${title}`)
                }}
              >
                创建核实提醒
              </Button>
            )}
          </>
        )}
      </Drawer>
      <Modal
        title="临时调整筛选"
        open={adjust}
        okText="查看试算结果"
        onCancel={() => setAdjust(false)}
        onOk={() => {
          if (c)
            choose({
              ...c.profile,
              max_rent: budget ?? null,
              exception:
                budget && c.profile.exception && budget < c.profile.exception.max_rent
                  ? c.profile.exception
                  : null,
            })
        }}
      >
        <p>
          通常月租上限　
          <InputNumber
            min={1}
            precision={0}
            value={budget}
            placeholder="未限定"
            onChange={(v) => setBudget(v)}
          />{' '}
          元
        </p>
        <p>当试算上限为空或不低于例外上限，试算中停用预算例外。修改正式档案请返回需求核对。</p>
      </Modal>
      <Modal
        title="房源对比"
        width={1000}
        open={comparing}
        footer={null}
        onCancel={() => compareNow(false)}
      >
        <div className="hint">
          <Switch checked={diff} onChange={differences} /> 仅看差异
        </div>
        <div className="comparison">
          {units.map((r) => (
            <section key={r.id}>
              <img src={photo(r.id)} alt="室内示意图" />
              <h3>
                {r.name} <small>{r.id}</small>
              </h3>
              <dl className="facts">
                {comparison(r).map(([k, v], i) =>
                  !diff || k === '分组' || units.some((x) => comparison(x)[i][1] !== v) ? (
                    <div key={k}>
                      <dt>{k}</dt>
                      <dd>{v}</dd>
                    </div>
                  ) : null,
                )}
              </dl>
              <p>{reason(r)}</p>
            </section>
          ))}
        </div>
      </Modal>
    </>
  )
}

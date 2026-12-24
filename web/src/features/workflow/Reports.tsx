import { useEffect, useRef, useState } from 'react'
import { ChevronRight, Clock, ListFilter, RefreshCw, X } from 'lucide-react'
import { init, use } from 'echarts/core'
import { LineChart } from 'echarts/charts'
import { AriaComponent, GridComponent, TooltipComponent } from 'echarts/components'
import { SVGRenderer } from 'echarts/renderers'
import { Drawer } from 'antd'
import { api } from '../../shared/api'
import type { User } from '../../shared/api'
import { labels } from '../profile'
import { Banner, Failure, Heading, useLoad } from './common'
import { dateLabel, day, iso, local, minutesLabel, moment, weekday } from './models'
import type { Evaluation, StoreReport, WorkflowProps } from './models'
import { useWorkspace } from '../../shared/workspace'
import './liveReviews.css'

use([GridComponent, TooltipComponent, AriaComponent, LineChart, SVGRenderer])
function DailyChart({ trend, cutoff }: Pick<StoreReport, 'trend'> & { cutoff: string }) {
  const target = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!target.current || !trend.length) return
    const chart = init(target.current, undefined, { renderer: 'svg' })
    const resize = new ResizeObserver(() => chart.resize())
    resize.observe(target.current)
    chart.setOption({
      animation: false,
      aria: { enabled: true },
      tooltip: { trigger: 'axis', renderMode: 'richText' },
      grid: { top: 18, bottom: 38, left: 39, right: 18 },
      xAxis: {
        type: 'category',
        axisLine: { lineStyle: { color: '#dadfd8' } },
        axisTick: { show: false },
        data: trend.map((t) => weekday(t.date)),
        axisLabel: { color: '#51645f' },
      },
      yAxis: {
        type: 'value',
        min: 0,
        minInterval: 1,
        axisLabel: { color: '#51645f' },
        splitLine: { lineStyle: { type: 'dashed', color: '#dadfd8' } },
      },
      series: [
        {
          name: '新增客户',
          type: 'line',
          lineStyle: { width: 2.5, color: '#11584a' },
          itemStyle: { color: '#11584a' },
          symbol: 'emptyCircle',
          symbolSize: 8,
          data: trend.map((t) => (t.date <= cutoff ? t.new_customers : null)),
        },
        {
          name: '完成带看',
          type: 'line',
          lineStyle: { width: 2.5, color: '#a56528' },
          itemStyle: { color: '#a56528' },
          symbol: 'rect',
          symbolSize: 7,
          data: trend.map((t) => (t.date <= cutoff ? t.visits : null)),
        },
      ],
    })
    return () => {
      resize.disconnect()
      chart.dispose()
    }
  }, [trend, cutoff])
  return trend.length ? (
    <div className="wf-chart" ref={target} />
  ) : (
    <div className="wf-empty">暂无业务记录</div>
  )
}

export function StoreBoard({ session, initialAction }: WorkflowProps) {
  const { store } = useWorkspace()
  const [owner, setOwner] = useState('')
  const [agent, setAgent] = useState('')
  const [asOf, setAsOf] = useState(local(session.now))
  const [showTable, setShowTable] = useState(false)
  const [reverse, setReverse] = useState(false)
  const [detailsOnly, setDetailsOnly] = useState(initialAction === 'tasks')
  const accounts = useLoad('accounts', () => api<User[]>('/accounts'))
  const query = new URLSearchParams({ as_of: iso(asOf) })
  if (owner) query.set('owner_id', owner)
  const { data, loading, error, reload } = useLoad(query.toString(), () =>
    api<StoreReport>('/reports/store?' + query.toString()),
  )
  const staff = accounts.data?.filter((a) => a.role === 'agent') || []
  const first = data?.trend[0]?.date
  const last = data?.trend.at(-1)?.date
  const range =
    first && last
      ? dateLabel(first + 'T00:00:00+08:00', true) + ' 至 ' + dateLabel(last + 'T00:00:00+08:00')
      : '本周'
  const byAgent = new Map<string, number>()
  for (const item of data?.overdue_tasks || [])
    byAgent.set(item.owner_name, (byAgent.get(item.owner_name) || 0) + 1)
  const entries = [...byAgent.entries()].sort((a, b) => b[1] - a[1])
  const filtered =
    data?.overdue_tasks
      .filter((item) => !agent || item.owner_name === agent)
      .sort((a, b) => (Date.parse(a.due_at) - Date.parse(b.due_at)) * (reverse ? -1 : 1)) || []
  return (
    <section className="wf-page">
      <Heading
        title={detailsOnly ? '任务明细' : '门店看板'}
        caption={
          store + '　 /　' + range + '　 /　截至 ' + moment(data?.as_of || iso(asOf)) + ' 北京时间'
        }
      >
        <div className="wf-row">
          <select
            className="wf-input"
            aria-label="人员范围"
            value={owner}
            onChange={(e) => {
              setOwner(e.target.value)
              setAgent('')
            }}
          >
            <option value="">全部人员</option>
            {staff.map((u) => (
              <option key={u.id} value={u.id}>
                {u.name}
              </option>
            ))}
          </select>
          <input
            aria-label="统计截至时间"
            type="datetime-local"
            max={local(session.now)}
            className="wf-input"
            value={asOf}
            onChange={(e) => {
              if (e.target.value && e.target.validity.valid) {
                setAsOf(e.target.value)
                setAgent('')
              }
            }}
          />
          <button
            className="wf-button"
            aria-label="刷新到最新演示时间"
            onClick={() => {
              setAsOf(local(session.now))
              setAgent('')
              reload()
            }}
            disabled={loading}
          >
            <RefreshCw size={16} />
          </button>
        </div>
      </Heading>
      {accounts.error && <Failure error={accounts.error} retry={accounts.reload} />}
      {error && <Failure error={error} retry={reload} />}
      {loading && !data && <Banner>正在核对门店业务数据…</Banner>}
      {data && (
        <>
          {!detailsOnly && (
            <>
              <div className="wf-metrics">
                {(
                  [
                    ['新增客户', data.new_customers, '人'],
                    ['已跟进客户', data.followed, '人'],
                    ['完成带看', data.visits, '场'],
                    ['逾期积压', data.overdue, '项'],
                  ] as const
                ).map(([k, v, unit]) => (
                  <div key={k}>
                    <span>{k}</span>
                    <strong>{v}</strong>
                    <span>{unit}</span>
                  </div>
                ))}
              </div>
              <div className="wf-duo wf-analytics">
                <section className="wf-panel">
                  <div className="wf-panel-header">
                    <h2>每日业务量</h2>
                    <div className="wf-row wf-note">
                      <span className="wf-line">新增客户</span>
                      <span className="wf-line gold">完成带看</span>
                      <button className="wf-button link" onClick={() => setShowTable(!showTable)}>
                        {showTable ? '折线图' : '数据表'}
                      </button>
                    </div>
                  </div>
                  {!showTable ? (
                    <DailyChart trend={data.trend} cutoff={day(data.as_of)} />
                  ) : (
                    <div className="wf-table-scroll">
                      <table className="wf-table">
                        <thead>
                          <tr>
                            <th>日期</th>
                            <th>新增客户</th>
                            <th>完成带看</th>
                          </tr>
                        </thead>
                        <tbody>
                          {data.trend.map((t) => (
                            <tr key={t.date}>
                              <td>{t.date}</td>
                              {t.date <= day(data.as_of) ? (
                                <>
                                  <td>{t.new_customers} 人</td>
                                  <td>{t.visits} 场</td>
                                </>
                              ) : (
                                <td colSpan={2}>未到统计日</td>
                              )}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </section>
                <section className="wf-panel">
                  <div className="wf-panel-header">
                    <h2>逾期任务分布</h2>
                    <span className="wf-note">
                      {owner ? '所选范围' : '全店'}共 {data.overdue} 项
                    </span>
                  </div>
                  {!entries.length ? (
                    <div className="wf-empty">
                      <Clock size={24} />
                      暂无逾期任务
                    </div>
                  ) : (
                    <div className="wf-bars">
                      {entries.map(([name, count]) => (
                        <button
                          key={name}
                          aria-pressed={agent === name}
                          onClick={() => setAgent(agent === name ? '' : name)}
                        >
                          <strong>{name}</strong>
                          <span>
                            <i style={{ width: (100 * count) / entries[0][1] + '%' }} />
                          </span>
                          <b>{count} 项</b>
                          <ChevronRight size={16} />
                        </button>
                      ))}
                    </div>
                  )}
                </section>
              </div>
            </>
          )}
          <section className="wf-panel">
            <div className="wf-panel-header">
              <div className="wf-row">
                <h2>逾期明细</h2>
                {agent && (
                  <button className="wf-button link" onClick={() => setAgent('')}>
                    {agent}
                    <X size={15} />
                  </button>
                )}
              </div>
              <div className="wf-row">
                <button className="wf-button link" onClick={() => setReverse(!reverse)}>
                  <ListFilter size={16} />
                  按到期时间{reverse ? '降序' : '升序'}
                </button>
                <span>{filtered.length} 项</span>
                <button className="wf-button link" onClick={() => setDetailsOnly(!detailsOnly)}>
                  {detailsOnly ? '返回看板' : '只看明细'}
                </button>
              </div>
            </div>
            {!filtered.length ? (
              <div className="wf-empty">当前范围暂无逾期任务</div>
            ) : (
              <div className="wf-table-scroll">
                <table className="wf-table wf-detail">
                  <thead>
                    <tr>
                      <th>任务编号</th>
                      <th>任务类别</th>
                      <th>负责人</th>
                      <th>内部到期时间</th>
                      <th>已逾期</th>
                      <th>状态</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filtered.map((t) => (
                      <tr key={t.id}>
                        <td className="wf-id">{t.id}</td>
                        <td>{t.category}</td>
                        <td>{t.owner_name}</td>
                        <td>{moment(t.due_at)}</td>
                        <td>
                          <strong className="wf-danger">{minutesLabel(t.minutes)}</strong>
                        </td>
                        <td>
                          <span className="wf-status warn">待跟进</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
          {!detailsOnly && (
            <section className="wf-panel wf-pad wf-row between">
              <h2>客户阶段分布</h2>
              <div className="wf-row">
                {Object.entries(data.stages).map(([key, value]) => (
                  <span className="wf-stage" key={key}>
                    {key} <strong>{value}</strong>
                  </span>
                ))}
                {Object.keys(data.stages).length === 0 && '暂无客户阶段记录'}
              </div>
            </section>
          )}
          <div className="wf-note">
            已跟进客户按期间去重，完成带看按场次去重。逾期积压含历史任务，按统计时点的归属显示。
          </div>
        </>
      )}
    </section>
  )
}

const reviewLabels: Record<string, string> = {
  ...labels,
  rooms_required: '户型硬性要求',
  'exception.destination': '例外 · 目的地',
  'exception.transport': '例外 · 交通方式',
  'exception.minutes': '例外 · 时长上限',
  'exception.max_rent': '例外 · 租金上限',
}
const percent = (rate: number | null) => (rate === null ? '待测' : (100 * rate).toFixed(1) + '%')
const waitTime = (ms: number | null) => (ms === null ? '未知' : ms.toLocaleString('zh-CN') + ' ms')

function LiveReviews({ live }: Pick<Evaluation, 'live'>) {
  const fields = [...live.fields].sort((a, b) => b.modified - a.modified || b.applied - a.applied)
  return (
    <>
      <section className="wf-panel">
        <div className="wf-panel-header">
          <h2>真实模型 · 需求草稿审核</h2>
          <span className="wf-note">虚构案例 · 累计转入 {live.drafts} 份</span>
        </div>
        <div className="wf-pad wf-body">
          <dl className="review-totals">
            <div>
              <dt>确认保存</dt>
              <dd>{live.reviewed}</dd>
            </div>
            <div>
              <dt>待审核</dt>
              <dd>{live.pending}</dd>
            </div>
            <div>
              <dt>整稿拒绝</dt>
              <dd>{live.rejected}</dd>
            </div>
            <div>
              <dt>已采纳字段改值占比</dt>
              <dd>
                {percent(live.edit_rate)}
                {live.applied > 0 && (
                  <span>
                    {live.modified} / {live.applied} 项
                  </span>
                )}
              </dd>
            </div>
          </dl>
          {live.unconfirmed > 0 && (
            <span className="wf-danger">另有 {live.unconfirmed} 份缺少有效回执，未计入确认保存。</span>
          )}
          {!live.reviewed ? (
            <p className="wf-note">
              {live.drafts ? '尚无确认保存的模型草稿。' : '本店尚未从模型中心转入需求草稿。'}
              经纪人核对并确认保存后才计入审核。生成候选、预览和暂存均不计入。
            </p>
          ) : (
            <p className="wf-note">
              直接采纳 {live.accepted} 项，改值后采纳 {live.modified} 项。 未采纳 {live.not_adopted}{' '}
              项、与原档相同 {live.unchanged} 项、仅人工调整 {live.manual} 项均不计入分母。
            </p>
          )}
        </div>
        {fields.length > 0 && (
          <div className="wf-table-scroll review-scroll" role="region" aria-label="字段分布" tabIndex={0}>
            <table className="wf-table review-breakdown" aria-label="已保存草稿的字段修改分布">
              <thead>
                <tr>
                  <th>需求字段</th>
                  <th>直接采纳</th>
                  <th>改值采纳</th>
                  <th>未采纳</th>
                  <th>与原档相同</th>
                  <th>仅人工调整</th>
                  <th>改值占比</th>
                </tr>
              </thead>
              <tbody>
                {fields.map((f) => (
                  <tr key={f.path}>
                    <th scope="row">{reviewLabels[f.path]}</th>
                    <td>{f.accepted}</td>
                    <td>{f.modified}</td>
                    <td>{f.not_adopted}</td>
                    <td>{f.unchanged}</td>
                    <td>{f.manual}</td>
                    <td>
                      <span className="review-ratio">
                        {f.edit_rate !== null && (
                          <span aria-hidden="true">
                            <i style={{ width: f.edit_rate * 100 + '%' }} />
                          </span>
                        )}
                        {percent(f.edit_rate)}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {live.drafts > 0 && (
        <section className="wf-panel">
          <div className="wf-panel-header">
            <h2>提示词与模型版本对照</h2>
            <span className="wf-note">
              全店模型等待 · P50 {waitTime(live.p50_ms)}　P95 {waitTime(live.p95_ms)}
            </span>
          </div>
          <div className="wf-table-scroll review-scroll" role="region" aria-label="版本统计" tabIndex={0}>
            <table
              className="wf-table review-breakdown review-versions"
              aria-label="提示词与模型版本对照"
            >
              <thead>
                <tr>
                  <th>提示词版本</th>
                  <th>模型及版本</th>
                  <th>确认保存</th>
                  <th>待审 / 拒绝</th>
                  <th>改值 / 采纳</th>
                  <th>有计时 / 转入</th>
                  <th>等待 P50</th>
                  <th>等待 P95</th>
                </tr>
              </thead>
              <tbody>
                {live.versions.map((v) => (
                  <tr key={[v.model, v.version, v.prompt].join('|')}>
                    <th scope="row">{v.prompt}</th>
                    <td>
                      {v.model}
                      <div className="wf-note">{v.version}</div>
                    </td>
                    <td>{v.reviewed}</td>
                    <td>
                      {v.pending} / {v.rejected}
                    </td>
                    <td>
                      {percent(v.edit_rate)}
                      {v.applied > 0 && (
                        <div className="wf-note">
                          {v.modified} / {v.applied}
                        </div>
                      )}
                    </td>
                    <td>
                      {v.timed} / {v.drafts}
                    </td>
                    <td>{waitTime(v.p50_ms)}</td>
                    <td>{waitTime(v.p95_ms)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="wf-pad wf-note">
            {live.timed} 份转入草稿有模型计时，含待审和拒绝。P50 和 P95 分别为第 50 和第 95 百分位耗时。
            各版本处理的案例可能不同，审核改值和模型等待不能推算准确率或人工节时。
          </p>
        </section>
      )}
    </>
  )
}

const rows = [
  [
    '核心字段提取准确率',
    '模型首稿与人工标注答案',
    '漏提、误提与错值',
    '正确字段数 ÷ 有依据的核心字段数。已启动但无稿的应提字段按漏提计算。',
  ],
  [
    '人工修改率',
    '相同输入下的首稿与审核定稿',
    '经纪人改动与客户补充',
    '语义变动字段数 ÷ 首稿和定稿的有效字段并集。整稿拒绝另报。',
  ],
  [
    '平均录入耗时降幅',
    '有效配对的人工与 AI 辅助平均耗时',
    '模型等待、重试与转手工',
    '1 − AI 辅助平均用时 ÷ 人工平均用时。需配合两组定稿错误和失败情况判断。',
  ],
  [
    '客户交接关键信息完整率',
    '正确传递项与应交接项',
    '交接首稿与接收定稿',
    '正确传递的关键项 ÷ 预先标注的应交接关键项。未完成接收单列。',
  ],
]
const details = ['录入耗时', '字段错例', '调用成本', '预约与发送']
export function EvaluationBoard({ session }: WorkflowProps) {
  const { store } = useWorkspace()
  const [tab, setTab] = useState(0)
  const [open, setOpen] = useState(false)
  const { data, error, loading, reload } = useLoad(session.user.id, () =>
    api<Evaluation>('/reports/evaluation'),
  )
  return (
    <section className="wf-page">
      <Heading title="AI 效果分析" caption={store + '　 /　门店累计汇总　 /　仅显示统计结果'}>
        <button className="wf-button" onClick={() => setOpen(true)}>
          <ListFilter size={16} />
          指标口径
        </button>
        <button className="wf-button" onClick={reload} disabled={loading}>
          <RefreshCw size={15} />
          刷新报告
        </button>
      </Heading>
      {error && <Failure error={error} retry={reload} />}
      {loading && !data && <Banner>正在读取授权汇总…</Banner>}
      {data && (
        <>
          <LiveReviews live={data.live} />
          <section className="wf-panel">
            <div className="wf-panel-header">
              <h2>独立评测与配对试验</h2>
              <span className="wf-note">暂无授权实测批次，门店审核与样例回放均不计入</span>
            </div>
            <div className="wf-table-scroll">
              <table className="wf-table wf-eval">
                <thead>
                  <tr>
                    <th>指标</th>
                    <th>结果</th>
                    <th>比较依据</th>
                    <th>统计时需区分</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map(([name, compare, split]) => (
                    <tr key={name}>
                      <th>{name}</th>
                      <td>待测</td>
                      <td>{compare}</td>
                      <td>{split}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
          <section className="wf-panel wf-pad wf-body">
            <div className="wf-row between">
              <h2>评估明细</h2>
              <div className="wf-tabs">
                {details.map((d, i) => (
                  <button key={d} aria-pressed={i === tab} onClick={() => setTab(i)}>
                    {d}
                  </button>
                ))}
              </div>
            </div>
            <div className="wf-row">
              <Clock size={19} />
              {tab === 0 && (
                <>
                  <strong>暂无有效配对</strong>
                  <span className="wf-note">正式配对需同时核对两轮用时、定稿质量与失败记录。</span>
                </>
              )}
              {tab === 1 && (
                <>
                  <strong>暂无独立题成绩</strong>
                  <span className="wf-note">
                    仅统计已封存的合成题。人工编辑次数不能直接视作提取错误。
                  </span>
                </>
              )}
              {tab === 2 && (
                <>
                  <strong>成本未知</strong>
                  <span className="wf-note">
                    本报告没有独立评测费用。模型调用费用以模型中心的结算记录为准。
                  </span>
                </>
              )}
              {tab === 3 && (
                <>
                  <strong>演示记录</strong>
                  <span className="wf-note">
                    未经确认预约 {data.unauthorized_appointments} 次，未经确认发送{' '}
                    {data.unauthorized_messages} 次。仍需独立验证正常与拦截样本。
                  </span>
                </>
              )}
            </div>
          </section>
          <section className="wf-panel wf-pad wf-body">
            <div className="wf-row between">
              <h2>样例回放与手工记录</h2>
              <span className="wf-note">审核数含直接手工保存，不含真实模型草稿</span>
            </div>
            <div className="wf-row">
              {[
                ['样例回放', data.replay_drafts],
                ['手工录入', data.manual_drafts],
                ['已审核', data.reviewed],
                ['有编辑', data.edited],
              ].map(([k, v]) => (
                <span key={k} className="wf-stage">
                  {k} <strong>{v}</strong>
                </span>
              ))}
            </div>
          </section>
        </>
      )}
      <Drawer
        title="指标口径"
        open={open}
        onClose={() => setOpen(false)}
        width="min(530px, 100vw)"
        rootClassName="wf-drawer"
      >
        <div className="wf-body">
          <div className="wf-spaced">
            <strong>门店审核 · 已采纳字段改值占比</strong>
            <p>
              改值采纳数 ÷（直接采纳数 + 改值采纳数）。逐项对照原档、带原文依据的首稿和保存定稿。
              沿用原档或清空建议记为未采纳，三者相同单列。无有效引用的字段仅统计人工调整。
              预算例外分为目的地、交通方式、时长和上限四项。数值或文字变更不直接代表提取错误。
            </p>
          </div>
          <div className="wf-spaced">
            <strong>版本对照 · 模型等待</strong>
            <p>
              每份转入草稿只取一次模型回执中的耗时。按耗时升序排列，将样本数乘以百分位比例，
              向上取整后取对应位置的耗时。缺少计时的草稿不参与排序。
            </p>
          </div>
          {rows.map(([k, , , explain]) => (
            <div key={k} className="wf-spaced">
              <strong>{k}</strong>
              <p>{explain}</p>
            </div>
          ))}
          <Banner>仅使用核对后的匿名汇总。无有效分母时显示待测，缺少费用时显示未知。</Banner>
        </div>
      </Drawer>
    </section>
  )
}

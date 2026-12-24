import { useState } from 'react'
import { App, Button, Input, Modal, Select } from 'antd'
import { Plus, ArrowLeft, ChevronRight, Search, ClipboardCheck, House } from 'lucide-react'
import { type Customer, type Go, dayTime, preview, type Preview } from '../shared/api'
import { describe, keys, labels } from './profile'
import { Heading, Badge, Review } from '../shared/ui'
const stages = [
  '新客户',
  '需求确认中',
  '房源匹配中',
  '预约带看',
  '已带看',
  '持续跟进',
  '成交',
  '暂缓',
  '流失',
]
export default function Customers({
  customers,
  customer: c,
  go,
  refresh,
}: {
  customers: Customer[]
  customer: Customer | null
  go: Go
  refresh: () => void
}) {
  const { message } = App.useApp()
  const [text, search] = useState(''),
    [filter, filterBy] = useState('全部阶段'),
    [modal, setModal] = useState(false),
    [stage, setStage] = useState(c?.stage),
    [reason, setReason] = useState(''),
    [p, setP] = useState<Preview | null>(null)
  const items = customers.filter(
    (v) =>
      (v.name + v.id).toLowerCase().includes(text.toLowerCase().trim()) &&
      (v.stage === filter || filter === '全部阶段'),
  )
  if (!c)
    return (
      <>
        <Heading
          title="客户档案"
          desc={'我的客户　 /　 ' + customers.length + ' 位客户'}
          actions={
            <Button type="primary" icon={<Plus size={18} />} onClick={() => go('P04')}>
              新建客户需求
            </Button>
          }
        />
        <section className="panel">
          <div className="between panelTop">
            <Input
              allowClear
              prefix={<Search size={17} />}
              placeholder="搜索姓名或客户代号"
              style={{ maxWidth: 340 }}
              value={text}
              onChange={(e) => search(e.target.value)}
            />
            <Select
              value={filter}
              onChange={filterBy}
              options={['全部阶段', ...stages].map((value) => ({ value }))}
            />
          </div>
          <div className="clientGrid colNames">
            <span>客户</span>
            <span>需求概况</span>
            <span>最近动态</span>
            <span>阶段</span>
          </div>
          {items.map((v) => (
            <button key={v.id} className="clientGrid row" onClick={() => go('P03', v.id)}>
              <b>
                {v.name}
                <small>{v.id}</small>
              </b>
              <span>
                {describe(v.profile, 'rooms')} · {describe(v.profile, 'target')}
              </span>
              <span>{dayTime(v.history.at(-1)?.at || '')}</span>
              <Badge>{v.stage}</Badge>
              <ChevronRight size={16} />
            </button>
          ))}
          {!items.length && <div className="empty">没有匹配的客户</div>}
        </section>
      </>
    )
  return (
    <>
      <button className="text-link" onClick={() => go('P03')}>
        <ArrowLeft size={15} />
        全部客户
      </button>
      <Heading
        title={c.name}
        code={c.id}
        desc={
          <>
            住宅租赁　 /　 档案 v{c.version}　 /　 {c.owner_name} 负责　 <Badge>{c.stage}</Badge>
          </>
        }
        actions={
          <>
            <Button onClick={() => setModal(true)}>调整阶段</Button>
            <Button icon={<ClipboardCheck size={17} />} onClick={() => go('P04', c.id)}>
              核对需求
            </Button>
            <Button type="primary" icon={<House size={17} />} onClick={() => go('P05', c.id)}>
              匹配房源
            </Button>
          </>
        }
      />
      <div className="clientLayout">
        <section className="panel pad">
          <div className="between">
            <h2>当前需求</h2>
            <Button onClick={() => go('P04', c.id, 'manual')}>手工修改</Button>
          </div>
          <dl className="facts">
            {keys.map((k) => (
              <div key={k}>
                <dt>{labels[k]}</dt>
                <dd>{describe(c.profile, k)}</dd>
              </div>
            ))}
          </dl>
        </section>
        <aside className="source pad">
          <h2>客户动态</h2>
          <div className="timeline">
            {[...c.history].reverse().map((e, i) => (
              <article key={i}>
                <small>{dayTime(e.at)}</small>
                <div>{e.text}</div>
              </article>
            ))}
          </div>
          <h3>下一步</h3>
          <div className="actions">
            <Button onClick={() => go('P06', c.id, 'reminder')}>创建提醒</Button>
            <Button onClick={() => go('P06', c.id, 'message')}>沟通草稿</Button>
            <Button onClick={() => go('P06', c.id, 'appointment')}>预约带看</Button>
            <Button onClick={() => go('P07', c.id)}>带看记录</Button>
            <Button onClick={() => go('P08', c.id)}>发起交接</Button>
          </div>
        </aside>
      </div>
      <Modal
        open={modal}
        title={'调整客户阶段 · ' + c.name}
        onCancel={() => setModal(false)}
        okText="预览变更"
        okButtonProps={{ disabled: !reason.trim() || stage === c.stage }}
        onOk={async () => {
          try {
            setP(await preview('stage.set', c, { stage, reason }))
            setModal(false)
          } catch (e) {
            message.error((e as Error).message)
          }
        }}
      >
        <Select
          style={{ width: '100%', marginBlock: 16 }}
          value={stage}
          onChange={setStage}
          options={stages.map((value) => ({ value }))}
        />
        <Input.TextArea
          rows={3}
          placeholder="请填写变更原因"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </Modal>
      {p && (
        <Review
          value={p}
          title="核对阶段变更"
          button="确认调整"
          onClose={() => {
            setP(null)
            setModal(true)
          }}
          onDone={() => {
            setP(null)
            refresh()
          }}
        >
          <h2>
            {c.name} · {c.stage} → {stage}
          </h2>
          <p>{reason}</p>
        </Review>
      )}
    </>
  )
}

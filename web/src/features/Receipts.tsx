import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Button, Drawer, Input } from 'antd'
import { RefreshCw } from 'lucide-react'
import { type Receipt, read, stamp } from '../shared/api'
import { Badge, Busy } from '../shared/ui'

type Log = Receipt & { summary: string; committed_at: string | null }
export default function Receipts({ close, refresh }: { close: () => void; refresh: () => void }) {
  const [term, search] = useState('')
  const q = useQuery({
    queryKey: ['/actions'],
    queryFn: read<Log[]>('/actions'),
    staleTime: 0,
    refetchOnMount: 'always',
  })
  const visible = q.data?.filter((r) =>
    (r.action_id + ' ' + (r.customer_id || '') + ' ' + r.summary)
      .toLowerCase()
      .includes(term.trim().toLowerCase()),
  )
  return (
    <Drawer
      width={530}
      open
      onClose={close}
      title="我的操作回执"
      extra={
        <Button loading={q.isFetching} icon={<RefreshCw size={14} />} onClick={refresh}>
          刷新
        </Button>
      }
    >
      <p>仅显示当前可查的最近 100 次审核。提交中断时先核对原编号，避免重复操作。</p>
      <Input
        value={term}
        onChange={(e) => search(e.target.value)}
        placeholder="搜索回执、客户编号或操作内容"
        allowClear
      />
      {q.error || q.isPending ? (
        <Busy error={q.error} retry={() => q.refetch()} />
      ) : !visible?.length ? (
        <p className="empty">没有匹配的审核记录</p>
      ) : (
        visible.map((r) => (
          <article key={r.action_id} style={{ padding: '18px 0', borderBottom: '1px solid #deded7' }}>
            <div className="between">
              <b>{r.action_id}</b>
              <Badge kind={r.state === 'succeeded' ? '' : r.state === 'prepared' ? 'warn' : 'muted'}>
                {r.state === 'succeeded'
                  ? '已生效'
                  : r.state === 'not_applied'
                    ? '未生效'
                    : '待确认或待查'}
              </Badge>
            </div>
            <p>{r.summary}</p>
            <small>
              {r.customer_id}　{r.committed_at ? '写入时间 ' + stamp(r.committed_at) : '无成功写入记录'}
            </small>
          </article>
        ))
      )}
    </Drawer>
  )
}

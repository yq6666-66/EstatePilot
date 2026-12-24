import { lazy, Suspense } from 'react'
import Schedule from './Schedule'
import Visits from './Visits'
import Handoffs from './Handoffs'
import { Banner } from './common'
import type { WorkflowProps } from './models'
import './common.css'
import './workflow.css'

const StoreBoard = lazy(() => import('./Reports').then((m) => ({ default: m.StoreBoard })))
const EvaluationBoard = lazy(() => import('./Reports').then((m) => ({ default: m.EvaluationBoard })))

export default function Workflow(props: WorkflowProps) {
  const {
    page,
    session: { user },
  } = props
  if (page === 'P06' && user.role === 'agent') return <Schedule {...props} />
  if (page === 'P07' && user.role === 'agent') return <Visits {...props} />
  if (page === 'P08' && user.role === 'agent') return <Handoffs {...props} />
  return (
    <Suspense fallback={<Banner>正在载入报表…</Banner>}>
      {page === 'P09' && user.role === 'manager' ? (
        <StoreBoard {...props} />
      ) : page === 'P10' && ['manager', 'evaluator'].includes(user.role) ? (
        <EvaluationBoard {...props} />
      ) : (
        <Banner kind="warn">当前身份无权查看本页。</Banner>
      )}
    </Suspense>
  )
}

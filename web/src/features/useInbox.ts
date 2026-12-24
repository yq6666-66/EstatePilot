import { useQuery } from '@tanstack/react-query'
import {
  type Appointment,
  type Draft,
  type Handoff,
  type Session,
  type Task,
  read,
  stamp,
} from '../shared/api'

// Keep the navigation count and the four workbench queues on the same snapshot.
export function useInbox(session: Session, enabled: boolean) {
  const task = useQuery({ queryKey: ['/tasks'], queryFn: read<Task[]>('/tasks'), enabled })
  const appointments = useQuery({
    queryKey: ['/appointments'],
    queryFn: read<Appointment[]>('/appointments'),
    enabled,
  })
  const drafts = useQuery({
    queryKey: ['/drafts'],
    queryFn: read<(Draft & { name?: string })[]>('/drafts'),
    enabled,
  })
  const hands = useQuery({ queryKey: ['/handoffs'], queryFn: read<Handoff[]>('/handoffs'), enabled })
  const error = task.error || appointments.error || drafts.error || hands.error
  const retry = () => {
    for (const q of [task, appointments, drafts, hands]) void q.refetch()
  }
  const now = stamp(session.now)
  const pending = task.data?.filter((t) => t.status === 'pending') ?? []
  const visits = appointments.data?.filter((a) => a.status === 'scheduled' && stamp(a.end_at) > now) ?? []
  const incoming = hands.data?.filter((h) => h.status === 'pending' && session.user.id === h.to_id) ?? []
  const ready = enabled && !error && task.data && appointments.data && drafts.data && hands.data
  const total = ready
    ? pending.length + visits.length + incoming.length + (drafts.data?.length ?? 0)
    : null
  return { total, error, retry, pending, visits, drafts, incoming, task }
}

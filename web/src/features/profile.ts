import { type Profile, money } from '../shared/api'
export const blank: Profile = {
  rooms: null,
  rooms_required: false,
  target: null,
  cat: null,
  cat_count: null,
  metro: false,
  max_rent: null,
  exception: null,
  commute: null,
  area: '',
  destination: '',
  transport: '',
  move_in: '',
  viewing: '',
}
export const labels = {
  rooms: '目标户型',
  cat: '宠物随住',
  max_rent: '月租上限',
  exception: '预算例外',
  target: '目标月租',
  cat_count: '养猫数量',
  metro: '地铁偏好',
  commute: '通勤偏好',
  destination: '通勤地点',
  transport: '交通方式',
  area: '意向区域',
  move_in: '入住时间',
  viewing: '看房意向',
}
export type Key = keyof typeof labels
export const keys = Object.keys(labels) as Key[]
export function describe(p: Profile, k: Key) {
  const v = p[k]
  if (k === 'cat' && v == null && p.cat_count) return '随住待确认'
  if (v === null || v === undefined || v === '') return '未提供'
  switch (k) {
    case 'rooms':
      return (
        (p.rooms_required ? '只接受' : '') +
        (['', '一', '两', '三', '四', '五'][p.rooms!] || p.rooms) +
        '居' +
        (p.rooms_required ? '' : '优先')
      )
    case 'cat':
      return p.cat ? '必须允许养猫' : '猫不随住'
    case 'cat_count':
      return v + ' 只'
    case 'metro':
      return v ? '近地铁' : '未指定'
    case 'commute':
      return '希望 ≤ ' + v + ' 分钟'
    case 'exception':
      return (
        '步行到' +
        p.exception!.destination +
        ' ≤ ' +
        p.exception!.minutes +
        ' 分钟，可至 ' +
        money(p.exception!.max_rent) +
        ' 元/月'
      )
    case 'target':
    case 'max_rent':
      return (k === 'target' ? '约 ' : '') + money(v as number) + ' 元/月'
    default:
      return String(v)
  }
}
export function mergeSelected(old: Profile, proposed: Profile, selected: Key[]) {
  const result = { ...old }
  for (const k of selected) {
    Object.assign(result, { [k]: proposed[k] })
    if (k === 'rooms') result.rooms_required = proposed.rooms_required
  }
  return result
}
export const hasChange = (p: Profile, base: Profile, k: Key) =>
  JSON.stringify(p[k]) !== JSON.stringify(base[k]) ||
  (k === 'rooms' && p.rooms_required !== base.rooms_required)

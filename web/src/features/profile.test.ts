import { describe as suite, expect, it } from 'vitest'
import { blank, describe, mergeSelected, hasChange } from './profile'
const revised = {
  ...blank,
  rooms: 2,
  rooms_required: true,
  cat: true,
  max_rent: 3200,
  exception: { transport: '步行', destination: '云港中心', minutes: 15, max_rent: 3500 },
}
suite('核对需求', () => {
  it('未勾选的例外不会生效，旧偏好仍保留', () => {
    const initial = { ...blank, target: 3000, commute: 40 }
    const saved = mergeSelected(initial, revised, ['rooms', 'max_rent', 'cat'])
    expect(saved).toMatchObject({
      rooms: 2,
      rooms_required: true,
      cat: true,
      exception: null,
      max_rent: 3200,
      target: 3000,
      commute: 40,
    })
    expect(initial.max_rent).toBeNull()
  })
  it('同户型从偏好改为硬条件会计入变更', () => {
    expect(hasChange(revised, { ...revised, rooms_required: false }, 'rooms')).toBe(true)
  })
  it('养猫数量不能代替宠物随住确认', () => {
    expect(describe({ ...blank, cat_count: 1 }, 'cat')).toBe('随住待确认')
  })
})

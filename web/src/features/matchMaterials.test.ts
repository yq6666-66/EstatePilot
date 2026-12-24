import { it, expect } from 'vitest'
import type { Match } from '../shared/api'
import { matchMaterials } from './matchMaterials'
import { blank } from './profile'

const listing: Match = {
  id: 'B-107',
  name: '不应外发的房源',
  area: '不应外发的商圈',
  rent: 3150,
  rooms: 2,
  size: 68,
  cat: true,
  metro_m: 250,
  commute: 28,
  walk: null,
  available: true,
  group: 'fit',
  score: 92.67,
  reasons: ['不应外发的自由文本'],
}

it('送审材料只包含合格房源的数值与固定词，不带业务编号、名称或原始客户文本', () => {
  const rows: Match[] = [
    listing,
    { ...listing, rent: 3400, group: 'verify' },
    { ...listing, rent: 3600, group: 'excluded' },
  ]
  const items = matchMaterials(rows, {
    ...blank,
    max_rent: 3200,
    target: 3000,
    area: '不应外发的客户资料',
    exception: { destination: '不应外发的目的地', transport: '步行', minutes: 15, max_rent: 3500 },
  })
  expect(items).toHaveLength(2)
  expect(items[0].text).toContain('符合 1 套，待核实 1 套，排除 1 套')
  expect(items[0].text).toContain('15 分钟')
  expect(items[1].text).toContain('房源甲符合条件，月租 3150 元')
  expect(JSON.stringify(items)).not.toMatch(/不应外发|B-107|3400|3600/)
})

it('没有符合项时，不把待核实项补入推荐', () => {
  const items = matchMaterials([{ ...listing, group: 'verify' }], blank)
  expect(items).toHaveLength(1)
  expect(items[0].text).toContain('符合 0 套')
})

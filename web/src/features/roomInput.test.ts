import { expect, it } from 'vitest'
import { blank, describe, hasChange, mergeSelected } from './profile'
import { parseRoomInput } from './roomInput'

it.each([
  ['1', 1],
  [' 两居 ', 2],
  ['二居室', 2],
  ['三室两厅', 3],
  ['４ 房', 4],
  ['十二居', 12],
  ['二十', 20],
  ['20', 20],
] as const)('将 %s 转为卧室数，并保留硬性要求', (text, count) => {
  expect(parseRoomInput(text, true)).toEqual({ rooms: count, rooms_required: true })
})

it.each(['0', '-1', '21', '二十一居', '2.5', '1e1', '两三居', '两居或三居', '待定'])(
  '拒绝无效户型 %s，避免当成清空操作',
  (text) => expect(parseRoomInput(text, false)).toBeUndefined(),
)

it('中文户型可写入，清空已有户型同时移除硬性要求，新档案留空不产生变更', () => {
  const saved = mergeSelected(blank, { ...blank, ...parseRoomInput('两居', true) }, ['rooms'])
  expect(describe(saved, 'rooms')).toBe('只接受两居')
  const cleared = { ...saved, ...parseRoomInput('  ', true) }
  expect(hasChange(cleared, saved, 'rooms')).toBe(true)
  expect(hasChange(cleared, blank, 'rooms')).toBe(false)
  expect(mergeSelected(saved, cleared, ['rooms'])).toEqual(blank)
})

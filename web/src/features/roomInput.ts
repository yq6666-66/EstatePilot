import type { Profile } from '../shared/api'

const numerals =
  '零 一 二 三 四 五 六 七 八 九 十 十一 十二 十三 十四 十五 十六 十七 十八 十九 二十'.split(' ')

// 空白表示明确清除户型，无效输入则不能改动草稿。
export function parseRoomInput(
  raw: string,
  required: boolean,
): Pick<Profile, 'rooms' | 'rooms_required'> | undefined {
  const text = raw.normalize('NFKC').trim()
  if (!text) return { rooms: null, rooms_required: false }
  const count = text.replace(/\s*(?:居室?|室|房|卧)(?:\s*[\d一二两三四五六七八九]厅)?$/, '')
  const rooms = /^\d+$/.test(count) ? Number(count) : numerals.indexOf(count === '两' ? '二' : count)
  if (rooms < 1 || rooms > 20) return undefined
  return { rooms, rooms_required: required }
}

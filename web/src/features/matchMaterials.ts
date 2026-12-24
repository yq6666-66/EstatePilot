import type { Match, Profile } from '../shared/api'

// Use only numeric facts and fixed vocabulary. Free-form notes, routes and addresses stay local.
export function matchMaterials(rows: Match[], p: Profile) {
  const limits = [
    p.target && '目标月租约 ' + p.target + ' 元',
    p.max_rent && '通常上限 ' + p.max_rent + ' 元',
    p.exception &&
      '仅步行到指定地点不超过 ' +
        p.exception.minutes +
        ' 分钟时，上限可至 ' +
        p.exception.max_rent +
        ' 元',
    p.rooms && (p.rooms_required ? '只看' : '偏好') + p.rooms + ' 居',
    p.cat === true && '需允许携猫入住',
    p.metro && '希望近地铁',
    p.commute && '希望通勤不超过 ' + p.commute + ' 分钟',
  ].filter(Boolean)
  const fit = rows.filter((r) => r.group === 'fit')
  const verify = rows.filter((r) => r.group === 'verify')
  const materials = [
    {
      label: '已确认的筛选条件与规则分组',
      text:
        (limits.length ? limits.join('，') + '。' : '') +
        '规则筛选共 ' +
        rows.length +
        ' 套，符合 ' +
        fit.length +
        ' 套，待核实 ' +
        verify.length +
        ' 套，排除 ' +
        (rows.length - fit.length - verify.length) +
        ' 套。待核实和排除的房源不进入推荐。',
    },
  ]
  fit.slice(0, 3).forEach((r, idx) => {
    const facts = [
      '月租 ' + r.rent + ' 元',
      r.rooms + ' 居',
      r.score != null && '偏好分 ' + r.score.toFixed(2),
      r.metro_m != null && '距离地铁 ' + r.metro_m + ' 米',
      r.commute != null && '通勤 ' + r.commute + ' 分钟',
      p.exception && r.walk != null && '步行到指定地点 ' + r.walk + ' 分钟',
      r.cat != null && (r.cat ? '可养猫' : '禁止养猫'),
    ].filter(Boolean)
    const label = '房源' + '甲乙丙'[idx]
    materials.push({
      label: label + ' · 规则排序第 ' + (idx + 1) + ' 位',
      text: label + '符合条件，' + facts.join('，') + '。',
    })
  })
  return materials
}

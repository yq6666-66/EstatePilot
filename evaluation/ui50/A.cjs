const { expect } = require('../../web/node_modules/@playwright/test')
module.exports = async ({ page, i, bt, txt, step, shot }) => {
  const name = i === 1 ? '许女士' : '余何吴方赵郑金梁孙'[i - 2] + '女士',
    adopt = i % 3 !== 0,
    back = i > 1 && i % 3 === 1
  const row = (id) => page.locator('.matchRow.row').filter({ hasText: id })
  const path = i <= 4 ? '详情' : i <= 7 ? '对比' : '试算'
  const scenario =
    name + ' · ' + (adopt ? (back ? '复核后返回再采纳' : '直接采纳') : '保留通常上限') + ' · ' + path
  await step('进入新客核对', async () => {
    await bt('新建客户需求').click()
    await page.getByPlaceholder('输入虚构称呼，例如叶女士').fill(name)
    await txt('完整多轮对话').click()
  })
  const hint = await page.locator('h3:has-text("确认之前") + p').innerText()
  const issues = []
  if (hint.includes('猫是否随住') || !hint.includes('猫会随住') || !hint.includes('周末'))
    issues.push('已明确猫随住，提示未区分已确认和待确认事项')
  await shot('input')
  await step('完整回放并核实默认未选例外', async () => {
    await bt('生成核对草稿').click()
    await expect(txt('采纳例外')).toBeVisible()
  })
  const turns = await page.locator('.history article').count()
  const proofs = {}
  for (const key of ['目标月租', '宠物随住', '通勤地点', '交通方式']) {
    const proof = bt('定位' + key)
    await proof.click()
    const marked = page.locator('.history article').filter({ has: page.locator('mark') })
    const target = (await marked.locator('small').innerText()).trim()
    expect(await proof.innerText()).toBe(target)
    proofs[key] = target
  }
  if (turns !== 3 || Object.values(proofs).join() !== '01,02,03,03')
    issues.push('三轮原话未按对应轮次定位')
  await shot('draft')
  const preview = () => bt(/确认保存 \d+ 项修改/).click()
  if (back)
    await step('关闭初次预览', async () => {
      await preview()
      await txt('返回修改').click()
    })
  if (adopt) await step('采纳条件上限', () => txt('采纳例外').click())
  await step('复核后确认', async () => {
    if (i === 1) await expect(bt(/确认保存 11 项修改/)).toBeVisible()
    await preview()
    const box = page.locator('.ant-drawer-content:visible')
    if (adopt) await expect(box).toContainText('3,500')
    else await expect(box).not.toContainText('3,500')
    await txt('确认写入档案').click()
    await expect(bt('匹配房源')).toBeVisible()
  })
  await step('检查正式分组', async () => {
    await bt('匹配房源').click()
    await expect(row('C-156')).toContainText(adopt ? '待核实' : '已排除')
    await expect(row('D-084')).toContainText('禁止养猫')
    await expect(row('B-107')).toContainText('92.67')
    await expect(row('A-032')).toContainText('91.11')
    await shot('match')
  })
  await step(path, async () => {
    if (i <= 4) {
      await row('C-156')
        .getByRole('button', { name: /松石公寓/ })
        .click()
      await expect(txt('房源详情与依据')).toBeVisible()
      await expect(txt('创建核实提醒')).toHaveCount(adopt ? 1 : 0)
    } else if (i <= 7) {
      for (const id of ['B-107', 'A-032']) await row(id).getByRole('checkbox').check()
      await txt('对比 2 套').click()
      await expect(page.locator('.comparison section')).toHaveCount(2)
    } else {
      await txt('调整试算').click()
      await txt('查看试算结果').click()
      await expect(txt('退出试算')).toBeVisible()
      await expect(txt('加入推荐清单')).toHaveCount(0)
    }
  })
  await shot('result')
  return {
    scenario,
    observed:
      'B-107、A-032 分别为 92.67、91.11 分，C-156 ' + (adopt ? '待核实' : '排除') + '，D-084 禁止养猫。',
    issues,
    metrics: { hint, turns, proofs },
  }
}

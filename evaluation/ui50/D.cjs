const { expect } = require('../../web/node_modules/@playwright/test')
module.exports = async ({ page, i, bt, txt, step, shot }) => {
  const slot = Math.max(0, i - 2)
  const who = ['', 'zhou', 'xu'][slot % 3],
    time = ['2026-12-25T09:20', '2026-12-25T08:50', '2026-12-24T17:30'][Math.floor(slot / 3)]
  const choice = { zhou: '周宁', xu: '许然', '': '全店' }[who]
  await step('切换模拟店经理', async () => {
    await bt('空间切换').click()
    await bt(/沈知远.*店经理/).click()
    await expect(page.getByLabel('人员范围')).toBeVisible()
  })
  await step('核对最新全店逾期', async () => {
    await expect(page.locator('.wf-detail')).toContainText('T-019')
    await expect(page.locator('.wf-detail')).toContainText('T-020')
    await expect(page.locator('.wf-detail')).toContainText('T-012')
  })
  await step('按人员与时间筛选', async () => {
    await page.getByLabel('人员范围').selectOption(who)
    await page.getByLabel('统计截至时间').fill(time)
    await page.waitForTimeout(330)
  })
  const target = ['T-019', 'T-020', 'T-012'].filter(
    (_, k) => (!who || who === (k === 1 ? 'xu' : 'zhou')) && k < 3 - Math.floor(slot / 3),
  )
  const current = async () =>
    (await txt('当前范围暂无逾期任务').isVisible())
      ? []
      : ((await page.locator('.wf-detail').innerText()).match(/T-\d+/g) || []).sort()
  await step('对照任务编号及归属', async () => {
    await expect.poll(current, { timeout: 3500 }).toEqual(target.sort())
    await shot('detail')
  })
  if (i === 1)
    await step('核对周宁和许然的明细', async () => {
      for (const [person, tasks] of [
        ['zhou', ['T-012', 'T-019']],
        ['xu', ['T-020']],
      ]) {
        await page.getByLabel('人员范围').selectOption(person)
        await expect.poll(current).toEqual(tasks)
        await shot(person)
      }
    })
  await step('复核无样本指标', async () => {
    await bt('AI 效果').click()
    await expect(page.locator('.wf-eval tbody')).toContainText('待测')
    if (i % 3 === 0 || i === 1) {
      await bt('调用成本').click()
      await expect(txt('成本未知')).toBeVisible()
    } else if (i % 3 === 1) {
      await bt('预约与发送').click()
      await expect(page.getByText(/未经确认预约/).first()).toBeVisible()
    }
    if (i === 1 || i % 3 === 2) {
      await bt('指标口径').click()
      await expect(page.locator('.wf-drawer')).toContainText('无有效分母')
    }
  })
  await shot('metrics')
  return {
    scenario: time.replace('T', ' ') + ' · ' + choice + (i === 1 ? '、周宁、许然' : ''),
    observed: '逾期 ' + target.length + ' 项 ' + target.join(' / ') + '，独立指标待测',
    issues: [],
  }
}

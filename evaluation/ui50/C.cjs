const assert = require('node:assert/strict')
module.exports = async ({ page, i, bt, txt, step, shot }) => {
  const [title, time, width] = [
    ['确认周末看房时间', '15:00', 390],
    ['确认可入住日期', '08:15', 320],
    ['复核养宠条件', '09:30', 360],
    ['跟进通勤距离', '10:45', 375],
    ['核实押金支付方式', '11:55', 390],
    ['整理备选房源', '13:20', 412],
    ['回访采光偏好', '14:35', 414],
    ['核实车位租金', '16:50', 360],
    ['确认短租期限', '18:05', 375],
    ['复核物业费和水电费用是否均在月预算范围内', '20:10', 320],
  ][i - 1]
  const retry = i > 1 && i % 2 === 1,
    issues = []
  const rows = page.locator('.wf-cal-item')
  const history = page.locator('section.wf-panel').filter({ has: txt('历史带看') })
  const picker = page.getByLabel('选择客户', { exact: true })
  const scope = page.locator('.wf-page')
  const field = page.getByLabel('提醒事项', { exact: true })
  const date = page.getByLabel('内部到期时间', { exact: true })
  const verify = async (name) => {
    const overflow = await page.evaluate(() =>
      Math.max(
        ...[
          document.documentElement,
          ...document.querySelectorAll('main,.wf-page,.wf-panel,.ant-drawer-body'),
        ].map((el) => el.scrollWidth - el.clientWidth),
      ),
    )
    if (overflow > 1) issues.push(name + ' 横向溢出 ' + overflow + 'px（' + width + 'px）')
    await shot(name)
  }
  const openList = async () => {
    if (await bt('看列表').isVisible()) await bt('看列表').click()
    await txt('全部日程').waitFor()
    assert.equal(await picker.inputValue(), 'C-024')
  }
  const visits = async () => {
    await scope.getByRole('button', { name: '带看记录', exact: true }).click()
    await history.waitFor()
    assert.equal(await picker.inputValue(), 'C-024')
    return history.innerText()
  }
  let baseline, prior, day, metrics
  const today = async (count) => {
    for (const [key, n] of [
      ['今日待跟进', count],
      ['今日带看', 0],
    ]) {
      const card = page.locator('.stats button').filter({ hasText: key })
      await card
        .locator('strong')
        .filter({ hasText: new RegExp('^' + n + '$') })
        .waitFor()
    }
  }
  if (i === 1) await today(4)
  await step('检查跟进方式的初始可见性并切换登记沟通', async () => {
    await page.setViewportSize({ width, height: i === 1 ? 844 : 812 })
    await bt('菜单').click()
    await bt('跟进日程').click()
    await picker.selectOption('C-024')
    await field.waitFor()
    const tabs = page.locator('.wf-schedule .wf-tabs')
    const buttons = tabs.getByRole('button')
    assert.deepEqual(await buttons.allInnerTexts(), ['跟进提醒', '预约带看', '沟通草稿', '登记沟通'])
    // 点击会自动滚动标签栏，先保留初始位置的测量和截图。
    metrics = await tabs.evaluate((bar) => {
      const rect = bar.getBoundingClientRect()
      const left = rect.left + bar.clientLeft,
        top = rect.top + bar.clientTop
      const hidden = [...bar.querySelectorAll('button')]
        .filter((button) => {
          const b = button.getBoundingClientRect()
          return (
            b.left < left - 0.5 ||
            b.right > left + bar.clientWidth + 0.5 ||
            b.top < top - 0.5 ||
            b.bottom > top + bar.clientHeight + 0.5 ||
            button.scrollWidth > button.clientWidth
          )
        })
        .map((button) => button.innerText.trim())
      return { width: window.innerWidth, hidden, overflow: bar.scrollWidth - bar.clientWidth }
    })
    await shot('tabs')
    if (metrics.hidden.length || metrics.overflow > 0)
      issues.push(
        width +
          'px 跟进方式横向溢出 ' +
          metrics.overflow +
          'px，裁切标签 ' +
          (metrics.hidden.join('、') || '无'),
      )
    await tabs.getByRole('button', { name: '登记沟通', exact: true }).click()
    await page.getByLabel('本次沟通记录', { exact: true }).waitFor()
    await tabs.getByRole('button', { name: '跟进提醒', exact: true }).click()
    await field.waitFor()
  })
  await step('记录客户带看历史和全部日程', async () => {
    prior = await visits()
    await scope.getByRole('button', { name: '跟进日程', exact: true }).click()
    await bt('看列表').waitFor()
    await openList()
    baseline = await rows.allInnerTexts()
    await verify('baseline')
  })
  const review = async (value) => {
    await bt('核对跟进提醒').click()
    await bt('确认创建提醒').waitFor()
    await txt('仅更新站内提醒，不会预约或发消息。').waitFor()
    await page
      .locator('.wf-drawer .wf-quote')
      .getByText(value, { exact: true })
      .or(page.locator('.wf-drawer .wf-quote').filter({ hasText: value }))
      .first()
      .waitFor()
  }
  await step('填写站内提醒并核对', async () => {
    const start = await date.getAttribute('min')
    day =
      i === 1
        ? start.slice(0, 10)
        : new Date(Date.parse(start.slice(0, 10)) + (1 + (i % 3)) * 86400000).toISOString().slice(0, 10)
    const initial = retry ? title + '（待校对）' : title
    await field.fill(initial)
    await date.fill(day + 'T' + time)
    await verify('form')
    await review(initial)
  })
  if (retry)
    await step('取消审核并修订后重新核对', async () => {
      await verify('draft')
      await bt('取消').click()
      await bt('确认创建提醒').waitFor({ state: 'hidden' })
      assert.deepEqual(await rows.allInnerTexts(), baseline)
      assert.equal(await date.inputValue(), day + 'T' + time)
      await field.fill(title)
      await review(title)
    })
  await step('确认创建并查验回执', async () => {
    await verify('review')
    await bt('确认创建提醒').click()
    await page
      .getByText(/已创建站内提醒 · 回执/)
      .first()
      .waitFor()
    await rows.filter({ hasText: title }).waitFor()
    await verify('created')
  })
  await step('核对带看历史并重新进入日程检查唯一新增项', async () => {
    assert.equal(await visits(), prior)
    await verify('visits')
    await scope.getByRole('button', { name: '跟进日程', exact: true }).click()
    await bt('看列表').waitFor()
    await openList()
    const item = rows.filter({ hasText: title })
    assert.equal(await item.count(), 1)
    for (const value of [day.slice(5).replace('-', '.'), time, title, '待跟进', '取消提醒'])
      await item.getByText(value, { exact: true }).waitFor()
    assert.deepEqual(await rows.filter({ hasNotText: title }).allInnerTexts(), baseline)
    await item.scrollIntoViewIfNeeded()
    await verify('timeline')
  })
  if (i === 1)
    await step('核对客户动态与工作台提醒数量', async () => {
      await bt('菜单').click()
      await bt('客户档案').click()
      await page.locator('button.clientGrid.row').filter({ hasText: 'C-024' }).click()
      await txt('客户动态').waitFor()
      const timeline = await page.locator('.clientLayout .timeline').innerText()
      assert.ok(timeline.includes(title))
      assert.ok(timeline.includes('周五'))
      assert.ok(!timeline.includes('模拟发件'))
      await shot('customer')
      await bt('菜单').click()
      await bt('工作台').click()
      await today(5)
      await shot('dashboard')
    })
  return {
    scenario:
      width + 'px 林女士 ' + title + ' ' + day + ' ' + time + (retry ? ' 取消后修订再审' : ' 直接核对'),
    observed:
      '收到回执，重进后全部日程从' +
      baseline.length +
      '项增至' +
      (baseline.length + 1) +
      '项，仅新增指定时间的待跟进提醒，历史带看无变化。',
    issues,
    metrics,
  }
}

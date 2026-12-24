const assert = require('node:assert/strict')
module.exports = async ({ page, i, bt, txt, step, shot }) => {
  const scenario = [
    '档案整理摘要后接收，核对逾期待办 T-019 随客户转交',
    '核对待办后接收',
    '临时取消轮班撤回',
    '接班人要求补充时间后退回',
    '档案整理摘要后接收',
    '返回修订摘要后接收',
    '撤回后重新交班并接收',
    '退回后补充说明再接收',
    '取消退回改为接收',
    '核对接收时取消并保留原负责人',
  ][i - 1]
  const issues = []
  const metrics = { identified: null, recipientReason: null, senderReason: null }
  const issue = (message) => {
    if (!issues.includes(message)) issues.push(message)
  }
  const click = (label) => bt(label).click()
  const pick = page.getByLabel('选择客户', { exact: true })
  const status = page.locator('.wf-page .wf-status')
  const records = page.getByLabel('选择交接记录')
  const quote = page.locator('.wf-page .wf-quote')
  const box = page.getByLabel('交接摘要', { exact: true })
  const drawer = page.locator('.wf-drawer:visible')
  let name,
    id,
    summary,
    record,
    counts,
    viewer = '周宁'
  const results = []
  const originalTask = '跟进两居备选房源'
  async function checkTasks(who, count, hasTask, photo) {
    await step('核对' + who + '的待办列表和 T-019', async () => {
      await click('我的待办')
      await page.locator('h2').filter({ hasText: '待处理' }).waitFor()
      const rows = page.locator('button.taskGrid.row')
      await rows.nth(count - 1).waitFor()
      await rows.nth(count).waitFor({ state: 'detached' })
      assert.equal(await rows.count(), count)
      const row = rows.filter({ hasText: originalTask })
      assert.equal(await row.count(), hasTask ? 1 : 0)
      if (hasTask) {
        assert.match(await row.innerText(), /陈先生[\s\S]*已逾期/)
        await row.click()
        await page.locator('aside.advice h2').filter({ hasText: 'C-019' }).waitFor()
      }
      await shot(photo)
      if (hasTask) {
        await click('处理任务')
        const task = page.locator('.wf-cal-item').filter({ hasText: 'T-019' })
        await task.waitFor()
        const text = await task.innerText()
        for (const token of [originalTask, '陈先生', '已逾期', '17:00'])
          assert.ok(text.includes(token), text)
        await shot(photo + 'Detail')
      }
    })
  }
  async function role(who) {
    await step('切换到' + who, async () => {
      await click('空间切换')
      await click(who + ' · 经纪人')
      await page
        .locator('.person .identity b')
        .filter({ hasText: who })
        .first()
        .waitFor({ state: 'attached' })
      viewer = who
      if (i === 1 && who === '许然') {
        await click('工作台')
        const total = bt(/全部待办\s*\d+/)
        await total.waitFor()
        metrics.total = Number((await total.innerText()).match(/全部待办\s*(\d+)/)[1])
        metrics.sidebar = Number(await bt('我的待办').locator('small').innerText())
        assert.equal(metrics.total, 3)
        if (metrics.sidebar !== metrics.total)
          issue(
            '许然接收前侧栏我的待办为 ' + metrics.sidebar + '，工作台全部待办为 ' + metrics.total + '。',
          )
        await shot('inbox')
        await total.click()
        await click(/^待接手\s*1$/)
        await click('查看交接')
      } else await click('团队交接')
      await records.waitFor()
      await records.selectOption(record)
    })
  }
  async function check(state) {
    // The original build sometimes selects another receipt with the same simulated timestamp.
    if (state !== '待接收') {
      await records
        .locator('option[value="' + record + '"]')
        .filter({ hasText: state })
        .waitFor({ state: 'attached' })
      if ((await records.inputValue()) !== record) {
        issue('确认后自动跳到了其他交接记录，需重新选中本次申请。')
        await records.selectOption(record)
      }
    }
    await status.filter({ hasText: state }).waitFor()
    assert.equal(await status.innerText(), state)
    assert.equal(await records.inputValue(), record)
    const label = await records.locator('option:checked').textContent()
    if (state === '待接收') assert.ok(label.includes(name) || label.includes(id.slice(-4)), label)
    else {
      const owner = state === '已接收' ? '许然' : '周宁'
      const heading = await page.locator('.wf-page h2').first().innerText()
      const expected = viewer === owner ? name : record.slice(-6)
      const identified = label.includes(expected) && heading.includes(expected)
      const kind = viewer === owner ? 'ownerName' : 'receipt'
      metrics[kind] = metrics[kind] !== false && identified
      metrics.identified = metrics.identified !== false && identified
      if (!identified)
        issue(
          viewer === owner
            ? '当前负责人查看已关闭的申请时缺少客户称呼。'
            : '无档案权限的交接当事人缺少可辨认的回执代号。',
        )
      if (viewer !== owner) {
        const visible = label + '\n' + (await page.locator('.wf-page').innerText())
        for (const token of [id, name, summary, '待接手事项', '打开已接收的客户档案'])
          assert.ok(!visible.includes(token), '无档案权限却仍可见客户内容')
      }
    }
    for (const token of ['周宁', '许然', state]) assert.ok(label.includes(token), label)
  }
  async function profile(owner) {
    await click('客户档案')
    await page.locator('button.clientGrid.row').filter({ hasText: id }).click()
    await page
      .getByText(new RegExp(owner + '\\s*负责'))
      .first()
      .waitFor()
    await txt('当前需求').waitFor()
  }
  async function create(round) {
    await step('周宁核对客户及待接手事项', async () => {
      if (round === 1) await click('团队交接')
      await pick.or(bt('发起交接')).first().waitFor()
      if (!(await pick.isVisible())) await click('发起交接')
      await pick.waitFor()
      if (round === 1) {
        const total = await pick.locator('option').count()
        await pick.selectOption(i === 1 ? 'C-019' : { index: (i - 2) % total })
        id = await pick.inputValue()
        name = (await pick.locator('option:checked').textContent()).split('　')[0]
      } else await pick.selectOption(id)
      const recipient = page.locator('label.wf-label').filter({ hasText: '拟接手人' }).locator('select')
      await recipient.selectOption(
        await recipient.locator('option').filter({ hasText: '许然' }).first().getAttribute('value'),
      )
      counts = await page
        .locator('.wf-page .wf-note')
        .filter({ hasText: /^待办 .*未来预约/ })
        .innerText()
      if (i === 1) {
        assert.equal(name, '陈先生')
        await txt('T-019').waitFor()
      }
      if (i === 1 || i === 5) {
        await click('根据档案整理')
        await page
          .getByText(/本地规则草稿/)
          .first()
          .waitFor()
        summary = await box.inputValue()
        assert.ok(summary.trim())
      } else {
        summary =
          name +
          '轮班交接，请核对需求和待办。' +
          (round === 2 ? '补充说明：时间尚待客户确认，请先联系核实。' : '联系前请核实预约时间。')
        await box.fill(summary)
      }
      await click('核对交接申请')
      await drawer.getByText(id, { exact: false }).first().waitFor()
      if (i === 6) {
        await click('返回修改')
        assert.equal(await box.inputValue(), summary)
        summary += '请勿直接确认预约。'
        await box.fill(summary)
        await click('核对交接申请')
      }
      assert.equal(await drawer.locator('.wf-quote').textContent(), summary)
      await shot('review' + round)
    })
    await step('提交申请并检查原负责人', async () => {
      await click('确认发起交接')
      await bt('撤回申请').waitFor()
      record = await records.inputValue()
      await check('待接收')
      await page
        .getByText(/确认接收前，仍由 周宁 负责跟进/)
        .first()
        .waitFor()
      assert.equal(await quote.textContent(), summary)
      await shot('pending' + round)
    })
  }
  async function decide(action, round) {
    const reason = '请补充客户可联系时间及预约确认情况'
    if (action !== '撤回') await role('许然')
    await step('核对' + action + '前的交接内容', async () => {
      await check('待接收')
      assert.equal(await quote.textContent(), summary)
      assert.equal(
        await page
          .locator('.wf-page .wf-note')
          .filter({ hasText: /^待办 .*未来预约/ })
          .innerText(),
        counts,
      )
      if (action === '退回' || i === 9) {
        await click('退回')
        assert.ok(await bt('核对退回').isDisabled())
        await page.getByPlaceholder('请说明需补充核实的内容').fill(reason)
        if (i === 9) await click('取消退回')
      }
      await click(action === '撤回' ? '撤回申请' : '核对' + action)
      await drawer.getByText(record, { exact: false }).first().waitFor()
      if (action === '退回') await drawer.getByText(new RegExp(reason)).waitFor()
      await shot('decision' + round)
    })
    await step(i === 10 ? '取消接收' : '确认' + action, async () => {
      const state = i === 10 ? '待接收' : '已' + action
      await click(i === 10 ? '取消' : '确认' + action)
      await drawer.waitFor({ state: 'hidden' })
      await check(state)
      await Promise.all([
        page.waitForResponse((r) => new URL(r.url()).pathname === '/api/v1/handoffs' && r.ok()),
        click('刷新'),
      ])
      await page.locator('.wf-page button:enabled').filter({ hasText: '刷新' }).waitFor()
      await check(state)
      if (action === '退回') {
        metrics.recipientReason = (await page.locator('.wf-page').innerText()).includes(reason)
        if (!metrics.recipientReason) issue('许然退回后，交接详情不显示退回原因。')
      }
      await shot('result' + round)
      results.push(state)
    })
    if (action === '撤回') {
      await role('许然')
      await check('已撤回')
      await shot('withdrawn' + round)
    }
    if (action !== '接收' || i === 10) await role('周宁')
    await step('复查客户档案负责人', async () => {
      const owner = results.at(-1) === '已接收' ? '许然' : '周宁'
      await check(results.at(-1))
      if (action === '退回') {
        metrics.senderReason = (await page.locator('.wf-page').innerText()).includes(reason)
        if (!metrics.senderReason) issue('周宁查看已退回交接时看不到许然填写的原因。')
        await shot('returned' + round)
      }
      if (owner === '许然') {
        await click('打开已接收的客户档案')
        await page
          .getByText(/许然\s*负责/)
          .first()
          .waitFor()
        await txt('当前需求').waitFor()
      } else await profile(owner)
      await shot('owner' + round)
    })
    if (results.at(-1) === '已接收') {
      if (i === 1) await checkTasks('许然', 3, true, 'tasks')
      await role('周宁')
      await check('已接收')
      await shot('formerOwner' + round)
      if (i === 1) await checkTasks('周宁', 4, false, 'originTasks')
    }
  }
  if (i === 1) {
    await checkTasks('周宁', 5, true, 'beforeTasks')
    id = 'C-019'
    await step('核对陈先生原档案', async () => {
      await profile('周宁')
      await shot('origin')
    })
  }
  await create(1)
  await decide([3, 7].includes(i) ? '撤回' : [4, 8].includes(i) ? '退回' : '接收', 1)
  if ([7, 8].includes(i)) {
    const previous = record
    await click('发起交接')
    await create(2)
    assert.notEqual(previous, record)
    await decide('接收', 2)
  }
  return {
    scenario: name + ' / ' + scenario,
    observed:
      name +
      ' ' +
      id +
      '，' +
      counts +
      '，' +
      results.join(' → ') +
      '，档案显示' +
      (results.at(-1) === '已接收' ? '许然' : '周宁') +
      '负责' +
      (i === 1 ? '，逾期待办 T-019 随客户转交，周宁待办由 5 减至 4，许然接收后有 3 项' : ''),
    issues,
    metrics,
  }
}

const assert = require('node:assert/strict')
const samples = [
  ['乔女士', 2, 3100, '目标月租', 2800],
  ['云杉女士', 2, 3200, '意向区域', '云港北区'],
  ['微澜先生', 1, 2200, '入住时间', '下月初'],
  ['溪桥女士', 3, 5300, '看房意向', '周日下午'],
  ['星野先生', 2, 3900, '目标月租', 3600],
  ['月桂女士', 1, 2700, '意向区域', '南湾公园附近'],
  ['清沐先生', 3, 4600, '入住时间', '两周内'],
  ['青禾女士', 2, 3700, '看房意向', '工作日晚七点'],
  ['茶山先生', 1, 3100, '目标月租', 2850],
  ['夏帆女士', 3, 4900, '意向区域', '云港西区'],
]
module.exports = async ({ page, i, bt, txt, step, shot }) => {
  const [name, n, cap, key, val] = samples[i - 1]
  const hard = i === 4 || i === 7 || i === 10
  const rooms = (hard ? '只接受' : '') + ' 一两三'[n] + '居' + (hard ? '' : '优先')
  const price = (v) => v.toLocaleString('zh-CN') + ' 元/月'
  const expected = {
    目标户型: rooms,
    月租上限: price(cap),
    [key]: typeof val === 'number' ? '约 ' + price(val) : val,
  }
  const fields = [
    ['月租上限', cap],
    [key, val],
  ]
  if (i === 1) {
    expected['看房意向'] = '周六是否有空还得再确认'
    fields.push(['看房意向', expected['看房意向']])
  }
  const raw =
    i === 1
      ? '我想租两居，目标每月 2800 元，不能超过 3100 元，周六是否有空还得再确认。'
      : rooms +
        '，月租不能超过' +
        cap +
        '元，' +
        key +
        '是' +
        val +
        (typeof val === 'number' ? '元' : '') +
        '。'
  const issues = []
  let chinese = null
  const field = (k) => page.locator('.fieldEditor').getByLabel(k, { exact: true })
  const apply = async () => {
    await bt('应用到草稿').click()
    await page.locator('.fieldEditor').waitFor({ state: 'hidden' })
  }
  async function verify(scope) {
    for (const [key, value] of Object.entries(expected)) {
      const row = page
        .locator(scope + ' .facts > div')
        .filter({ has: page.getByText(key, { exact: true }) })
      assert.equal((await row.locator('dd').innerText()).trim(), value, key + ' 核对失败')
    }
  }
  await step('手工建档 ' + name, async () => {
    await bt('新建客户需求').click()
    await page.getByPlaceholder('输入虚构称呼，例如叶女士').fill(name)
    await page.getByPlaceholder('输入或粘贴模拟对话，可直接使用手工表单').fill(raw)
    if (i === 1) await shot('input')
    await bt('手工录入').click()
    await bt('修改目标户型').waitFor()
  })
  if (i === 1 || i === 2) {
    await step('填写中文户型并检查采纳情况', async () => {
      await bt('修改目标户型').click()
      await field('目标户型').fill('两居')
      await shot('chinese')
      await apply()
      const value = page
        .locator('.fieldRow')
        .filter({ has: bt('修改目标户型') })
        .locator('.fieldVal')
      chinese = (await value.innerText()).trim()
      assert.ok(await page.getByLabel('选入目标户型', { exact: true }).isChecked())
      await shot('applied')
      if (chinese === '未提供') {
        issues.push('目标户型输入“两居”后点击应用，编辑框关闭，建议值仍为“未提供”，改填数字 2 后成功。')
        await shot('ignored')
      } else {
        assert.equal(chinese, rooms, '中文户型应用后建议值不符')
      }
    })
  }
  if (i !== 1 && chinese !== rooms) fields.unshift(['目标户型', n])
  async function fill(k, v) {
    await step('填写' + k + ' ' + v, async () => {
      await bt('修改' + k).click()
      await field(k).fill(String(v))
      if (k === '目标户型' && hard) await page.getByLabel('只接受该户型').check()
      if (i === 1 && k === '目标户型') await shot('number')
      if (i === 1 && k === '月租上限') await shot('budget')
      await apply()
    })
  }
  for (const [k, v] of fields) await fill(k, v)
  if (i === 1) {
    await shot('review')
    if (chinese === '未提供') {
      await fill('目标户型', n)
      await shot('corrected')
    }
  }
  await step('核对保存预览', async () => {
    await bt(new RegExp('确认保存\\s*' + Object.keys(expected).length + '\\s*项修改')).click()
    await txt('保存前复核').waitFor()
    await page.locator('.ant-drawer h2').filter({ hasText: name }).waitFor()
    await verify('.ant-drawer')
  })
  await shot('preview')
  await step('确认写入并核对定稿', async () => {
    await bt('确认写入档案').click()
    await txt('当前需求').waitFor()
    await page.getByRole('heading', { name: new RegExp(name) }).waitFor()
    await verify('.clientLayout')
    if (i === 1) await shot('written')
  })
  await shot('saved')
  if (i === 1) {
    const id = (await page.locator('.heading h1 small').innerText()).trim()
    assert.ok(id, '未显示客户代号')
    await step('返回全部客户', async () => {
      await bt('全部客户').click()
      await page.locator('button.clientGrid.row').filter({ hasText: id }).waitFor()
    })
    await shot('list')
    await step('按姓名及代号重开档案并核对四项', async () => {
      await page
        .locator('button.clientGrid.row')
        .filter({ hasText: name })
        .filter({ hasText: id })
        .click()
      await txt('当前需求').waitFor()
      await page.getByRole('heading', { name: new RegExp(name) }).waitFor()
      assert.equal((await page.locator('.heading h1 small').innerText()).trim(), id)
      await verify('.clientLayout')
    })
    await shot('reopen')
  }
  return {
    scenario: name + '手工建档，' + raw,
    observed:
      '预览与定稿均为' +
      Object.values(expected).join('、') +
      '，姓名一致。' +
      (i === 1 ? '从列表重开同一档案后四项一致。' : ''),
    issues,
    metrics: { chinese },
  }
}

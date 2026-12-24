import { randomUUID } from 'node:crypto'
import { test, expect, type Page } from '@playwright/test'
import type { Appointment, Handoff, Preview, Receipt, Task, Visit } from '../src/shared/api'

const api = '/api/v1/'
const button = (page: Page, name: string) =>
  page.locator('.wf-page').getByRole('button', { name, exact: true })
const nav = (page: Page, name: string) =>
  page.locator('nav:visible').getByRole('button', { name, exact: true })
async function read<T>(page: Page, path: string): Promise<T> {
  const response = await page.request.get(api + path)
  expect(response.ok(), path).toBeTruthy()
  return response.json()
}
async function post<T>(page: Page, path: string, data: unknown, key: string = randomUUID()): Promise<T> {
  const response = await page.request.post(api + path, { data, headers: { 'Idempotency-Key': key } })
  expect(response.ok(), path).toBeTruthy()
  return response.json()
}
async function sign(page: Page, user_id: string) {
  await post(page, 'sessions', { user_id })
  await page.goto('/')
  await expect(page).toHaveTitle(/EstatePilot/)
  await expect(page.locator('vite-error-overlay')).toHaveCount(0)
}
async function client(page: Page) {
  const approval = await post<Preview>(page, 'actions/preview', {
    action: 'profile.save',
    payload: { name: '模拟租客', profile: { rooms: 2, target: 3000, metro: true } },
  })
  const receipt = await post<Receipt>(
    page,
    'actions/' + approval.action_id + '/confirm',
    { confirmation_token: approval.confirmation_token },
    approval.action_id,
  )
  return receipt.customer_id
}
async function confirm(page: Page, action: string, result: string) {
  const panel = page.locator('.wf-drawer')
  await panel.getByRole('button', { name: action, exact: true }).click()
  await expect(page.locator('.wf-page [role=status]').filter({ hasText: result })).toContainText('回执')
  await expect(panel).toHaveCount(0)
}

test.beforeEach(async ({ page }) => {
  const health = await read<{ env: string }>(page, 'health')
  expect(health.env, '业务流程测试只允许写入 APP_ENV=test 的隔离库').toBe('test')
})

test('提醒、模拟发件和预约分别审核，失败或取消时没有业务副作用', async ({ page }) => {
  await sign(page, 'zhou')
  const id = await client(page)
  await page.reload()
  await nav(page, '跟进日程').click()
  await page.getByLabel('选择客户').selectOption(id)
  await page.getByLabel('提醒事项').fill('核对押金')
  await button(page, '核对跟进提醒').click()
  await page.locator('.wf-drawer').getByRole('button', { name: '返回修改' }).click()
  await expect(page.getByLabel('提醒事项')).toHaveValue('核对押金')
  expect((await read<Task[]>(page, 'tasks')).filter((t) => t.customer_id === id)).toHaveLength(0)
  await button(page, '核对跟进提醒').click()
  await confirm(page, '确认创建提醒', '已创建站内提醒')
  await button(page, '修改').click()
  await page.getByLabel('提醒事项').fill('核对押金和付款周期')
  await button(page, '核对提醒修改').click()
  await confirm(page, '确认修改提醒', '提醒已更新')
  await button(page, '完成').click()
  await confirm(page, '确认完成提醒', '提醒已完成')
  await expect(page.locator('.wf-cal-item')).toContainText('已完成')
  await button(page, '沟通草稿').click()
  await button(page, '根据档案起草').click()
  await expect(page.locator('#wf-draft')).not.toHaveValue('')
  await page.locator('#wf-draft').fill('您好，您方便确认看房时间吗？')
  await button(page, '审核消息').click()
  await confirm(page, '写入模拟发件箱', '已写入模拟发件箱')
  await expect(page.locator('.wf-quote.message')).toContainText('您方便确认看房时间吗')
  await button(page, '登记沟通').click()
  await page.getByLabel('本次沟通记录').fill('客户已经确认看房时间')
  await button(page, '核对沟通记录').click()
  await confirm(page, '确认登记沟通', '已登记沟通')
  await button(page, '预约带看').click()
  await page.getByLabel('符合条件的房源').selectOption('A-032')
  await page.getByLabel('客户确认依据').fill('栖桐苑 10:00 可能有空，还没确认')
  await button(page, '审核预约').click()
  await expect(page.getByRole('alert')).toContainText('请填入客户已明确同意')
  expect(
    (await read<Appointment[]>(page, 'appointments')).filter((a) => a.customer_id === id),
  ).toHaveLength(0)
  await page.getByLabel('客户确认依据').fill('客户确认明天 10:00 看栖桐苑')
  await button(page, '审核预约').click()
  await confirm(page, '确认模拟预约', '已登记模拟预约')
  await expect(page.locator('.wf-cal-item')).toContainText('已预约')
  await button(page, '看列表').click()
  await expect(page.locator('.wf-cal-item')).toHaveCount(2)
  await button(page, '按日历查看').click()
  await button(page, '改期').click()
  const input = page.getByLabel('客户确认的开始时间')
  await input.fill((await input.inputValue()).slice(0, 11) + '11:00')
  await page.getByLabel('客户确认依据').fill('客户确认改到明天 11:00 看栖桐苑')
  await button(page, '审核改期').click()
  await confirm(page, '确认模拟改期', '已改期')
  await expect(page.locator('.wf-cal-item')).toContainText('11:00')
  await button(page, '取消预约').click()
  await confirm(page, '确认取消预约', '预约已取消')
  await expect(page.locator('.wf-cal-item')).toContainText('已取消')
})

test('一场带看分两套记录，申请、接收后核对历史和未完成任务的归属', async ({ page }) => {
  await sign(page, 'zhou')
  const id = await client(page)
  await page.reload()
  await nav(page, '跟进日程').click()
  await page.getByLabel('选择客户').selectOption(id)
  await page.getByLabel('提醒事项').fill('询问押金')
  await button(page, '核对跟进提醒').click()
  await confirm(page, '确认创建提醒', '已创建站内提醒')
  await button(page, '带看记录').click()
  await button(page, '填入示例').click()
  await button(page, '整理逐套反馈').click()
  await expect(page.getByLabel('客户反馈')).toHaveValue('临街太吵')
  await button(page, '不考虑').click()
  await page.locator('.wf-tabs button', { hasText: 'B-107' }).click()
  await expect(page.getByLabel('客户反馈')).toHaveValue(/问问押金/)
  await button(page, '感兴趣').click()
  await button(page, '暂存').click()
  await expect(page.getByText(/草稿已暂存/)).toBeVisible()
  await button(page, '跟进日程').click()
  await button(page, '带看记录').click()
  await expect(page.getByText(/已恢复上次暂存/)).toBeVisible()
  await expect(page.getByLabel('客户反馈')).toHaveValue('临街太吵')
  await expect(button(page, '不考虑')).toHaveAttribute('aria-pressed', 'true')
  await button(page, '逐套核对').click()
  await confirm(page, '确认保存 2 套反馈', '已保存本次带看记录')
  expect((await read<{ revision: number }>(page, 'visit-drafts/' + id)).revision).toBe(0)
  await expect(page.getByText('1 场', { exact: true })).toBeVisible()
  await button(page, '团队交接').click()
  await button(page, '根据档案整理').click()
  await expect(page.getByLabel('交接摘要')).toHaveValue(/询问押金/)
  await button(page, '核对交接申请').click()
  await confirm(page, '确认发起交接', '已发起交接')
  const handoff = (await read<Handoff[]>(page, 'handoffs')).find((h) => h.customer_id === id)
  expect(handoff?.status).toBe('pending')
  expect(handoff?.tasks[0].owner_id).toBe('zhou')
  await sign(page, 'xu')
  await nav(page, '团队交接').click()
  await page.getByLabel('选择交接记录').selectOption(handoff!.id)
  await expect(page.locator('.wf-quote')).toContainText('询问押金')
  await button(page, '核对接收').click()
  await confirm(page, '确认接收', '交接申请已接收')
  const tasks = (await read<Task[]>(page, 'tasks')).filter((t) => t.customer_id === id)
  const visits = (await read<Visit[]>(page, 'visits')).filter((v) => v.customer_id === id)
  expect(tasks).toHaveLength(1)
  expect(tasks[0].owner_id).toBe('xu')
  expect(visits).toHaveLength(1)
  expect(visits[0].owner_id).toBe('zhou')
  expect(visits[0].items.map((item) => item.listing_id)).toEqual(['A-032', 'B-107'])
})

test('确认回包丢失时，刷新后只查询原回执，避免重复写入', async ({ page }) => {
  await sign(page, 'zhou')
  const id = await client(page)
  await page.reload()
  await nav(page, '跟进日程').click()
  await page.getByLabel('选择客户').selectOption(id)
  await page.getByLabel('提醒事项').fill('核对到账回执')
  await button(page, '核对跟进提醒').click()
  await page.route(
    '**/api/v1/actions/*/confirm',
    async (route) => {
      const result = await route.fetch()
      expect(result.ok()).toBeTruthy()
      await route.abort('failed')
    },
    { times: 1 },
  )
  await page.locator('.wf-drawer').getByRole('button', { name: '确认创建提醒' }).click()
  await expect(button(page, '查询原操作回执')).toBeVisible()
  await expect(button(page, '核对跟进提醒')).toBeDisabled()
  await page.reload()
  await nav(page, '跟进日程').click()
  await button(page, '查询原操作回执').click()
  await expect(page.getByText(/原操作已生效/)).toBeVisible()
  expect((await read<Task[]>(page, 'tasks')).filter((t) => t.customer_id === id)).toHaveLength(1)
})

test('店经理可按人核对周报，评估员仅可读匿名汇总', async ({ page }) => {
  await sign(page, 'manager')
  await expect(page.locator('.wf-chart svg')).toBeVisible()
  await button(page, '数据表').click()
  await expect(page.locator('.wf-analytics tbody tr')).toHaveCount(7)
  await page.getByLabel('人员范围').selectOption('zhou')
  await button(page, '只看明细').click()
  await expect(page.getByRole('heading', { name: '任务明细' })).toBeVisible()
  await expect(page.locator('.wf-detail')).not.toContainText('许然')
  await sign(page, 'evaluator')
  await expect(nav(page, '门店看板')).toHaveCount(0)
  await expect(page.locator('.wf-eval tbody')).toContainText('待测')
  await button(page, '调用成本').click()
  await expect(page.getByText('成本未知', { exact: true })).toBeVisible()
  await button(page, '预约与发送').click()
  await expect(page.getByText(/未经确认预约/)).toBeVisible()
  await button(page, '指标口径').click()
  await expect(page.locator('.wf-drawer')).toContainText('无有效分母')
})

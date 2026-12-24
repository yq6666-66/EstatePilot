/**
 * 仅在本机隔离的 SaaS 测试库上运行。启动后端及同源前端后，在项目根目录运行
 * node web/scripts/portal-check.mjs 。EP_PORTAL_URL 可覆盖本机默认地址。
 * 未配置 EP_PLATFORM_PASSWORD 时仅走游客流程。通过测试环境注入该密码和
 * EP_PLATFORM_USERNAME（默认 operator）可验证企业全流程，将创建两个账号、
 * 一家企业及两个门店，录入虚构资料并办理交接。请勿连接真实业务数据库。
 * 若专门验证满额注册，使用 EP_TRIAL_LIMIT=1 启动测试后端，并在脚本环境设置
 * EP_PORTAL_FULL=1 。此时先注册一个占用名额的账号，再验证无个人空间时的企业流程。
 * 默认使用 Windows Edge，其他系统用 Playwright Chromium，可用 EP_BROWSER 指定。
 * 截图仅存于本机 .local/portal-check 或 .local/portal-check-full，可能包含测试账号或邀请，禁止上传。
 */
import { chromium, expect as playwrightExpect } from '@playwright/test'
import { randomBytes } from 'node:crypto'
import { mkdir } from 'node:fs/promises'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const expect = playwrightExpect.configure({ timeout: 18000 })
const base = new URL(process.env.EP_PORTAL_URL || 'http://127.0.0.1:15189')
const full = process.env.EP_PORTAL_FULL === '1'
if (full && !process.env.EP_PLATFORM_PASSWORD) throw new Error('满额场景需要平台测试账号。')
if (
  !['http:', 'https:'].includes(base.protocol) ||
  !['127.0.0.1', 'localhost', '[::1]'].includes(base.hostname) ||
  base.username ||
  base.password
)
  throw new Error('只允许本地隔离测试服务。')
const resultDir = fileURLToPath(
  new URL(full ? '../../.local/portal-check-full/' : '../../.local/portal-check/', import.meta.url),
)
await mkdir(resultDir, { recursive: true })
const browser = await chromium.launch({
  channel: process.env.EP_BROWSER || (process.platform === 'win32' ? 'msedge' : undefined),
})
const errors = []
const tag = randomBytes(4)
  .toString('hex')
  .replace(/\d/g, (digit) => 'ghijklmnop'[Number(digit)])
const admin = 'owner_' + tag
const member = 'broker_' + tag
const company = '青禾房产 ' + tag
const password = randomBytes(18).toString('hex')
const operator = process.env.EP_PLATFORM_USERNAME || 'operator'
const platformPassword = process.env.EP_PLATFORM_PASSWORD
let current
const desktop = { width: 1440, height: 900 }
const mobile = { width: 375, height: 820 }

function button(page, name) {
  return page.getByRole('button', { name, exact: typeof name === 'string' })
}
async function click(page, name) {
  await button(page, name).click()
}
async function togglePermission(page, name, checked) {
  const input = page.getByRole('checkbox', { name, exact: true })
  await expect(input).toBeChecked({ checked: !checked })
  await input.press('Space')
  await expect(input).toBeChecked({ checked })
}
async function nav(page, name) {
  current = page
  if (await button(page, '菜单').isVisible()) await click(page, '菜单')
  await click(page.locator('nav:visible'), name)
}
async function checkedPage() {
  const page = await browser.newPage({ viewport: desktop, baseURL: base.origin })
  current = page
  page.setDefaultTimeout(35000)
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('response', (r) => {
    if (r.status() >= 400 && r.url().includes('/api/v1/')) {
      errors.push(r.status() + ' ' + new URL(r.url()).pathname)
    }
  })
  await page.goto('/')
  await button(page, '游客体验').waitFor()
  return page
}
async function snapshot(p, name) {
  current = p
  await p.evaluate(() => document.fonts.ready)
  const { root, windowWidth } = await p.evaluate(() => ({
    root: document.documentElement.scrollWidth,
    windowWidth: window.innerWidth,
  }))
  expect(root, name + ' 横向溢出').toBeLessThanOrEqual(windowWidth + 1)
  await p.screenshot({ path: join(resultDir, name + '.png'), animations: 'disabled', fullPage: true })
}
async function confirm(p) {
  const dialog = p.locator('.ant-modal-confirm:visible')
  await click(dialog, /^确\s*认$/)
  await dialog.waitFor({ state: 'hidden' })
}
async function register(username, name, reserve = false) {
  const p = await checkedPage()
  await click(p, '注册试用账号')
  await p.locator('#ep-username').fill(username)
  await p.locator('#ep-alias').fill(name)
  await p.locator('#ep-password').fill(password)
  await click(p, '注册并继续')
  await button(p, '空间与账号').waitFor()
  if (!reserve) {
    if (full) {
      await p.getByText('个人试用名额暂满').waitFor()
      await expect(button(p, '工作台')).toHaveCount(0)
      await expect(button(p, '提交入驻申请')).toBeVisible()
      await click(p, '刷新名额')
      await snapshot(p, '00-no-trial')
    } else {
      await button(p, '工作台').waitFor()
    }
  }
  return p
}
async function accept(p, terms) {
  await nav(p, '空间与账号')
  await click(p, /^刷\s*新$/)
  const incoming = p
    .locator('.ep-item')
    .filter({ hasText: company })
    .filter({ has: button(p, '接受邀请') })
  await expect(incoming).toContainText(terms)
  await click(incoming, '接受邀请')
  await expect(p.locator('.ant-modal-confirm:visible')).toContainText(terms)
  await confirm(p)
  await expect(p.locator('.ep-space-name')).toContainText(company)
}
async function select(p, name, value) {
  const input = p.getByRole('combobox', { name, exact: true })
  await p.locator('.ant-select-selector').filter({ has: input }).click()
  if (await input.isEditable()) await input.fill(value)
  await p
    .locator('.ant-select-dropdown:visible .ant-select-item-option-content')
    .filter({ hasText: value })
    .first()
    .click()
}
async function authorizedRead(a, ops) {
  const ticket = 'SUP-' + tag
  await click(a, '新增工单')
  await select(a, '客户档案', '周舟')
  await a.getByLabel('工单编号').fill(ticket)
  await a.getByLabel('平台人员用户名').fill(operator)
  await togglePermission(a, '预算', true)
  await click(a, '复核授权')
  await confirm(a)
  const row = a.locator('.ep-item').filter({ hasText: ticket })
  await expect(row).toContainText('有效')
  await nav(ops, '工单查阅')
  await select(ops, '授权企业', company)
  await ops.getByLabel('工单编号').fill(ticket)
  let reads = 0
  ops.on('request', (req) => {
    if (req.url().endsWith('/api/v1/sharing/support/read')) reads++
  })
  await click(ops, '只读查阅')
  const facts = ops.locator('.ep-facts')
  await expect(facts).toContainText('目标月租')
  await expect(facts.locator('dt')).toHaveCount(2)
  await expect(ops.locator('.ep-fields')).not.toContainText('林小雨')
  await click(ops, '结束查阅')
  await expect(facts).toHaveCount(0)
  await expect(button(ops, '只读查阅')).toBeEnabled()
  current = a
  await click(row, /撤\s*销/)
  await confirm(a)
  await expect(row).toContainText('已撤销')
  await click(a, '审计记录')
  await a.getByText('支持只读访问').first().waitFor()
  expect(reads, '结束查阅不应重复提交').toBe(1)
  await click(a, '规则与授权')
  console.log('企业签发工单、平台只读预算、关闭查阅、撤销和审计通过')
}
async function delegate(a, m) {
  current = a
  await click(a, '新增授权')
  await select(a, '客户档案', '周舟')
  await select(a, '授权成员', '夏天')
  await togglePermission(a, '修改档案', true)
  await expect(button(a, '复核授权')).toBeDisabled()
  await togglePermission(a, '修改档案', false)
  await togglePermission(a, '发送模拟消息', true)
  await click(a, '复核授权')
  await confirm(a)
  const row = a.locator('.ep-item').filter({ hasText: '夏天' })
  await expect(row).toContainText('有效')
  await nav(m, '客户共享')
  const entry = m.locator('.ep-client').first()
  await expect(entry).toContainText('可代办 1 项')
  await expect(entry).not.toContainText('林小雨')
  await entry.click()
  await click(m, '发送模拟消息')
  await m.getByLabel('代办内容').fill('周末的看房时间，您方便后再告诉我们即可。')
  await click(m, '核对代办')
  await click(m, '确认发送模拟消息')
  await m
    .getByText(/操作已生效/)
    .first()
    .waitFor()
  current = a
  await click(row, /撤\s*销/)
  await confirm(a)
  await expect(row).toContainText('已撤销')
  current = m
  await click(m, /^刷\s*新$/)
  await expect(entry).toContainText('只读')
  console.log('字段约束、代办权限、模拟消息确认与权限撤销通过')
}
async function guestFlow() {
  const p = await checkedPage()
  await snapshot(p, '01-login')
  await p.setViewportSize(mobile)
  await snapshot(p, '02-mobile-login')
  await click(p, '游客体验')
  await p.getByRole('heading', { name: /周宁/ }).waitFor()
  await snapshot(p, '03-mobile-home')
  await nav(p, '空间与账号')
  await p.getByText('切换试用角色').waitFor()
  await snapshot(p, '04-mobile-spaces')
  await click(p, /沈知远/)
  await p.getByRole('heading', { name: '门店看板' }).waitFor()
  await p.setViewportSize(desktop)
  await nav(p, '空间与账号')
  await click(p, /许然/)
  await p.getByRole('heading', { name: /许然/ }).waitFor()
  await nav(p, '模型中心')
  await p.getByRole('heading', { name: '模型体验' }).waitFor()
  await nav(p, '空间与账号')
  await click(p, '退出游客体验')
  await button(p, '游客体验').waitFor()
  await p.close()
  console.log('游客回放、移动端布局、店经理与经纪人切换、模型入口、退出通过')
}
async function modelConnectionFlow(ops) {
  await nav(ops, '模型中心')
  await click(ops, '登记模型')
  const dialog = ops.locator('.ant-modal:visible')
  await dialog.locator('#model').fill('demo/qa:chat')
  await dialog.locator('#version').fill('v1')
  await dialog.locator('#input_price').fill('1')
  await dialog.locator('#output_price').fill('2')
  await click(ops, '保存配置')
  const modal = ops.locator('.mc-connect:visible')
  await expect(modal).toBeVisible()
  const token = randomBytes(20).toString('hex')
  const url = 'https://gateway.invalid/v1'
  await modal.locator('#mc-url').fill(url + '/chat/completions')
  await expect(modal.locator('#mc-secret')).toHaveAttribute('type', 'password')
  await modal.locator('#mc-secret').fill(token)
  await expect(button(modal, '测试并保存')).toBeDisabled()
  await modal.getByRole('checkbox').press('Space')
  await click(modal, '测试并保存')
  const row = ops.locator('.mc-catalog tr').filter({ hasText: 'demo/qa:chat' })
  await expect(row).toContainText('已接入')
  await expect(modal).toHaveCount(0)
  await ops.reload()
  await nav(ops, '模型中心')
  await click(row, '管理连接')
  await expect(modal.locator('#mc-url')).toHaveValue(url)
  await expect(modal.locator('#mc-secret')).toHaveValue('')
  const leaks = await ops.evaluate((raw) =>
    [document.body.innerText, JSON.stringify(localStorage), JSON.stringify(sessionStorage)]
      .some((text) => text.includes(raw)), token)
  expect(leaks).toBe(false)
  await click(modal, '断开连接')
  await click(ops, '确认断开')
  await expect(row).toContainText('未连接')
  console.log('模型登记、确认测试、保存后刷新、密钥不回显和断开连接通过（隔离供应商）')
}
async function enterpriseFlow() {
  const ownerTerms = '总店 · 经纪人 · 企业管理员'
  const memberTerms = '湖畔店 · 经纪人 · 普通成员'
  const a = await register(admin, '周舟')
  await nav(a, '空间与账号')
  await a.getByLabel('企业名称').fill(company)
  await click(a, '提交入驻申请')
  await a.locator('.ep-item').filter({ hasText: company }).getByText('待审核').waitFor()
  const ops = await checkedPage()
  await ops.locator('#ep-username').fill(operator)
  await ops
    .locator('#ep-password')
    .fill(platformPassword)
    .catch(() => {
      throw new Error('未能填写平台登录表单。')
    })
  await click(ops, /^登\s*录$/)
  const focus = ops.locator('.ep-item').filter({ hasText: company })
  await button(focus, '通过申请').waitFor()
  await snapshot(ops, '05-operations')
  await click(focus, '通过申请')
  await confirm(ops)
  await expect(
    ops.locator('.ep-item').filter({ hasText: admin }).filter({ hasText: ownerTerms }),
  ).toHaveCount(1)
  await accept(a, ownerTerms)
  await button(a, '门店与成员').waitFor()
  await expect(a.locator('.taskGrid.row')).toHaveCount(0)
  await nav(a, '房源库')
  await click(a, '前往载入模拟房源')
  await a.getByLabel('新门店名称').fill('湖畔店')
  await a.getByLabel('所属区域').fill('总部')
  await click(a, '创建门店')
  await a.locator('.ep-item').getByText('湖畔店').waitFor()
  await click(a, '载入模拟房源')
  await confirm(a)
  await snapshot(a, '06-stores')
  await nav(a, '房源库')
  await expect(a.locator('.heading')).toContainText('300 套')
  console.log('注册、申请、企业审核、管理员接受邀请、门店配置、载入房源通过')

  const m = await register(member, '夏天')
  await nav(a, '门店与成员')
  await a.getByLabel('成员用户名').fill(member)
  await select(a, '所属门店', '湖畔店')
  await click(a, '发出邀请')
  await confirm(a)
  await expect(a.locator('.ep-item').filter({ hasText: member })).toContainText(memberTerms)
  await accept(m, memberTerms)
  await expect(m.locator('nav')).not.toContainText('门店与成员')
  await expect(m.locator('.identity')).toContainText('湖畔店')
  await nav(a, '工作台')
  await click(a, '新建客户需求')
  await a.getByPlaceholder('输入虚构称呼，例如叶女士').fill('林小雨')
  await click(a, '完整多轮对话')
  await click(a, '生成核对草稿')
  await click(a, '采纳例外')
  await click(a, /确认保存 \d+ 项修改/)
  await click(a, '确认写入档案')
  await expect(a.locator('.heading')).toContainText('林小雨')
  await nav(a, '客户共享')
  await click(a, '规则与授权')
  await click(a, /区域共享/)
  await a.getByRole('switch', { name: '允许支持工单' }).click()
  await click(a, '保存共享规则')
  await confirm(a)
  await expect(a.locator('.heading')).toContainText('区域共享')
  await snapshot(a, '07-rules')
  await a.setViewportSize(mobile)
  await snapshot(a, '08-mobile-rules')
  await a.setViewportSize(desktop)
  await authorizedRead(a, ops)
  await delegate(a, m)
  await m.locator('.ep-client').first().waitFor()
  await expect(m.locator('.ep-client').first()).not.toContainText('林小雨')
  await m.locator('.ep-client').first().click()
  await click(m, '申请接手')
  await button(m, '已申请接手').waitFor()
  await m.locator('.ant-drawer-close:visible').click()
  await m.locator('.ant-drawer-mask').waitFor({ state: 'hidden' })
  await nav(a, '客户共享')
  await click(a, '客户与申请')
  await click(a, /^刷\s*新$/)
  await click(a, '准备交接')
  await click(a, '根据档案整理')
  await click(a, '核对交接申请')
  await click(a, '确认发起交接')
  await a
    .getByText(/已发起交接/)
    .first()
    .waitFor()
  await nav(m, '团队交接')
  await click(m, '核对接收')
  await click(m, '确认接收')
  await m
    .getByText(/交接申请已接收/)
    .first()
    .waitFor()
  await nav(m, '客户档案')
  await expect(m.locator('.clientGrid.row').first()).toContainText('林小雨')
  await snapshot(m, '09-transferred')
  await nav(a, '门店与成员')
  await a.getByText(member, { exact: true }).first().waitFor()
  await snapshot(a, '10-members')
  console.log('跨店邀请、建档复核、区域共享、字段脱敏、双向确认与接收后归属通过')
  if (process.env.EP_BROWSER_MODEL_FIXTURE === '1') await modelConnectionFlow(ops)
}
try {
  if (full) {
    const holder = await register('holder_' + tag, '张航', true)
    await holder.close()
  } else await guestFlow()
  if (platformPassword) await enterpriseFlow()
  else console.log('未设置 EP_PLATFORM_PASSWORD，仅完成游客路径。')
  expect(errors).toEqual([])
} catch (e) {
  if (current && !current.isClosed())
    await current.screenshot({ path: join(resultDir, 'failure.png'), fullPage: true }).catch(() => {})
  if (errors.length) console.error(errors)
  throw e
} finally {
  await browser.close()
}

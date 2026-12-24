import { expect, test, type Locator } from '@playwright/test'
import { mkdirSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { execFileSync } from 'node:child_process'

const enterprise = process.env.EP_FILM_TARGET === 'saas'
const dir = path.resolve(enterprise ? '../.local/enterprise-film' : '../.local/film')
const preview = process.env.EP_FILM !== 'record'
const canvas = { width: 1440, height: 918 }
const cues: { t: number; caption: string; chapter: string }[] = []
const asTime = (ms: number) => new Date(Math.max(0, ms)).toISOString().slice(12, 22)
test('林女士的周末看房安排', async ({ browser, baseURL }) => {
  mkdirSync(dir, { recursive: true })
  const ctx = await browser.newContext({
    baseURL,
    viewport: canvas,
    recordVideo: preview ? undefined : { dir, size: canvas },
  })
  const h = await (await ctx.request.get('/api/v1/health')).json()
  expect(h.env).toBe(enterprise ? 'saas' : 'test')
  if (enterprise) expect(new URL(baseURL!).hostname).toBe('127.0.0.1')
  const page = await ctx.newPage()
  const t0 = Date.now()
  page.setDefaultTimeout(12000)
  page.on('dialog', (d) => d.dismiss())
  const txt = (s: string) => page.getByText(s, { exact: true }).first()
  const button = (s: string) => page.getByRole('button', { name: s, exact: true }).first()
  const nav = (s: string) => page.locator('nav').getByRole('button', { name: s, exact: true })
  const click = async (el: string | Locator) => {
    const control = typeof el === 'string' ? txt(el) : el
    await control.scrollIntoViewIfNeeded()
    if (!preview) {
      await control.hover()
      await control.evaluate((e) =>
        e.animate(
          [
            { outline: '3px solid #ab7026', outlineOffset: '4px' },
            { outline: '3px solid transparent', outlineOffset: '8px' },
          ],
          850,
        ),
      )
      await page.waitForTimeout(enterprise ? 280 : 420)
    }
    await control.click()
  }
  const approve = async (s: string) => {
    await click(page.locator('.wf-drawer').getByRole('button', { name: s, exact: true }))
    await expect(page.locator('.wf-drawer')).toHaveCount(0)
  }
  const account = async (s: string) => {
    if (enterprise) {
      await click(button('空间与账号'))
      await click(page.locator('.ep-demo-roles button').filter({ hasText: s }))
      await expect(page.locator('.ep-demo-roles')).toHaveCount(0)
      return
    }
    await click(button('账号菜单'))
    await click('切换账号 / 退出')
    await click(page.locator('.accountSelect'))
    await click(page.locator('.ant-select-item-option').filter({ hasText: s }))
    await click('进入我的工作台')
  }
  let chapter = '01     周五跟进'
  const say = async (caption: string, seconds = 6) => {
    cues.push({ t: Date.now() - t0, caption, chapter })
    console.log(chapter, caption)
    await page.waitForTimeout(preview ? 180 : seconds * 1000)
  }
  try {
    await page.goto('/')
    if (enterprise) {
      await expect(txt('游客体验')).toBeVisible()
      await say('EstatePilot   v0.2.0    多企业模拟试点  /  虚构客户与房源  /  固定样例回放', 5)
      await click('游客体验')
      await click(button('空间与账号'))
      await say('每个访客进入独立空间。这里切换模拟角色，不会影响其他人的档案和日程。', 6)
      await click(button('模型中心'))
      await say('平台管理模型和总预算，企业按任务分配。当前没有接入真实 API，体验使用固定回放。', 6)
      await click(nav('工作台'))
    } else {
      await expect(txt('进入我的工作台')).toBeVisible()
      await say('EstatePilot   v0.1.0     本机实操  /  虚构客户与房源  /  固定样例回放', 5)
      await click('进入我的工作台')
    }
    await expect(txt('创建周五提醒')).toBeVisible()
    await say('林女士说周末可能有空，周五才能确定。今天先跟进，能直接预约吗？', 7)
    await click('创建周五提醒')
    await expect(page.getByLabel('提醒事项')).toHaveValue('确认周末看房时间')
    await say('上午 9:20，周宁决定十分钟后联系她。先核对提醒内容和到期时间。')
    await click('核对跟进提醒')
    await say('确认只会创建一条站内提醒。客户还没有答应具体时段。', 5)
    await approve('确认创建提醒')
    await say('日程里多了一条待办。发件和预约分别需要新的确认。', 5)
    await click(nav('客户档案'))
    await click(page.locator('.clientGrid.row').filter({ hasText: 'C-024' }))
    chapter = '02     核对需求'
    await say('初次咨询说“三千左右”，档案记为目标月租。猫是否随住还要问清。', 6)
    await click('核对需求')
    await say('客户补充了户型、宠物和租金限制。选用内置对话回放这次核对。', 5)
    await click('生成核对草稿')
    await expect(txt('采纳例外')).toBeVisible()
    await say('只看两居、猫随住、上限 3,200 元。三项已选，预算例外仍待审核。', 7)
    await click('确认保存 3 项修改')
    await say('复核表里没有 3,500 元。周宁发现漏掉了有条件的放宽，返回修改。')
    await click('返回修改')
    await say('回到高亮原话，只有步行到云港中心不超过 15 分钟，例外才成立。', 6)
    await click('采纳例外')
    await click('确认保存 4 项修改')
    await say('四项逐一核对，通常上限和例外条件一起写入档案。', 5)
    await click('确认写入档案')
    await expect(page.locator('.heading')).toContainText('档案 v3')
    await say('档案已更新为 v3。步行限制只影响预算，日常通勤方式仍然未知。', 6)
    await click('核对需求')
    await click('生成核对草稿')
    await say('另一次回复确认，工作地点是云港中心，平时坐地铁。', 5)
    await click('确认保存 2 项修改')
    await click('确认写入档案')
    await expect(page.locator('.heading')).toContainText('档案 v4')
    chapter = '03     筛选房源'
    await click('匹配房源')
    await expect(txt('92.67')).toBeVisible()
    await say('300 套房源中，2 套符合，1 套待核实，297 套排除。先筛硬条件，再按偏好打分。', 7)
    await click('松石公寓')
    await say('松石公寓月租 3,400 元。缺少步行时间证据，即使靠近地铁也不能推荐。', 7)
    await click(page.locator('.ant-drawer-close'))
    for (const code of ['B-107', 'A-032'])
      await click(page.locator('.matchRow').filter({ hasText: code }).getByRole('checkbox'))
    await click('对比 2 套')
    await say('澜庭里离地铁更近，栖桐苑正好达到目标价。两套都允许携猫入住。', 7)
    await click(page.locator('.ant-modal-close'))
    await click('加入推荐清单')
    await expect(txt('移出清单')).toBeVisible()
    await say('先把澜庭里放进推荐清单。加入清单不会联系客户。', 5)
    await click('查看档案')
    await click('预约带看')
    chapter = '04     预约审核'
    await page.getByLabel('符合条件的房源').selectOption('B-107')
    await page.getByLabel('客户确认依据').fill('澜庭里 10:00 可能有空，还没确认')
    await click('审核预约')
    await expect(page.getByRole('alert')).toContainText('请填入客户已明确同意')
    await say('“可能有空”被拦下了。即使房源合适，也不能代替客户确认时间。', 6)
    await page.getByLabel('客户确认依据').fill('客户确认明天 10:00 看澜庭里')
    await click('审核预约')
    await say('模拟客户补充了明确回复。核对客户、房源、开始时间与经办人。', 5)
    await approve('确认模拟预约')
    await expect(page.locator('.wf-cal-item')).toContainText('已预约')
    await say('日程已登记周六 10:00 看澜庭里。预约只在演示库内生效。', 5)
    await click(button('运行模式和演示时间'))
    await page.locator('.ant-modal input[type=datetime-local]').fill('2026-12-26T12:00')
    await say('把门店演示时间推进到周六中午，查看带看后的工作。', 4)
    await click('确认推进时间')
    await expect(txt('演示时间已更新')).toBeVisible()
    chapter = '05     带看交接'
    await click(page.locator('.wf-page').getByRole('button', { name: '带看记录', exact: true }))
    await click('填入示例')
    await say('一次带看涉及两套房。把客户的口头反馈按房源拆开核对。', 5)
    await click('整理逐套反馈')
    await expect(page.getByLabel('客户反馈')).toHaveValue('临街太吵')
    await click('不考虑')
    await say('栖桐苑临街，客户不考虑。这个判断只属于这一套。', 5)
    await click(page.locator('.wf-tabs button', { hasText: 'B-107' }))
    await click('感兴趣')
    await say('客户对澜庭里感兴趣，还要问押金。保留这条具体的跟进事项。', 5)
    await click('逐套核对')
    await say('一场带看，两条反馈。核对房源编号后再保存。', 4)
    await approve('确认保存 2 套反馈')
    await click(page.locator('.wf-page').getByRole('button', { name: '团队交接', exact: true }))
    await click('根据档案整理')
    await say('周宁将客户交给许然。检查交接摘要和未完成任务，等待对方接收。', 6)
    await click('核对交接申请')
    await approve('确认发起交接')
    await account('许然')
    await click(nav('团队交接'))
    await expect(txt('核对接收')).toBeVisible()
    await say('切换到接收方许然。申请发出后、确认接收前，责任仍属于周宁。', 6)
    await click('核对接收')
    await approve('确认接收')
    await say('许然接收成功。未完成任务随客户转移，历史带看仍由周宁经办。', 5)
    chapter = '06     门店复盘'
    await account('沈知远')
    await expect(page.locator('.wf-chart svg')).toBeVisible()
    await say('店经理按统计时点查看逾期、跟进和带看。这里展示的是模拟门店数据。', 6)
    await click(nav('AI 效果'))
    await expect(page.locator('.wf-eval tbody')).toContainText('待测')
    await say('回放验证了审核和执行流程。模型准确率、真人修改率与节时效果仍待独立实测。', 7)
  } finally {
    if (preview) await page.screenshot({ path: path.join(dir, 'overview.png') })
    await ctx.close()
  }
  if (preview) return
  await page.video()!.saveAs(path.join(dir, 'walkthrough.webm'))
  const time = (n: number) => asTime(n)
  const styles =
    '[Script Info]\nScriptType: v4.00+\nPlayResX: 1440\nPlayResY: 1018\n[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\nStyle: Title,Microsoft YaHei,23,&H00B6D9E9,&HFFFFFF,&H000000,&H000000,1,0,0,0,100,100,0,0,1,0,0,1,42,0,38,1\nStyle: Text,Microsoft YaHei,26,&H00F6F9FA,&HFFFFFF,&H000000,&H000000,0,0,0,0,100,100,0,0,1,0,0,1,255,10,37,1\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
  const track = cues
    .map((v, i) =>
      ['Title', 'Text']
        .map(
          (label, j) =>
            'Dialogue: 0,' +
            time(!i ? 0 : v.t) +
            ',' +
            time(cues[i + 1]?.t ?? Date.now() - t0 + 5000) +
            ',' +
            label +
            ',,0,0,0,,' +
            (j ? v.caption : v.chapter),
        )
        .join('\n'),
    )
    .join('\n')
  writeFileSync(path.join(dir, 'titles.ass'), styles + track)
  mkdirSync(path.resolve('../demo'), { recursive: true })
  execFileSync(
    'ffmpeg',
    [
      '-loglevel',
      'error',
      '-n',
      '-i',
      'walkthrough.webm',
      '-vf',
      'pad=1440:1018:0:0:color=0x10372f,ass=titles.ass',
      '-pix_fmt',
      'yuv420p',
      '-c:v',
      'libx264',
      '-preset',
      'veryfast',
      '-crf',
      '19',
      '-movflags',
      '+faststart',
      path.resolve(enterprise ? '../demo/EstatePilot-0.2.0.mp4' : '../demo/EstatePilot-0.1.0.mp4'),
    ],
    { cwd: dir },
  )
})

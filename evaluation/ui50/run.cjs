const { chromium } = require('../../web/node_modules/playwright'),
  fs = require('node:fs'),
  path = require('node:path')
const role = process.argv[2],
  idx = 'ABCDE'.indexOf(role)
if (idx < 0 || role.length !== 1) throw Error('role')
const output = path.resolve(process.argv[5])
const config = JSON.parse(fs.readFileSync(path.join(output, 'config.json'), 'utf8'))
const origin = 'http://127.0.0.1:' + (config.firstPort + idx),
  flow = require('./' + role + '.cjs')
async function run(browser, i) {
  const id = role + String(i).padStart(2, '0'),
    base = path.join(output, id)
  let attempt = 1
  while (fs.existsSync(base + '-' + attempt)) attempt++
  const dir = base + '-' + attempt
  fs.mkdirSync(dir)
  const viewport =
    role === 'C'
      ? { width: [390, 360, 375, 390, 412, 430, 393, 414, 384, 400][i - 1], height: 844 }
      : { width: i === 1 ? 1440 : [1440, 1280, 1536][i % 3], height: 960 }
  const page = await browser.newPage({ viewport })
  page.setDefaultTimeout(10000)
  const rec = (x) =>
    fs.appendFileSync(path.join(dir, 'events.jsonl'), JSON.stringify({ ts: Date.now(), ...x }) + '\n')
  await page.route('**/*', (route) => {
    let u = new URL(route.request().url())
    return u.origin === origin && !/models\/(run|connection)/.test(u.pathname)
      ? route.continue()
      : route.abort()
  })
  page.on('response', (r) => {
    let p = new URL(r.url()).pathname
    if (p.startsWith('/api/') && (r.request().method() !== 'GET' || r.status() >= 400))
      rec({ method: r.request().method(), path: p.replace(/\/OP-[^/]+/, '/OP'), status: r.status() })
  })
  page.on('pageerror', (e) => rec({ error: e.message.slice(0, 140) }))
  const bt = (s) => page.getByRole('button', { name: s, exact: typeof s === 'string' }).first(),
    txt = (s) => page.getByText(s, { exact: true }).first()
  const shot = async (label) =>
    page.screenshot({ path: path.join(dir, label + '.png'), fullPage: true, timeout: 10000 })
  const step = async (label, fn) => {
    let t = Date.now()
    try {
      let v = await fn()
      await page.waitForTimeout(350)
      rec({ label, ms: Date.now() - t, ok: true })
      return v
    } catch (e) {
      rec({ label, ok: false, ms: Date.now() - t })
      throw e
    }
  }
  try {
    await page.goto(origin)
    await bt('游客体验').click()
    await txt('优先任务').waitFor({ timeout: 15000 })
    rec({ id, stage: 'ready', viewport, version: browser.version() })
    const res = await flow({ i, page, bt, txt, shot, step })
    rec({ stage: 'end', ok: true, finalViewport: page.viewportSize(), ...res })
    console.log(id, res.issues.length)
    return true
  } catch (e) {
    const error = e.message.slice(0, 480)
    rec({ stage: 'end', ok: false, error })
    console.error(id, error)
    await shot('failure').catch(() => {})
    fs.writeFileSync(
      path.join(dir, 'debug.txt'),
      await page
        .locator('body')
        .innerText()
        .catch(() => ''),
    )
    return false
  } finally {
    await page.close()
  }
}
;(async () => {
  const b = await chromium.launch({ channel: 'msedge' })
  try {
    for (let i = +process.argv[3]; i <= +(process.argv[4] || process.argv[3]); i++) {
      if (i < 1 || i > 10) throw Error('range')
      if (!(await run(b, i))) process.exitCode = 1
    }
  } finally {
    await b.close()
  }
})()

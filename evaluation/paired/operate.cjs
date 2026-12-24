// Local, already-imported synthetic cases only. This script cannot start a model run.
const fs = require('node:fs')
const path = require('node:path')
const { performance } = require('node:perf_hooks')
const assert = require('node:assert/strict')
const { chromium } = require('../../web/node_modules/playwright')
const root = path.resolve(__dirname, '../../.local/next')
const dir = path.join(root, 'pairs')
const origin = 'http://127.0.0.1:8090'
const api = origin + '/api/v1'
const labels = {
  rooms: '目标户型',
  max_rent: '月租上限',
  target: '目标月租',
  area: '意向区域',
  move_in: '入住时间',
  viewing: '看房意向',
  cat: '宠物随住',
  cat_count: '养猫数量',
  metro: '地铁偏好',
  exception: '预算例外',
  commute: '通勤偏好',
  destination: '通勤地点',
  transport: '交通方式',
}
const blank = {
  rooms: null,
  rooms_required: false,
  max_rent: null,
  target: null,
  area: '',
  move_in: '',
  viewing: '',
  cat: null,
  cat_count: null,
  metro: false,
  exception: null,
  commute: null,
  transport: '',
  destination: '',
}
const lines = (f) =>
  fs
    .readFileSync(f, 'utf8')
    .replace(/^\uFEFF/, '')
    .trim()
    .split(/\r?\n/)
    .filter(Boolean)
    .map(JSON.parse)
const append = (file, obj) => fs.appendFileSync(path.join(dir, file), JSON.stringify(obj) + '\n')
const cases = lines(path.join(root, 'pairs-cases.jsonl'))
const schedule = cases.flatMap((s, i) =>
  (i % 2 ? ['live', 'manual'] : ['manual', 'live']).map((arm) => ({ ...s, arm })),
)
const wanted = (s) => Object.keys(s.expected).filter((k) => k !== 'rooms_required')
const nickname = (s) => (s.arm === 'manual' ? '手录' : '复核') + s.id
const fieldText = (k, p) => {
  if (k === 'rooms')
    return (
      (p.rooms_required ? '只接受' : '') + ' 一两三'[p.rooms] + '居' + (p.rooms_required ? '' : '优先')
    )
  if (k === 'target' || k === 'max_rent')
    return (k === 'target' ? '约 ' : '') + p[k].toLocaleString('zh-CN') + ' 元/月'
  return p[k]
}
function verifySources() {
  assert.equal(cases.length, 50)
  assert.equal(new Set(cases.map((s) => s.text)).size, 50)
  for (const [i, s] of cases.entries()) {
    const p = s.expected
    assert.equal(s.id, 'P' + String(i + 1).padStart(2, '0'))
    assert.equal(s.task, 'requirements')
    assert.equal(p.rooms_required, s.text.includes('只接受'))
    assert.ok([1, 2, 3].includes(p.rooms) && s.text.includes(' 一两三'[p.rooms] + '居'))
    assert.ok(Number.isInteger(p.max_rent) && p.max_rent > 0)
    assert.ok(!p.target || p.target < p.max_rent)
    assert.equal(wanted(s).length, 3)
    for (const k of wanted(s)) {
      assert.ok(['rooms', 'max_rent', 'target', 'area', 'move_in', 'viewing'].includes(k))
      if (k !== 'rooms') assert.ok(s.text.includes(String(p[k])))
    }
  }
}
function inputs() {
  const data = lines(path.join(dir, 'imports.jsonl'))
  assert.equal(data.length, cases.length)
  assert.equal(new Set(data.map((x) => x.draft_id)).size, cases.length)
  const rows = new Map(data.map((x) => [x.id, x]))
  for (const s of cases) {
    const r = rows.get(s.id)
    assert.ok(r && /^DL-[a-f0-9]+$/i.test(r.draft_id))
    assert.ok(Number.isFinite(r.wall_ms) && r.wall_ms > 0)
    assert.ok(Number.isFinite(r.transfer_ms) && r.transfer_ms >= 0)
  }
  return rows
}
function loginData() {
  const fd = fs.openSync(path.join(dir, 'private-session.jsonl'), 'r')
  const data = [],
    ch = Buffer.alloc(1)
  try {
    while (data.length < 8192 && fs.readSync(fd, ch, 0, 1) && ch[0] !== 10) data.push(ch[0])
    const { username, password, workspace } = JSON.parse(
      Buffer.from(data)
        .toString()
        .replace(/^\uFEFF/, ''),
    )
    assert.ok(username && password && workspace)
    return { username, password, workspace }
  } finally {
    fs.closeSync(fd)
  }
}
function compare(gold, profile) {
  const different = Object.keys(gold).filter((k) => profile[k] !== gold[k])
  const extra = Object.keys(profile).filter((k) => !(k in gold) && profile[k] !== blank[k])
  return { different, extra, exact: !different.length && !extra.length }
}
const same = (a, b) => require('node:util').isDeepStrictEqual(a, b)
const now = () => Math.round(performance.now())
let phase = 'setup'
let current = null
let blocked = 0
let pageErrors = 0
let httpErrors = 0
async function guard(route) {
  const req = route.request(),
    u = new URL(req.url())
  const p = u.pathname,
    method = req.method()
  if (u.origin === origin) {
    if (['GET', 'HEAD'].includes(method) && !/\/models\/(run|connection)/.test(p)) return route.continue()
    if (method === 'POST') {
      if (/^\/api\/v1\/portal\/(login|logout)$/.test(p)) return route.continue()
      if (current) {
        const { s } = current
        if (p === '/api/v1/drafts' && s.arm === 'manual' && !current.newDraft) {
          const b = req.postDataJSON()
          if (b.mode === 'manual' && !b.customer_id && b.text === s.text) {
            current.newDraft = true
            return route.continue()
          }
        }
        if (p === '/api/v1/actions/preview' && current.draft && !current.preview) {
          const b = req.postDataJSON(),
            q = b.payload
          if (
            b.action === 'profile.save' &&
            !b.customer_id &&
            q?.text === s.text &&
            q.name === nickname(s) &&
            q.draft_id === current.draft &&
            same(q.profile, { ...blank, ...s.expected })
          ) {
            current.preview = true
            return route.continue()
          }
        }
        if (current.confirm && p === '/api/v1/actions/' + current.confirm + '/confirm') {
          current.confirm = null
          return route.continue()
        }
      }
    }
  }
  blocked++
  return route.abort()
}
async function fields(page) {
  return page
    .locator('.fieldRow:not(.captions)')
    .evaluateAll((rows) =>
      Object.fromEntries(
        rows.map((row) => [
          row.querySelector('b').innerText.trim(),
          {
            val: row.querySelector('.fieldVal').innerText.trim(),
            selected: row.querySelector('input').checked,
          },
        ]),
      ),
    )
}
async function facts(page, scope) {
  return page
    .locator(scope + ' .facts > div')
    .evaluateAll((rows) =>
      Object.fromEntries(
        rows.map((row) => [
          row.querySelector('dt').innerText.trim(),
          row.querySelector('dd').innerText.trim(),
        ]),
      ),
    )
}
const button = (page, name) => page.getByRole('button', { name, exact: typeof name === 'string' }).first()
const response = (page, p) =>
  page
    .waitForResponse((r) => r.url() === api + p)
    .then(async (r) => {
      assert.ok(r.ok())
      return r.json()
    })
async function observe(page, p, operation) {
  const [r] = await Promise.all([response(page, p), operation()])
  return r
}
async function login(page) {
  const { username, password, workspace } = loginData()
  await page.goto(origin)
  await page.locator('#ep-username').fill(username)
  await page.locator('#ep-password').fill(password)
  const [portal, drafts, customers] = await Promise.all([
    response(page, '/portal'),
    response(page, '/drafts'),
    response(page, '/customers'),
    page.locator('button[type=submit]').click(),
  ])
  assert.ok(
    portal.enabled &&
      !portal.platform &&
      portal.principal === username.toLowerCase() &&
      portal.active === workspace &&
      portal.spaces.some((v) => v.id === workspace && v.kind === 'trial'),
  )
  await page.getByRole('heading', { name: '优先任务', exact: true }).waitFor()
  return { drafts, customers }
}
async function runRound(page, s, imported) {
  current = { s }
  const actions = [],
    edits = [],
    live = s.arm === 'live'
  const gold = s.expected,
    keys = wanted(s),
    name = nickname(s)
  const nick = page.getByPlaceholder('输入虚构称呼，例如叶女士')
  const bt = (name) => button(page, name)
  async function click(loc, tag) {
    phase = tag
    await loc.click()
    actions.push('click:' + tag)
  }
  async function fill(loc, val, tag) {
    phase = tag
    await loc.fill(String(val))
    actions.push('fill:' + tag)
  }
  const t0 = now()
  let draft
  if (live) {
    await click(page.locator('.stats button').filter({ hasText: '待审核草稿' }), 'queue')
    await click(page.locator('button.taskGrid.row').filter({ hasText: s.text }), 'choose')
    draft = await observe(page, '/drafts/' + imported.draft_id, () => click(bt('继续审核'), 'open'))
    assert.equal(draft.id, imported.draft_id)
    await fill(nick, name, 'name')
  } else {
    await click(bt('新建客户需求'), 'new')
    await fill(nick, name, 'name')
    await fill(page.getByPlaceholder('输入或粘贴模拟对话，可直接使用手工表单'), s.text, 'source')
    draft = await observe(page, '/drafts', () => click(bt('手工录入'), 'manual'))
  }
  phase = 'check-draft'
  assert.ok(
    draft.mode === s.arm && draft.status === 'open' && draft.text === s.text && !draft.customer_id,
  )
  current.draft = draft.id
  await bt('修改目标户型').waitFor()
  const t1 = now()
  assert.equal((await page.locator('.source .history article p').last().innerText()).trim(), s.text)
  assert.equal(await nick.inputValue(), name)
  const start = await fields(page)
  assert.equal(Object.keys(start).length, Object.keys(labels).length)
  const selected = Object.keys(labels).filter((k) => start[labels[k]].selected)
  for (const k of selected.filter((k) => !keys.includes(k))) {
    await click(page.getByLabel('选入' + labels[k], { exact: true }), 'remove-' + k)
    edits.push('remove:' + k)
  }
  for (const k of keys) {
    const label = labels[k],
      initial = start[label]
    if (initial.val === fieldText(k, gold)) {
      if (!initial.selected) {
        await click(page.getByLabel('选入' + label, { exact: true }), 'select-' + k)
        edits.push('select:' + k)
      }
      continue
    }
    await click(bt('修改' + label), 'edit-' + k)
    const editor = page.locator('.fieldEditor')
    const input = editor.getByLabel(label, { exact: true })
    if ((await input.inputValue()) !== String(gold[k])) await fill(input, gold[k], k)
    if (k === 'rooms') {
      const hard = editor.getByLabel('只接受该户型')
      if ((await hard.isChecked()) !== gold.rooms_required) await click(hard, 'rooms-required')
    }
    await click(bt('应用到草稿'), 'apply-' + k)
    await editor.waitFor({ state: 'hidden' })
    edits.push((draft.profile[k] == null || draft.profile[k] === '' ? 'add:' : 'change:') + k)
  }
  phase = 'check-selected'
  const corrected = await fields(page)
  for (const [key, label] of Object.entries(labels)) {
    assert.equal(corrected[label].selected, keys.includes(key))
    if (keys.includes(key)) assert.equal(corrected[label].val, fieldText(key, gold))
  }
  const t2 = now()
  const preview = await observe(page, '/actions/preview', () =>
    click(bt(/确认保存\s*3\s*项修改/), 'preview'),
  )
  phase = 'check-preview'
  await page.getByText('保存前复核', { exact: true }).waitFor()
  await page.locator('.ant-drawer h2').filter({ hasText: name }).waitFor()
  const intended = Object.fromEntries(keys.map((k) => [labels[k], fieldText(k, gold)]))
  assert.deepEqual(await facts(page, '.ant-drawer'), intended)
  current.confirm = preview.action_id
  const [receipt, customers] = await Promise.all([
    response(page, '/actions/' + preview.action_id + '/confirm'),
    response(page, '/customers'),
    click(bt('确认写入档案'), 'confirm'),
  ])
  phase = 'check-save'
  assert.ok(
    receipt.state === 'succeeded' &&
      receipt.action === 'profile.save' &&
      receipt.action_id === preview.action_id,
  )
  await page.getByRole('heading', { name: '当前需求', exact: true }).waitFor()
  const t3 = now()
  const stored = customers.find((x) => x.id === receipt.customer_id)
  assert.ok(stored && stored.name === name && stored.version === 1 && stored.history.length === 1)
  assert.ok(stored.history[0].action_id === preview.action_id && stored.history[0].text.includes(s.text))
  assert.equal((await page.locator('.heading h1 small').innerText()).trim(), stored.id)
  const visible = await facts(page, '.clientLayout')
  const uiDifferent = keys.filter((k) => visible[labels[k]] !== intended[labels[k]])
  const first = compare(gold, draft.profile),
    final = compare(gold, stored.profile)
  const modelMs = live ? imported.wall_ms : 0,
    transferMs = live ? imported.transfer_ms : 0
  const log = {
    id: s.id,
    arm: s.arm,
    entry_ms: t1 - t0,
    review_ms: t2 - t1,
    save_ms: t3 - t2,
    ui_ms: t3 - t0,
    wall_ms: modelMs,
    transfer_ms: transferMs,
    total_ms: t3 - t0 + modelMs + transferMs,
    actions,
    edits,
    steps: actions.length,
    selected,
    initial: draft.profile,
    stored: stored.profile,
    unverified: draft.unverified ?? [],
    uiDifferent,
    first,
    final,
    origin_ms: draft.origin?.elapsed_ms ?? null,
    confirmed: 1,
  }
  append('rounds.jsonl', log)
  console.log(
    s.id,
    s.arm,
    'ms',
    log.ui_ms,
    'steps',
    log.steps,
    'edits',
    edits.length,
    'saved',
    final.exact,
  )
  current = null
  assert.ok(final.exact && !uiDifferent.length)
  assert.ok(!blocked && !pageErrors && !httpErrors)
}

function audit(done, drafts, customers, imports) {
  assert.ok(done.length <= schedule.length)
  assert.equal(customers.filter((c) => schedule.some((s) => nickname(s) === c.name)).length, done.length)
  for (const [i, s] of schedule.entries()) {
    if (i < done.length) {
      const r = done[i]
      assert.ok(r.arm === s.arm && r.id === s.id && r.final.exact && r.confirmed === 1)
      const saved = customers.filter((c) => c.name === nickname(s))
      assert.ok(
        saved.length === 1 &&
          same(saved[0].profile, r.stored) &&
          saved[0].history[0].text.includes(s.text),
      )
    } else if (s.arm === 'live') {
      const row = drafts.find((d) => d.id === imports.get(s.id).draft_id)
      assert.ok(row?.mode === 'live' && row.status === 'open' && !row.customer_id && row.text === s.text)
    }
  }
  assert.equal(drafts.length, schedule.slice(done.length).filter((s) => s.arm === 'live').length)
}
async function main() {
  verifySources()
  const mode = process.argv[2]
  if (mode === '--check') return console.log('Validated', cases.length, 'synthetic samples')
  assert.equal(mode, '--run')
  const imports = inputs()
  const out = path.join(dir, 'rounds.jsonl')
  const done = fs.existsSync(out) ? lines(out) : []
  const browser = await chromium.launch({ channel: 'msedge' })
  const viewport = { width: 1440, height: 960 }
  try {
    const page = await browser.newPage({ viewport, serviceWorkers: 'block' })
    page.setDefaultTimeout(15000)
    await page.route('**/*', guard)
    page.on('pageerror', () => pageErrors++)
    page.on('response', (r) => {
      if (r.url().startsWith(api) && r.status() >= 400) httpErrors++
    })
    phase = 'login'
    const initial = await login(page)
    phase = 'validate-existing'
    audit(done, initial.drafts, initial.customers, imports)
    append('audit.jsonl', {
      time: new Date().toISOString(),
      stage: 'start',
      saved: done.length,
      remaining: initial.drafts.length,
      viewport,
      edge: browser.version(),
      node: process.version,
    })
    for (const [i, s] of schedule.entries()) {
      if (i < done.length) continue
      await runRound(page, s, imports.get(s.id))
      phase = 'return'
      const [drafts, customers] = await Promise.all([
        response(page, '/drafts'),
        response(page, '/customers'),
        button(page, '工作台').click(),
      ])
      await page.getByRole('heading', { name: '优先任务', exact: true }).waitFor()
      if (i === schedule.length - 1) {
        phase = 'read-back'
        audit(lines(out), drafts, customers, imports)
        append('audit.jsonl', {
          time: new Date().toISOString(),
          stage: 'verified',
          saved: schedule.length,
          remaining: drafts.length,
          blocked,
          pageErrors,
          httpErrors,
        })
      }
    }
    phase = 'logout'
    await button(page, '账号菜单').click()
    await page.getByText('切换账号 / 退出', { exact: true }).click()
    await page.locator('#ep-username').waitFor()
    assert.ok(!blocked && !pageErrors && !httpErrors)
    console.log('Read back', schedule.length, 'saved profiles. Signed out.')
  } finally {
    await browser.close()
  }
}

main().catch((e) => {
  const failure = {
    stage: 'stopped',
    time: new Date().toISOString(),
    phase,
    id: current?.s.id,
    arm: current?.s.arm,
    error: e.name,
    line: e.stack?.match(/operate\.cjs:(\d+):\d+/)?.[1],
    blocked,
    httpErrors,
    pageErrors,
  }
  if (process.argv[2] === '--run' && fs.existsSync(dir)) append('audit.jsonl', failure)
  console.error(failure)
  process.exitCode = 1
})

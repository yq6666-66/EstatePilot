'use strict'

// This page is intentionally stateless outside the current browser tab.
const $ = (selector) => document.querySelector(selector)
const content = $('#content')
const dialog = $('#review')
const titles = ['需求核对', '房源对比', '跟进预约']
const defaults = () => ({
  target: 3000,
  limit: 3200,
  exception: true,
  near: true,
  commute: 40,
})
let saved = null
let draft = defaults()
let chosen = null
let reminder = ''
let replied = false
let booked = false
let onConfirm
const yuan = (value) => value.toLocaleString('zh-CN')
const date = '2026 年 12 月 26 日 · 周六'

function review(title, body, button, fn) {
  $('#review-title').textContent = title
  $('#review-content').innerHTML = body
  $('#confirm').textContent = button
  onConfirm = fn
  dialog.showModal()
  $('#cancel').focus()
}
$('#cancel').onclick = () => dialog.close()
$('#confirm').onclick = () => {
  if (!dialog.open || !onConfirm) return
  const complete = onConfirm
  onConfirm = null
  dialog.close()
  complete()
}

function show(step, focus = true) {
  if ((step === 2 && !saved) || (step === 3 && !chosen)) return
  document.querySelectorAll('nav button').forEach((button) => {
    const i = Number(button.dataset.step)
    button.disabled = (i === 2 && !saved) || (i === 3 && !chosen)
    if (step === i) button.setAttribute('aria-current', 'step')
    else button.removeAttribute('aria-current')
  })
  document.querySelector('#title').textContent = titles[step - 1]
  ;[requirements, compare, schedule][step - 1]()
  if (focus) {
    window.scrollTo(0, 0)
    $('h1').focus({ preventScroll: true })
  }
}
document.querySelectorAll('nav button').forEach((button) => {
  button.onclick = () => show(Number(button.dataset.step))
})
$('#reset').onclick = () =>
  review('重新体验本案例？', '本次核对、提醒和模拟预约都将清空。', '确认重置', () => {
    saved = chosen = null
    draft = defaults()
    reminder = ''
    booked = replied = false
    show(1)
  })

function bubble(n, time, message) {
  return `<article id="quote-${n}"><div class="record">
    <span class="index">0${n}</span><strong>林女士</strong><time>${time}</time>
  </div><p>${message}</p></article>`
}
function evidence(n) {
  return `<button class="ref" type="button" data-ref="${n}" aria-label="查看原话 0${n}">0${n}</button>`
}
function requirements() {
  $('#subtitle').textContent = '2026 年 12 月 24 日 · 周四　 /　核对三条原话，确认后再筛选房源'
  const [first, update, metro] = example.dialogue
  content.innerHTML = `<div class="split">
    <section class="notes">
      <div class="caption"><h2>沟通原文</h2><small>3 条记录</small></div>
      ${bubble(1, '12.23　16:20', first)}
      ${bubble(2, '12.24　09:12', update.replace('步行到', '<mark>步行到') + '</mark>')}
      ${bubble(3, '12.24　09:15', metro)}
    </section>
    <form id="fields" class="paper">
      <div class="caption"><h2>需求核对</h2><small>固定样例回放</small></div>
      <fieldset ${booked ? 'disabled' : ''}>
        <div class="field labels"><span>字段</span><span>本次采用</span><span>原话</span></div>
        <div class="field"><b>硬性条件</b><strong>只看两居，允许养猫</strong>${evidence(2)}</div>
        <div class="field"><label for="limit">月租上限</label>
          <span><select id="limit"><option value="3200">3,200 元</option><option value="3000">3,000 元</option></select> / 月</span>
          ${evidence(2)}</div>
        <div class="exception">
          <div class="field"><b>预算例外</b><label><input type="checkbox" id="exception">采纳步行条件</label>${evidence(2)}</div>
          <div class="figures">
            <div><small>通常上限</small><strong id="normal"></strong></div>
            <div><small>满足条件时</small><strong id="special"></strong></div>
            <div><small>适用条件</small><b>步行到云港中心<br>≤ 15 分钟</b></div>
          </div>
        </div>
        <div class="field"><label for="target">目标月租</label>
          <span><input id="target" type="number" inputmode="numeric" min="1" max="3200" required> 元 / 月</span>${evidence(1)}</div>
        <div class="field"><label for="commute">通勤偏好</label>
          <span>地铁 ≤ <input type="number" id="commute" min="1" max="120" inputmode="numeric" required> 分钟</span><span class="sources">${evidence(1)}${evidence(3)}</span></div>
        <div class="field"><b>位置偏好</b><label><input type="checkbox" id="near">优先靠近地铁站</label>${evidence(1)}</div>
      </fieldset>
    </form>
  </div>
  <div class="next"><p>${booked ? '已有模拟预约。重新体验可修改需求。' : '周末看房待定。保存档案不会创建预约。'}</p>
  <button class="primary" id="advance" type="submit" form="fields">${booked ? '查看房源对比' : '确认需求，查看房源'}　→</button></div>`
  const fields = $('#fields')
  for (const key of Object.keys(draft)) {
    const input = $('#' + key)
    if (typeof draft[key] === 'boolean') input.checked = draft[key]
    else input.value = draft[key]
  }
  const updateBudget = () => {
    $('#normal').textContent = yuan(Number($('#limit').value))
    $('#special').textContent = $('#exception').checked ? '3,500' : '不放宽'
    $('#target').max = $('#limit').value
  }
  updateBudget()
  fields.oninput = updateBudget
  fields.querySelectorAll('.ref').forEach((button) => {
    button.onclick = () => {
      const quote = $('#quote-' + button.dataset.ref)
      document.querySelectorAll('article').forEach((q) => q.classList.toggle('lit', q === quote))
      quote.scrollIntoView({ block: 'nearest' })
    }
  })
  fields.onsubmit = (event) => {
    event.preventDefault()
    if (booked) return show(2)
    const candidate = {}
    for (const key of Object.keys(draft)) {
      const input = $('#' + key)
      candidate[key] = input.type === 'checkbox' ? input.checked : Number(input.value)
    }
    const changed = saved && JSON.stringify(candidate) !== JSON.stringify(saved)
    const action =
      changed && chosen ? '重新核对会清空已选房源及跟进进度。' : '只保存本地样例。周末时段仍待确认。'
    review(
      '核对林女士的需求',
      `<p>两居 · 允许养猫 · ${candidate.near ? '优先近地铁' : '不按距站远近排序'}</p>
      <p>目标 ${yuan(candidate.target)} 元，通常上限 ${yuan(candidate.limit)} 元。${candidate.exception ? '只有步行到云港中心不超过 15 分钟，才放宽至 3,500 元。' : '本次不采纳预算例外。'}</p>
      <p>地铁通勤希望不超过 ${candidate.commute} 分钟。</p><small>${action}</small>`,
      '确认保存',
      () => {
        draft = saved = candidate
        if (changed) {
          chosen = null
          reminder = ''
          replied = false
        }
        show(2)
      },
    )
  }
}

// rent-v1: same hard checks and normalization as api/app/domain/matching.py,
// scoped to the four fixed two-bedroom listings and the Yun Gang Centre route.
function evaluate(home, p) {
  let reason = '',
    group = '符合条件'
  if (!home.cat) {
    group = '已排除'
    reason = '房东明确禁猫'
  } else if (home.rent > p.limit) {
    if (!p.exception || home.rent > 3500) {
      group = '已排除'
      reason = '超过月租上限'
    } else if (home.walk === null) {
      group = '待核实'
      reason = '缺步行时间'
    } else if (home.walk > 15) {
      group = '已排除'
      reason = '步行超过 15 分钟'
    }
  }
  const weights = p.near ? [30, 25, 20] : [30, 25, 0]
  const total = weights.reduce((a, b) => a + b)
  const points = [
    Math.max(0, 1 - Math.max(0, home.rent - p.target) / p.target),
    Math.min(1, p.commute / home.commute),
    1000 / (1000 + home.metro_m),
  ].map((v, i) => (v * weights[i] * 100) / total)
  const score = reason ? null : points.reduce((a, b) => a + b)
  return { ...home, group, reason, points, score }
}
function compare() {
  $('#subtitle').textContent =
    `两居 · 可养猫　 /　通常上限 ${yuan(saved.limit)} 元${saved.exception ? '，步行到云港中心不超过 15 分钟可放宽至 3,500 元' : ''}`
  const [a, b, c, d] = example.properties.map((h) => evaluate(h, saved))
  const priority = { 符合条件: 0, 待核实: 1, 已排除: 2 }
  const homes = [a, b, c].sort(
    (x, y) => priority[x.group] - priority[y.group] || (y.score ?? 0) - (x.score ?? 0) || x.rent - y.rent,
  )
  const row = (name, render, cls = '') =>
    `<tr class="${cls}"><th scope="row">${name}</th>${homes.map((h) => `<td>${render(h)}</td>`).join('')}</tr>`
  const best = homes[0],
    slot = booked ? '查看回执' : '安排跟进'
  const score = (h) => (h.score === null ? '—' : h.score.toFixed(2))
  const basis =
    best.id === 'B-107'
      ? saved.commute >= 35
        ? '两套都满足通勤偏好。澜庭里距站更近，综合得分更高。'
        : '澜庭里的通勤时间更短，综合得分更高。'
      : b.reason
        ? '澜庭里超出预算条件，栖桐苑符合要求。'
        : '栖桐苑月租更低，按当前偏好排在前面。'
  content.innerHTML = `<div class="paper comparison">
    <table aria-label="候选房源比较"><thead><tr><th scope="col">${homes.length} 套房源</th>
      ${homes
        .map(
          (h) => `<th scope="col"><img src="./assets/${h.id}.svg" alt="">
        <div class="home"><h2>${h.name}</h2><small>${h.id}</small></div></th>`,
        )
        .join('')}</tr></thead>
      <tbody>
      ${row('月租 (元)', (h) => `<strong>${yuan(h.rent)}</strong>`, 'rents')}
      ${row('面积', (h) => h.size + ' ㎡')}
      ${row('距地铁站', (h) => h.metro_m + ' 米')}
      ${row('地铁通勤', (h) => h.commute + ' 分钟')}
      ${row('步行到公司', (h) => (h.walk === null ? '<b class="warn">待核实</b>' : h.walk + ' 分钟'))}
      ${row('匹配分', (h) => `<strong>${score(h)}</strong>`, 'scores')}
      ${row('预约条件', (h) =>
        h.reason
          ? `<span class="warn">${h.reason}</span>`
          : booked && chosen.id !== h.id
            ? '符合条件'
            : `<button data-home="${h.id}" class="${h === best ? 'primary' : ''}" aria-label="${h.name} · ${slot}">${slot}</button>`,
      )}
    </tbody></table>
  </div>
  <div class="aside-info"><p><b>澜庭里比栖桐苑每月贵 150 元，地铁通勤少 7 分钟，到站少走 250 米。</b> ${basis}</p>
    <details><summary>查看评分依据</summary>
      <p>先核对硬性条件。云杉里因${d.reason}未入选。松石公寓${c.reason}，暂不评分。</p>
      <p>月租、通勤、距站距离按 ${saved.near ? '30∶25∶20' : '30∶25∶0'} 折算到 100 分。低于目标租金或短于期望通勤的部分不额外加分。</p>
      ${homes
        .filter((h) => h.score !== null)
        .map((h) => `<p>${h.name}　${h.points.map((v) => v.toFixed(2)).join(' ＋ ')} ≈ ${score(h)} 分</p>`)
        .join('')}
      <small>评分使用未舍入的分项。合成房源与模拟通勤 · ${example.rules}</small>
    </details></div>
  <div class="next"><button id="back">← 返回核对需求</button>
  <small>仅可为符合条件的房源安排跟进。</small></div>`
  $('#back').onclick = () => show(1)
  document.querySelectorAll('[data-home]').forEach((btn) => {
    btn.onclick = () => {
      const candidate = homes.find((h) => h.id === btn.dataset.home && h.score !== null)
      if (!candidate || (booked && chosen.id !== candidate.id)) return
      if (chosen && chosen.id !== candidate.id) replied = false
      chosen = candidate
      show(3)
    }
  })
}

function schedule() {
  const h = chosen
  const start = h.id === 'A-032' ? '10:00' : '11:00'
  const end = start.slice(0, 2) + ':30'
  const message = `周六我可以看房，${start} 到 ${end} 去${h.name}，就定这个时间吧。`
  $('#subtitle').textContent = '2026 年 12 月 25 日 · 周五　 /　' + h.name + '　 /　北京时间'
  content.innerHTML = `<div class="split">
    <section class="notes house"><img src="./assets/${h.id}.svg" alt="室内示意图">
      <div class="caption"><h2>${h.name}</h2><small>${h.id}</small></div>
      <p>${yuan(h.rent)} 元 / 月　·　${h.size} ㎡　·　两居</p>
      <p>地铁通勤 ${h.commute} 分钟，允许养猫。</p>
    </section>
    <section class="paper status">
      <div class="caption"><h2>周五跟进</h2><small>${booked ? '已预约' : replied ? '待审核' : reminder ? '已设提醒' : '待确认'}</small></div>
      <blockquote>“周末可能有时间看房，但要等周五才能确定。”</blockquote>
      ${
        reminder
          ? `<p class="success">周五 ${reminder} · 确认周末看房时间　${replied ? '已跟进' : '已设提醒'}</p>`
          : `<div class="reminder"><label>周五提醒时间 <select id="when"><option>10:00</option><option>14:00</option><option>16:00</option></select></label><button class="primary" id="remind">安排周五提醒</button></div>`
      }
      ${
        !replied
          ? `<p>当前没有预约。先确认看房意愿，再等待客户明确回复。</p>
        <button id="reply" ${reminder ? '' : 'disabled'}>查看周五模拟回复　→</button>`
          : `<div class="answer"><small>林女士 · 周五模拟回复</small><p>${message}</p></div>
        ${
          booked
            ? `<div role="status" class="receipt"><h2>模拟预约已登记</h2><p>${date}　${start}–${end}</p><p>林女士 · ${h.name} · 经纪人周宁</p><small>共 1 条模拟预约，未向外部联系人发送消息。</small></div>`
            : `<button id="book" class="primary">核对预约　→</button>`
        }`
      }
    </section>
  </div><div class="next"><button id="back">← 房源对比</button>
  ${booked ? '<button id="restart">重新开始</button>' : '<small>确认预约只写入本页的模拟日程。</small>'}</div>`
  $('#back').onclick = () => show(2)
  if ($('#remind'))
    $('#remind').onclick = () => {
      const time = $('#when').value
      if (!['10:00', '14:00', '16:00'].includes(time)) return
      review(
        '确认跟进提醒',
        `<p>12 月 25 日 · 周五 ${time}</p><p>向林女士确认周末看房时间。</p><small>仅添加一条本地提醒，不创建预约。</small>`,
        '确认添加提醒',
        () => {
          reminder = time
          show(3)
        },
      )
    }
  if ($('#reply'))
    $('#reply').onclick = () => {
      if (reminder) {
        replied = true
        show(3)
      }
    }
  if ($('#book'))
    $('#book').onclick = () => {
      if (!replied || booked || h.score === null) return
      review(
        '确认这笔模拟预约？',
        `<p>林女士 · ${h.name}（${h.id}）</p>
    <p>${date}　${start}–${end}</p><blockquote>“${message}”</blockquote>
    <small>仅登记当前房源一次，未连接外部日历。</small>`,
        '确认模拟预约',
        () => {
          booked = true
          show(3)
        },
      )
    }
  if ($('#restart')) $('#restart').onclick = () => $('#reset').click()
}
show(1, false)

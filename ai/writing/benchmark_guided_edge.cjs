// Ephemeral Edge session. Only loopback, no learner text in reports, CLI output or screenshots.
const fs = require('node:fs')
const path = require('node:path')
const crypto = require('node:crypto')
const { chromium } = require('playwright')

const origin = 'http://127.0.0.1:8793'
const root = path.join(__dirname, '.cache/writing-checkpoints-20261209')
const reports = path.join(__dirname, '../../reports')
const dataset = path.join(root, 'benchmark-v3/data.json')
const apiSamples = path.join(root, 'guided-groups-20261213/api.private.json')
const apiPath = path.join(reports, 'writing-guided-groups-api-2026-12-13.json')
const read = file => JSON.parse(fs.readFileSync(file, 'utf8'))
const hash = file => crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex')
const check = (value, msg) => { if (!value) throw new Error(msg) }

async function checkTips(page, text, group, results) {
  const tips = page.locator('#tips .tip')
  check(await tips.count() === group.length, 'Unexpected group size')
  for (const [j,tip] of group.entries()) {
    const item = tips.nth(j)
    const start = tip.targetStart ?? tip.start, end = tip.targetEnd ?? tip.end
    check((await item.textContent()).includes(tip.message), 'Hint mismatch')
    if (tip.mode === 'suggest') {
      check(await item.locator('del').textContent() === tip.original && text.slice(start,end) === tip.original &&
            await item.locator('ins').textContent() === tip.suggestion, 'Word mismatch')
    } else {
      check(await item.locator('.example').textContent() === text.slice(start,end), 'Review mismatch')
    }
    await item.click()
    check(await page.locator('#essay').evaluate((el,args) =>
      document.activeElement === el && el.selectionStart === args[0] && el.selectionEnd === args[1],
      [start,end]), 'Selection mismatch')
    results.locations++
  }
}

async function run() {
  const api = read(apiPath)
  check(hash(dataset) === api.cohort && hash(apiSamples) === api.sample_sha &&
        hash(path.join(__dirname, 'guided_groups.py')) === api.grouping &&
        hash(path.join(__dirname, 'guided_practice.html')) === api.page &&
        hash(path.join(__dirname, 'writing_guided_preview.py')) === api.app, 'Invalid input')
  const rows = read(dataset).essays.filter(r => r.split === 'dev')
  const samples = read(apiSamples)
  check(rows.length === 29 && samples.length === rows.length, 'Unexpected size')
  const browser = await chromium.launch({channel:'msedge', headless:true})
  const results = {
    version:browser.version(), runner:hash(__filename), api:hash(apiPath), attempts:rows.length,
    rendered:0, consistentWithApi:0, direct:0, review:0, locations:0,
    errors:0, blocked:0, failures:[], clickToResultMs:[], posts:0, pages:0, withMore:0,
    allView:{locations:0}, back:0
  }
  try {
    const context = await browser.newContext({serviceWorkers:'block',viewport:{width:1366,height:900}})
    await context.route('**/*', route => {
      if (new URL(route.request().url()).origin === origin) return route.continue()
      results.blocked++
      return route.abort()
    })
    const page = await context.newPage()
    page.on('request', request => { if (request.method()==='POST') results.posts++ })
    page.setDefaultTimeout(15000)
    page.on('pageerror', () => { results.errors++ })
    page.on('console', m => { if (m.type() === 'error') results.errors++ })
    const status = await context.request.get(origin + '/health', {maxRedirects:0})
    const ready = await status.json()
    check(ready.mode === 'guided' && ready.generative === false && ready.ready && ready.groups, 'Wrong service')
    for (const [i,row] of rows.entries()) {
      let stage = 'open'
      try {
        await page.goto(origin + '/')
        check(page.url() === origin + '/', 'Wrong URL')
        await page.locator('#prompt').fill(row.prompt)
        await page.locator('#essay').fill(row.text)
        const text = await page.locator('#essay').inputValue()
        check(text === row.text.replace(/\r\n?/g,'\n'), 'Changed input')
        stage = 'submit'
        const pending = page.waitForResponse(origin + '/internal/writing/practice')
        const start = performance.now()
        await page.locator('#check').click()
        const response = await pending
        check(response.ok(), 'API error')
        await page.locator('#result').waitFor({state:'visible'})
        const elapsed = Math.round(performance.now() - start)
        results.clickToResultMs.push(elapsed)
        stage = 'render'
        const data = await response.json()
        const tips = page.locator('#tips .tip')
        check(await tips.count() === data.feedback.length && data.feedback.length <= 3, 'Unexpected tip count')
        check(await page.locator('#band').textContent() === data.cefr, 'Unexpected band')
        check(await page.locator('#past').textContent() === text, 'History mismatch')
        const direct = data.feedback.filter(t => t.mode === 'suggest').length
        results.rendered++
        results.direct += direct
        results.review += data.feedback.length - direct
        const ref = samples[i]
        if (ref.index === i && data.cefr === ref.prediction && direct === ref.suggest &&
            data.feedback.length - direct === ref.review && data.topic === ref.topic &&
            data.coverage.checked === ref.coverage.checked && data.coverage.total === ref.coverage.total)
          results.consistentWithApi++
        stage = 'compare'
        const groups = [data.feedback,...data.moreFeedback]
        const fingerprint = crypto.createHash('sha256').update(JSON.stringify(groups)).digest('hex')
        check(fingerprint === ref.groups_sha, 'Group drift')
        const multiple = groups.length > 1
        check(await page.locator('#pager').isVisible() === multiple, 'Unexpected pager')
        stage = 'locate'
        for (const [k,group] of groups.entries()) {
          if (k) await page.locator('#next').click()
          check(group.length<=3 && await page.locator('#previous').isDisabled() === (k===0) &&
                await page.locator('#next').isDisabled() === (k===groups.length-1), 'Pager state')
          await checkTips(page,text,group,results)
          results.pages++
        }
        if (multiple) {
          results.withMore++
          stage = 'all'
          await page.locator('#toggleAll').click()
          check(!await page.locator('#pager').isVisible(), 'Pager still visible')
          await checkTips(page,text,groups.flat().sort((a,b)=>a.start-b.start),results.allView)
          stage = 'back'
          await page.locator('#toggleAll').click()
          check(await page.locator('#next').isDisabled(), 'Wrong restored group')
          for (let k=1;k<groups.length;k++) await page.locator('#previous').click()
          check(await page.locator('#previous').isDisabled() && await tips.count()===data.feedback.length, 'No first group')
          results.back++
        }
        check(results.posts===i+1, 'Extra request')
        check(await page.locator('#essay').inputValue() === text, 'Changed original')
        console.log('OK',i+1,elapsed)
      } catch {
        results.failures.push({index:i,stage})
        console.log('FAIL',i+1,stage)
      }
    }
    if (results.clickToResultMs.length === rows.length) {
      const sorted = [...results.clickToResultMs].sort((a,b) => a-b)
      results.nearestRankP95ms = sorted[Math.ceil(.95 * sorted.length)-1]
      results.maxMs = sorted.at(-1)
    }
    fs.writeFileSync(path.join(reports,'writing-guided-groups-edge-2026-12-13.json'), JSON.stringify(results,null,2)+'\n')
    check(!results.errors && !results.blocked && !results.failures.length && results.consistentWithApi === rows.length &&
          results.locations === api.hints + api.suggestions + api.extra_hints + api.extra_suggestions &&
          results.posts === rows.length && results.back === results.withMore, 'Incomplete')
  } finally {
    await browser.close()
  }
}
run().catch(() => { console.error('Edge verification failed. Inspect aggregate counts.'); process.exitCode = 1 })

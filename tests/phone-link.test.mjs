// Run the actual Pages script offline with browser events and timers under test control.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { runInNewContext } from 'node:vm'

const html = readFileSync(new URL('../docs/index.html', import.meta.url), 'utf8')
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1]
const ngrok = new URL(html.match(/<a id="ngrok"[^>]*href="([^"]+)"/)[1]).origin
const cloud = 'https://test-route.trycloudflare.com'
const repo = 'Himanshukrm1173/Youtube-Video-Downloader'
const api = 'https://api.github.com/repos/' + repo + '/contents/route.json?ref=phone-link&t='
const raw = 'https://raw.githubusercontent.com/' + repo + '/phone-link/route.json?t='
const settle = () => new Promise(resolve => setImmediate(resolve))

async function openPage({search = '', navigation = 'navigate', url = cloud,
                         icons = [], rateLimited = false, offlineGitHub = false,
                         stalled = false, blockNavigation = false} = {}) {
  const status = {}, redirects = [], requests = [], images = [], timers = new Map()
  const route = JSON.stringify({url})
  async function fetch(target, options) {
    requests.push({target, options})
    if (offlineGitHub && (target.startsWith(api) || target.startsWith(raw))) throw Error('Offline')
    if (target.startsWith(api)) {
      if (rateLimited) return new Response(null, {status: 403})
      return Response.json({content: btoa(route)})
    }
    if (target.startsWith(raw)) return new Response(route)
    // Reproduce the old false positive. The CDN works even if the tunnel
    // serves an error or welcome page. Neither response proves app health.
    if (target === 'https://cdn.ngrok.com/static/js/error.js')
      return new Response('', {headers: {'content-type': 'application/javascript'}})
    if (target === ngrok + '/_stcore/health')
      return {type: 'opaque', status: 0, ok: false, body: null}
    throw Error('Unexpected request: ' + target)
  }
  class Image {
    set src(target) {
      images.push(target)
      if (stalled) return
      queueMicrotask(() => icons.includes(new URL(target).origin) ? this.onload() : this.onerror())
    }
  }
  runInNewContext(script, {
    document: {getElementById: id => id === 'ngrok' ? {origin: ngrok} : status},
    performance: {getEntriesByType: () => [{type: navigation}]},
    location: {
      search,
      assign(target) {
        if (blockNavigation) throw Error('Navigation blocked')
        redirects.push(target)
      }
    },
    setTimeout(fn, ms) { timers.set(fn, ms); return fn },
    clearTimeout(fn) { timers.delete(fn) },
    URLSearchParams, AbortSignal, atob, Image, fetch
  })
  await settle()
  async function advance(ms) {
    const pending = [...timers].filter(([, delay]) => delay === ms)
    assert.ok(pending.length, 'expected timer for ' + ms + 'ms')
    for (const [fn] of pending) {
      timers.delete(fn)
      fn()
    }
    await settle()
  }
  return {status, redirects, requests, images, timers, advance}
}

test('CDN success and an opaque health response cannot cause a redirect', async () => {
  const page = await openPage()
  assert.deepEqual(page.redirects, [])
  assert.equal(page.requests.length, 1)
  assert.ok(page.requests[0].target.startsWith(api))
  assert.match(page.status.textContent, /Open ngrok directly/)
  const link = html.match(/<a id="ngrok"[^>]*>Open ngrok directly<\/a>/)[0]
  assert.equal(ngrok, 'https://bronze-reason-eggnog.ngrok-free.dev')
  assert.match(link, /target="_blank"/)
  assert.match(link, /rel="noopener"/)
  assert.match(html, /Visit Site/)
  assert.match(html, /href="\?cloudflare"/)
})

test('ngrok has priority when both icons load', async () => {
  const page = await openPage({icons: [cloud, ngrok]})
  assert.deepEqual(page.redirects, [ngrok + '/'])
  assert.equal(page.timers.size, 0)
})

test('welcome HTML instead of an ngrok icon falls back to working Cloudflare', async () => {
  const page = await openPage({icons: [cloud]})
  assert.deepEqual(page.redirects, [cloud + '/'])
  assert.equal(page.images.length, 2)
  for (const image of page.images) assert.match(image, /\/favicon\.png\?t=\d+$/)
})

test('Cloudflare-only mode skips ngrok even if it would work', async () => {
  const page = await openPage({search: '?cloudflare', icons: [ngrok]})
  assert.deepEqual(page.redirects, [])
  assert.deepEqual(page.images.map(target => new URL(target).origin), [cloud])
  assert.equal(page.requests.length, 1)
  assert.doesNotMatch(page.status.textContent, /ngrok/i)
})

test('API limit uses cache-busted raw phone-link route', async () => {
  const page = await openPage({search: '?cloudflare', rateLimited: true, icons: [cloud]})
  assert.deepEqual(page.redirects, [cloud + '/'])
  assert.equal(page.requests.length, 2)
  for (const [index, prefix] of [api, raw].entries()) {
    const {target, options} = page.requests[index]
    assert.ok(target.startsWith(prefix))
    assert.match(target.slice(prefix.length), /^\d+$/)
    assert.equal(options.cache, 'no-store')
  }
})

test('reject malformed and untrusted Cloudflare targets before probing', async () => {
  for (const url of [cloud + '.example.org', cloud + '/path', 'http://a.trycloudflare.com', [cloud]]) {
    const page = await openPage({search: '?cloudflare', url, icons: [cloud]})
    assert.deepEqual(page.images, [])
    assert.deepEqual(page.redirects, [])
  }
})

test('ngrok still works if both GitHub endpoints are unreachable', async () => {
  const page = await openPage({offlineGitHub: true, icons: [ngrok]})
  assert.deepEqual(page.redirects, [ngrok + '/'])
  assert.equal(page.requests.length, 2)
})

test('a browser blocking navigation leaves the retry controls usable', async () => {
  const page = await openPage({blockNavigation: true, icons: [ngrok]})
  assert.deepEqual(page.redirects, [])
  assert.match(page.status.textContent, /15 seconds/)
  assert.deepEqual([...page.timers.values()], [15000])
})

test('recovery on a retry redirects once and stops checking', async () => {
  const icons = []
  const page = await openPage({icons})
  icons.push(cloud)
  await page.advance(15000)
  assert.deepEqual(page.redirects, [cloud + '/'])
  assert.equal(page.requests.length, 2)
  assert.equal(page.timers.size, 0)
})

test('stalled icons time out and retries stop after eight additional attempts', async () => {
  const page = await openPage({stalled: true})
  for (let attempt = 0; attempt <= 8; attempt++) {
    await page.advance(9000)
    if (attempt < 8) await page.advance(15000)
  }
  assert.deepEqual(page.redirects, [])
  assert.equal(page.images.length, 18)
  assert.equal(page.timers.size, 0)
  assert.match(page.status.textContent, /retry/i)
})

test('Back leaves the recovery page in place without probes or timers', async () => {
  const page = await openPage({navigation: 'back_forward', icons: [ngrok, cloud]})
  assert.deepEqual(page.redirects, [])
  assert.deepEqual(page.requests, [])
  assert.deepEqual(page.images, [])
  assert.equal(page.timers.size, 0)
  assert.match(page.status.textContent, /Retry/)
})

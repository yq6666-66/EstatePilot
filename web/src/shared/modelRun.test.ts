import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { modelRun } from './api'

const sample = { id: 'test', revision: 1, task: 'requirements', source: '不应持久化的正文' }
const run = () => modelRun('workspace', 'author', sample)
const reply = (status: string) => Response.json({ receipt: { id: 'original', status }, candidate: null })
const storage = new Map<string, string>()
const post = vi.fn<typeof fetch>()
const key = (n: number) => new Headers(post.mock.calls[n][1]?.headers).get('Idempotency-Key')

beforeEach(() => {
  storage.clear()
  post.mockReset()
  vi.stubGlobal('sessionStorage', {
    getItem: (k: string) => storage.get(k) ?? null,
    setItem: (k: string, v: string) => storage.set(k, v),
    removeItem: (k: string) => storage.delete(k),
  })
  vi.stubGlobal('fetch', post)
})
afterEach(() => {
  vi.unstubAllGlobals()
})

it('断线和待结算沿用原编号，拿到无正文的生成回执后才允许常规新调用', async () => {
  post
    .mockRejectedValueOnce(new TypeError('offline'))
    .mockResolvedValueOnce(reply('reserved'))
    .mockResolvedValueOnce(reply('candidate'))
    .mockResolvedValueOnce(reply('failed'))
  await expect(run().send()).rejects.toMatchObject({ status: 0 })
  expect(run().pending).toBe(true)
  expect(key(0)).toBeTruthy()
  expect(JSON.stringify([...storage])).not.toContain(sample.source)
  expect(post.mock.calls[0][1]?.body).not.toContain(sample.source)
  expect(modelRun('other', 'author', sample).pending).toBe(false)
  expect(modelRun('workspace', 'other', sample).pending).toBe(false)
  expect(modelRun('workspace', 'author', { ...sample, revision: 2 }).pending).toBe(false)
  await run().send()
  expect(run().pending).toBe(true)
  await expect(run().send()).resolves.toMatchObject({ candidate: null, receipt: { id: 'original' } })
  expect([key(1), key(2)]).toEqual([key(0), key(0)])
  expect(run().pending).toBe(false)
  await run().send()
  expect(key(3)).not.toBe(key(0))
  expect(run().pending).toBe(false)
})

it('响应损坏或重试受阻后保留原编号，明确另发时才换号', async () => {
  post
    .mockResolvedValueOnce(new Response('{'))
    .mockResolvedValueOnce(Response.json({}, { status: 409 }))
    .mockResolvedValueOnce(Response.json({}, { status: 422 }))
  await expect(run().send()).rejects.toThrow()
  await expect(run().send()).rejects.toMatchObject({ status: 409 })
  expect(key(1)).toBe(key(0))
  expect(run().pending).toBe(true)
  await expect(run().send(true)).rejects.toMatchObject({ status: 422 })
  expect(key(2)).not.toBe(key(0))
  expect(run().pending).toBe(false)
})

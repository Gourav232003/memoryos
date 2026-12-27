import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { parseAnswer } from '../src/lib/answer'
import { api, ApiError, query, setSignedOutHandler, storeSession } from '../src/lib/api'
import { ago, bytes, confidenceLabel, duration, plural, relation } from '../src/lib/format'
import { layout } from '../src/lib/layout'
import type { User } from '../src/lib/types'

const user: User = { id: 'u', email: 'a@example.com', name: 'A', created_at: '' }
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })

describe('parseAnswer', () => {
  it('separates citations from text and recognises bullets', () => {
    expect(parseAnswer('Overfitting is memorising noise [1][2].\n\n- Use dropout [3]')).toEqual([
      { bullet: false, pieces: [{ text: 'Overfitting is memorising noise ' }, { cite: 1 }, { cite: 2 }, { text: '.' }] },
      { bullet: true, pieces: [{ text: 'Use dropout ' }, { cite: 3 }] },
    ])
  })
  it('keeps markup as plain text', () => {
    expect(parseAnswer('<img src=x onerror=alert(1)>')[0].pieces).toEqual([{ text: '<img src=x onerror=alert(1)>' }])
  })
  it('does not treat other brackets as citations', () => {
    expect(parseAnswer('An array [a] here')[0].pieces).toEqual([{ text: 'An array [a] here' }])
  })
})

describe('query', () => {
  it('drops empty values and repeats lists', () => {
    expect(query({ q: 'a b', tag: '', limit: 0, types: ['x', 'y'], none: undefined })).toBe('?q=a+b&limit=0&types=x&types=y')
    expect(query({})).toBe('')
  })
})

describe('format', () => {
  it('writes sizes, durations and counts', () => {
    expect(bytes(900)).toBe('900 B')
    expect(bytes(2048)).toBe('2 KB')
    expect(bytes(3.5 * 1024 ** 2)).toBe('3.5 MB')
    expect(duration(251)).toBe('251 ms')
    expect(duration(2100)).toBe('2.1 s')
    expect(plural(1, 'memory', 'memories')).toBe('1 memory')
    expect(plural(2, 'memory', 'memories')).toBe('2 memories')
  })
  it('describes the past', () => {
    const now = Date.parse('2026-01-10T12:00:00Z')
    expect(ago('2026-01-10T11:59:50Z', now)).toBe('just now')
    expect(ago('2026-01-10T09:00:00Z', now)).toBe('3 hours ago')
    expect(ago('2026-01-09T12:00:00Z', now)).toBe('yesterday')
    expect(ago('2025-06-01T12:00:00Z', now)).toBe('1 Jun 2025')
  })
  it('names confidence and relations', () => {
    expect(confidenceLabel(0.9)).toBe('Well supported')
    expect(confidenceLabel(0.3)).toBe('Doubtful')
    expect(relation('created_by')).toBe('was created by')
    expect(relation('some_new_type')).toBe('some new type')
  })
})

describe('layout', () => {
  const node = (id: string) => ({ id, name: id, type: 'concept' as const, mentions: 4, documents: 1, degree: 1 })
  const graph = {
    nodes: ['a', 'b', 'c'].map(node),
    edges: [
      { id: '1', source: 'a', target: 'b', type: 'uses', confidence: 1 },
      { id: '2', source: 'a', target: 'missing', type: 'uses', confidence: 1 },
    ],
    total_entities: 3,
    total_relations: 1,
  }
  it('is repeatable, separates nodes and ignores dangling edges', () => {
    const one = layout(graph)
    expect([...one]).toEqual([...layout(graph)])
    const a = one.get('a')!
    const b = one.get('b')!
    expect(Math.hypot(a.x - b.x, a.y - b.y)).toBeGreaterThan(50)
  })
})

describe('api', () => {
  const fetchMock = vi.fn<typeof fetch>()
  beforeEach(() => {
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
    storeSession({ access_token: 'old', user })
  })
  afterEach(() => vi.unstubAllGlobals())
  const auth = (call: number) => new Headers(fetchMock.mock.calls[call][1]?.headers).get('Authorization')

  it('refreshes once for concurrent expired requests, then retries them', async () => {
    let fresh = false
    let refreshes = 0
    fetchMock.mockImplementation(async (url) => {
      if (String(url).endsWith('/auth/refresh')) {
        refreshes++
        fresh = true
        return json({ access_token: 'new', user })
      }
      return fresh ? json({ ok: true }) : json({ detail: 'expired' }, 401)
    })
    await expect(Promise.all([api.get('/a'), api.get('/b')])).resolves.toEqual([{ ok: true }, { ok: true }])
    expect(refreshes).toBe(1)
    expect(auth(0)).toBe('Bearer old')
    expect(auth(fetchMock.mock.calls.length - 1)).toBe('Bearer new')
  })

  it('signs out when the refresh token is no longer valid', async () => {
    const out = vi.fn()
    setSignedOutHandler(out)
    fetchMock.mockImplementation(async () => json({ detail: 'no' }, 401))
    await expect(api.get('/a')).rejects.toBeInstanceOf(ApiError)
    expect(out).toHaveBeenCalledOnce()
  })

  it('shows a wrong password as an error instead of refreshing', async () => {
    fetchMock.mockImplementation(async () => json({ detail: 'Wrong email or password' }, 401))
    await expect(api.post('/auth/login', {})).rejects.toThrow('Wrong email or password')
    expect(fetchMock).toHaveBeenCalledOnce()
  })

  it('turns validation errors into a sentence', async () => {
    fetchMock.mockImplementation(async () => json({ detail: [{ loc: ['body', 'name'], msg: 'Too long' }] }, 422))
    await expect(api.post('/x', {})).rejects.toThrow('name: Too long')
  })

  it('reads server-sent events split across network chunks', async () => {
    const parts = ['data: {"type":"sta', 'tus"}\n\ndata: {"type":"answer"}\n', '\n']
    const body = new ReadableStream<Uint8Array>({
      start(c) {
        for (const p of parts) c.enqueue(new TextEncoder().encode(p))
        c.close()
      },
    })
    fetchMock.mockResolvedValue(new Response(body))
    const seen: unknown[] = []
    await api.stream('/s', {}, (e) => seen.push(e))
    expect(seen).toEqual([{ type: 'status' }, { type: 'answer' }])
  })
})

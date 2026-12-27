import type { User } from './types'

const BASE = '/api/v1'

export class ApiError extends Error {
  status: number
  body: Record<string, unknown>
  constructor(status: number, message: string, body: Record<string, unknown> = {}) {
    super(message)
    this.status = status
    this.body = body
  }
}

interface Session {
  access_token: string
  user: User
}

// The access token lives only in memory. The refresh token is an httpOnly cookie.
let token: string | null = null
let onSignedOut: () => void = () => {}
let refreshing: Promise<Session | null> | null = null

export function setSignedOutHandler(fn: () => void) {
  onSignedOut = fn
}

export function storeSession(session: Session | null) {
  token = session?.access_token ?? null
}

/** Trade the cookie for an access token. Concurrent callers share one request. */
export function refreshSession(): Promise<Session | null> {
  refreshing ??= fetch(`${BASE}/auth/refresh`, { method: 'POST' })
    .then(async (r) => {
      if (r.status === 401) return null
      if (!r.ok) throw new ApiError(r.status, 'The server could not be reached')
      const session = (await r.json()) as Session
      storeSession(session)
      return session
    })
    .finally(() => {
      refreshing = null
    })
  return refreshing
}

async function toError(r: Response): Promise<ApiError> {
  const body = await r.json().catch(() => ({}))
  let message = 'Something went wrong. Try again.'
  if (typeof body.detail === 'string') message = body.detail
  else if (Array.isArray(body.detail)) {
    message = body.detail
      .map((d: { loc: string[]; msg: string }) => `${d.loc.at(-1)}: ${d.msg}`)
      .join('. ')
  } else if (r.status >= 502) message = 'The server is not responding. Try again in a moment.'
  return new ApiError(r.status, message, body)
}

async function request(path: string, init: RequestInit = {}, retry = true): Promise<Response> {
  const headers = new Headers(init.headers)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  let r: Response
  try {
    r = await fetch(BASE + path, { ...init, headers })
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e
    throw new ApiError(0, 'You appear to be offline')
  }
  const isCredentialCheck = path.startsWith('/auth/') && init.method && init.method !== 'GET'
  if (r.status === 401 && retry && !isCredentialCheck) {
    if (await refreshSession()) return request(path, init, false)
    onSignedOut()
  }
  if (!r.ok) throw await toError(r)
  return r
}

export function query(params: Record<string, unknown>): string {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === '' || v === false) continue
    for (const item of Array.isArray(v) ? v : [v]) q.append(k, String(item))
  }
  const s = q.toString()
  return s ? `?${s}` : ''
}

async function send<T>(method: string, path: string, body?: unknown): Promise<T> {
  const r = await request(path, {
    method,
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  return (r.status === 204 ? undefined : await r.json()) as T
}

export const api = {
  get: <T>(path: string) => send<T>('GET', path),
  post: <T>(path: string, body?: unknown) => send<T>('POST', path, body),
  patch: <T>(path: string, body: unknown) => send<T>('PATCH', path, body),
  del: (path: string, body?: unknown) => send<void>('DELETE', path, body),

  async upload<T>(file: File, tags = ''): Promise<T> {
    const form = new FormData()
    form.append('file', file)
    form.append('tags', tags)
    return (await request('/documents', { method: 'POST', body: form })).json()
  },

  async download(path: string, filename: string) {
    const blob = await (await request(path)).blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  },

  /** POST and read the response as server-sent events. */
  async stream<T>(path: string, body: unknown, onEvent: (e: T) => void, signal?: AbortSignal) {
    const r = await request(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal,
    })
    const reader = r.body!.pipeThrough(new TextDecoderStream()).getReader()
    let buffer = ''
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += value
      const parts = buffer.split('\n\n')
      buffer = parts.pop()!
      for (const part of parts) if (part.startsWith('data: ')) onEvent(JSON.parse(part.slice(6)))
    }
  },
}

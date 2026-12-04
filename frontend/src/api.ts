export class ApiError extends Error {
  status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

const TOKEN_KEY = 'spindle.token'
let sessionPromise: Promise<void> | null = null

function tokenFromHash(): string | null {
  const hash = window.location.hash.replace(/^#/, '')
  if (!hash) return null
  return new URLSearchParams(hash).get('token')
}

function consumeToken(): string | null {
  const fromHash = tokenFromHash()
  if (fromHash) {
    sessionStorage.setItem(TOKEN_KEY, fromHash)
    window.history.replaceState(null, '', window.location.pathname + window.location.search)
    return fromHash
  }
  return sessionStorage.getItem(TOKEN_KEY)
}

async function sessionIsValid(): Promise<boolean> {
  const response = await fetch('/api/auth/session', { credentials: 'include' })
  return response.ok
}

async function bootstrapSession(): Promise<void> {
  if (await sessionIsValid()) return
  const token = consumeToken()
  if (!token) {
    throw new ApiError(
      '缺少本地访问令牌。请使用启动日志中带 #token= 的地址打开 Spindle。',
      401,
    )
  }
  const response = await fetch('/api/auth/bootstrap', {
    method: 'POST',
    credentials: 'include',
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!response.ok) {
    sessionStorage.removeItem(TOKEN_KEY)
    throw new ApiError(
      '本地访问令牌无效或已过期。请重新启动 Spindle，并使用新的启动地址。',
      response.status,
    )
  }
}

export function ensureSession(): Promise<void> {
  if (!sessionPromise) {
    sessionPromise = bootstrapSession()
      .catch((error: unknown) => {
        if (error instanceof ApiError) throw error
        throw new ApiError('无法连接 Spindle 本地服务，请确认后端已启动。', 0)
      })
      .finally(() => {
        sessionPromise = null
      })
  }
  return sessionPromise
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers)
  if (options.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      ...options,
      headers,
      credentials: 'include',
    })
  } catch {
    throw new ApiError('无法连接 Spindle 本地服务。', 0)
  }
  if (!response.ok) {
    let detail = `请求失败（${response.status}）`
    try {
      const data = (await response.json()) as { detail?: string }
      if (data.detail) detail = data.detail
    } catch {
      // Keep the status-based message.
    }
    throw new ApiError(detail, response.status)
  }
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  try {
    return await request<T>(path, options)
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      await ensureSession()
      return request<T>(path, options)
    }
    throw error
  }
}

export function postJson<T>(path: string, body: unknown = {}): Promise<T> {
  return api<T>(path, { method: 'POST', body: JSON.stringify(body) })
}

export function patchJson<T>(path: string, body: unknown): Promise<T> {
  return api<T>(path, { method: 'PATCH', body: JSON.stringify(body) })
}

export function errorMessage(error: unknown): string {
  if (error instanceof Error) return error.message
  return String(error)
}

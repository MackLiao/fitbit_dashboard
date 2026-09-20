export type QueryValue = string | number | boolean | null | undefined
export type Query = Record<string, QueryValue | readonly QueryValue[]>

type FetchLike = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>

export type ApiRequestOptions = {
  signal?: AbortSignal
  notifyUnauthorized?: boolean
}

type ClientOptions = {
  fetchImpl?: FetchLike
  onUnauthorized?: () => void
}

type ValidationIssue = { loc?: unknown; msg?: unknown; type?: unknown }
type ResponseSnapshot = { response: Response; requestToken: string | null; requestGeneration: number }

export const INVITATION_PASSWORD_VALIDATION_CODE = 'invitation_password_invalid'
const invitationPasswordDetail = 'A new invited account requires a password of at least 12 characters.'
const invitationPasswordIssueTypes = new Set(['string_too_short', 'string_too_long'])

export class ApiError extends Error {
  readonly status: number
  readonly code: string | null

  constructor(status: number, message: string, code: string | null = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

function toApiPath(path: string, query?: Query): string {
  const url = new URL(path.startsWith('/api/') ? path : `/api${path}`, window.location.origin)
  for (const [name, rawValue] of Object.entries(query ?? {})) {
    const values = Array.isArray(rawValue) ? rawValue : [rawValue]
    for (const value of values) {
      if (value !== undefined && value !== null) url.searchParams.append(name, String(value))
    }
  }
  return `${url.pathname}${url.search}`
}

function isCsrfExempt(path: string): boolean {
  return path === '/auth/login' || path === '/invitations/accept'
}

function isInvitationPasswordValidation(payload: unknown): boolean {
  if (typeof payload !== 'object' || payload === null) return false
  const detail = (payload as { detail?: unknown }).detail
  if (detail === invitationPasswordDetail) return true
  if (!Array.isArray(detail)) return false
  return detail.some((issue) => {
    if (typeof issue !== 'object' || issue === null) return false
    const { loc, type } = issue as ValidationIssue
    return typeof type === 'string'
      && invitationPasswordIssueTypes.has(type)
      && Array.isArray(loc)
      && loc.length === 2
      && loc[0] === 'body'
      && loc[1] === 'password'
  })
}

function safeErrorCode(path: string, status: number, payload: unknown): string | null {
  return status === 422 && path === '/invitations/accept' && isInvitationPasswordValidation(payload)
    ? INVITATION_PASSWORD_VALIDATION_CODE
    : null
}

function safeMessage(status: number, payload: unknown): string {
  if (status === 401) return 'Your session has ended. Sign in again.'
  if (status === 403) return 'You do not have permission for that action.'
  if (status === 422) return 'Please correct the highlighted fields and try again.'
  if (status === 409) return 'This action is no longer available. Refresh the page and try again.'
  if (status >= 500) return 'The service could not complete that request. Try again shortly.'

  if (typeof payload === 'object' && payload !== null) {
    const detail = (payload as { detail?: unknown }).detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail) && detail.every((issue): issue is ValidationIssue => typeof issue === 'object')) {
      return 'Please correct the highlighted fields and try again.'
    }
  }
  return 'The request could not be completed. Try again.'
}

async function readPayload(response: Response): Promise<unknown> {
  const contentType = response.headers.get('content-type') ?? ''
  if (!contentType.includes('application/json')) return null
  try {
    return await response.json()
  } catch {
    return null
  }
}

export class ApiClient {
  private readonly fetchImpl: FetchLike
  private readonly onUnauthorized?: () => void
  private token: string | null = null
  // Requests can finish after a logout or a different account has signed in.
  // A response is only allowed to end the session it was sent with.
  private sessionGeneration = 0

  constructor({ fetchImpl = window.fetch.bind(window), onUnauthorized }: ClientOptions = {}) {
    this.fetchImpl = fetchImpl
    this.onUnauthorized = onUnauthorized
  }

  get csrfToken(): string | null {
    return this.token
  }

  setCsrfToken(token: string | null | undefined): void {
    const nextToken = token || null
    if (nextToken === this.token) return
    this.token = nextToken
    this.sessionGeneration += 1
  }

  clearSession(): void {
    this.token = null
    this.sessionGeneration += 1
  }

  async get<T>(path: string, query?: Query, options?: ApiRequestOptions): Promise<T> {
    return this.request<T>(path, { method: 'GET', query, ...options })
  }

  async post<T>(path: string, body?: unknown, options?: ApiRequestOptions): Promise<T> {
    return this.request<T>(path, { method: 'POST', body, ...options })
  }

  async patch<T>(path: string, body?: unknown, options?: ApiRequestOptions): Promise<T> {
    return this.request<T>(path, { method: 'PATCH', body, ...options })
  }

  async upload<T>(path: string, body: FormData, options?: ApiRequestOptions): Promise<T> {
    return this.request<T>(path, { method: 'POST', formData: body, ...options })
  }

  async uploadWithStatus<T>(
    path: string,
    body: FormData,
    options?: ApiRequestOptions,
  ): Promise<{ data: T; status: number }> {
    const snapshot = await this.fetchResponse(path, { method: 'POST', formData: body, ...options })
    return { data: (await this.readCurrentPayload(snapshot)) as T, status: snapshot.response.status }
  }

  async download(path: string, query?: Query, options?: ApiRequestOptions): Promise<Blob> {
    const snapshot = await this.fetchResponse(path, { method: 'GET', query, ...options })
    const blob = await snapshot.response.blob()
    this.assertCurrentSession(snapshot.requestToken, snapshot.requestGeneration)
    return blob
  }

  private async request<T>(
    path: string,
    options: ApiRequestOptions & {
      method: 'GET' | 'POST' | 'PATCH'
      query?: Query
      body?: unknown
      formData?: FormData
    },
  ): Promise<T> {
    const snapshot = await this.fetchResponse(path, options)
    if (snapshot.response.status === 204) return undefined as T
    return (await this.readCurrentPayload(snapshot)) as T
  }

  private async readCurrentPayload(snapshot: ResponseSnapshot): Promise<unknown> {
    const payload = await readPayload(snapshot.response)
    this.assertCurrentSession(snapshot.requestToken, snapshot.requestGeneration)
    return payload
  }

  private assertCurrentSession(requestToken: string | null, requestGeneration: number): void {
    if (requestToken && requestGeneration !== this.sessionGeneration) {
      throw new ApiError(401, 'Your session has ended. Sign in again.')
    }
  }

  private async fetchResponse(
    path: string,
    options: ApiRequestOptions & {
      method: 'GET' | 'POST' | 'PATCH'
      query?: Query
      body?: unknown
      formData?: FormData
    },
  ): Promise<ResponseSnapshot> {
    const unsafe = options.method !== 'GET'
    const requestToken = this.token
    const requestGeneration = this.sessionGeneration
    if (unsafe && !isCsrfExempt(path) && !requestToken) {
      throw new ApiError(403, 'Your session needs to be renewed before making a change.')
    }

    const headers = new Headers({ Accept: 'application/json' })
    if (unsafe && requestToken) headers.set('X-CSRF-Token', requestToken)
    if (options.body !== undefined) headers.set('Content-Type', 'application/json')

    let response: Response
    try {
      response = await this.fetchImpl(toApiPath(path, options.query), {
        method: options.method,
        credentials: 'include',
        headers,
        body: options.formData ?? (options.body === undefined ? undefined : JSON.stringify(options.body)),
        signal: options.signal,
      })
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') throw error
      throw new ApiError(0, 'The local service could not be reached. Check that it is running.')
    }

    // A successful response can be just as sensitive as a 401. Do not return
    // data or an export blob to a page whose authenticated session changed
    // while the request was in flight.
    if (response.ok) {
      this.assertCurrentSession(requestToken, requestGeneration)
      return { response, requestToken, requestGeneration }
    }

    const payload = await readPayload(response)
    if (
      response.status === 401
      && !isCsrfExempt(path)
      && options.notifyUnauthorized !== false
      && requestGeneration === this.sessionGeneration
    ) {
      this.clearSession()
      this.onUnauthorized?.()
    }
    const message = response.status === 401 && path === '/auth/login'
      ? 'Email or password was not accepted.'
      : response.status === 401 && path === '/invitations/accept'
        ? 'Sign in or enter the existing account password to accept this invitation.'
        : safeMessage(response.status, payload)
    throw new ApiError(response.status, message, safeErrorCode(path, response.status, payload))
  }
}

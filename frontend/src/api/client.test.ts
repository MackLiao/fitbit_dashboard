import { describe, expect, it, vi } from 'vitest'

import { ApiClient } from './client'

describe('ApiClient', () => {
  it('attaches the in-memory CSRF token to an unsafe request', async () => {
    const fetchImpl = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ enabled: true }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    const client = new ApiClient({ fetchImpl })
    client.setCsrfToken('csrf-only-in-memory')

    await client.post('/patient/enrollments/enrollment/sharing', { enabled: true })

    expect(fetchImpl).toHaveBeenCalledWith(
      '/api/patient/enrollments/enrollment/sharing',
      expect.objectContaining({ credentials: 'include', method: 'POST' }),
    )
    const request = fetchImpl.mock.calls[0]?.[1]
    const headers = new Headers(request?.headers)
    expect(headers.get('Content-Type')).toBe('application/json')
    expect(headers.get('X-CSRF-Token')).toBe('csrf-only-in-memory')
  })

  it('turns structured validation into a safe message without returning submitted input', async () => {
    const client = new ApiClient({
      fetchImpl: vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            detail: [{ loc: ['body', 'password'], msg: 'bad password', input: 'not-for-ui' }],
          }),
          { status: 422, headers: { 'Content-Type': 'application/json' } },
        ),
      ),
    })

    await expect(client.post('/auth/login', { email: 'person@example.test', password: 'secret' })).rejects.toMatchObject({
      status: 422,
      message: 'Please correct the highlighted fields and try again.',
    })
  })

  it('clears session state after a rejected authenticated request', async () => {
    const onUnauthorized = vi.fn()
    const client = new ApiClient({
      fetchImpl: vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: 'expired' }), { status: 401 })),
      onUnauthorized,
    })
    client.setCsrfToken('ephemeral-token')

    await expect(client.get('/patient/data/daily')).rejects.toEqual(expect.objectContaining({ status: 401 }))

    expect(client.csrfToken).toBeNull()
    expect(onUnauthorized).toHaveBeenCalledOnce()
  })

  it('does not let a delayed old-session 401 clear a newer session', async () => {
    let resolveResponse: ((response: Response) => void) | undefined
    const delayedResponse = new Promise<Response>((resolve) => { resolveResponse = resolve })
    const onUnauthorized = vi.fn()
    const client = new ApiClient({ fetchImpl: vi.fn().mockReturnValue(delayedResponse), onUnauthorized })

    client.setCsrfToken('session-a')
    const oldRequest = client.get('/research/exports/export-a/download').catch((error) => error)
    client.clearSession()
    client.setCsrfToken('session-b')
    resolveResponse?.(new Response(JSON.stringify({ detail: 'expired' }), { status: 401, headers: { 'Content-Type': 'application/json' } }))

    await oldRequest

    expect(client.csrfToken).toBe('session-b')
    expect(onUnauthorized).not.toHaveBeenCalled()
  })

  it('does not return a successful old-session download after the session changes', async () => {
    let resolveResponse: ((response: Response) => void) | undefined
    const delayedResponse = new Promise<Response>((resolve) => { resolveResponse = resolve })
    const client = new ApiClient({ fetchImpl: vi.fn().mockReturnValue(delayedResponse) })

    client.setCsrfToken('session-a')
    const oldDownload = client.download('/research/exports/export-a/download')
    client.clearSession()
    client.setCsrfToken('session-b')
    resolveResponse?.(new Response('private-export', { status: 200, headers: { 'Content-Type': 'application/zip' } }))

    await expect(oldDownload).rejects.toMatchObject({ status: 401 })
    expect(client.csrfToken).toBe('session-b')
  })

  it('uses a safe invalid-credentials message for a login 401', async () => {
    const client = new ApiClient({
      fetchImpl: vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: 'incorrect password' }), { status: 401 })),
    })

    await expect(client.post('/auth/login', { email: 'person@example.test', password: 'wrong' })).rejects.toMatchObject({
      status: 401,
      message: 'Email or password was not accepted.',
    })
  })

  it('uses the session CSRF token when an authenticated user accepts an invitation', async () => {
    const fetchImpl = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ requires_login: false }), {
        status: 201,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    const client = new ApiClient({ fetchImpl })
    client.setCsrfToken('session-csrf')

    await client.post('/invitations/accept', { token: 'one-time-token' })

    const request = fetchImpl.mock.calls[0]?.[1]
    expect(new Headers(request?.headers).get('X-CSRF-Token')).toBe('session-csrf')
  })

  it('explains an existing-account invitation rejection without treating it as session expiry', async () => {
    const onUnauthorized = vi.fn()
    const client = new ApiClient({
      fetchImpl: vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: 'password verification failed' }), { status: 401 })),
      onUnauthorized,
    })

    await expect(client.post('/invitations/accept', { token: 'one-time-token' })).rejects.toMatchObject({
      status: 401,
      message: 'Sign in or enter the existing account password to accept this invitation.',
    })
    expect(onUnauthorized).not.toHaveBeenCalled()
  })
})

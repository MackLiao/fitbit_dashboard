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

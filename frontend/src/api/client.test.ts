import { describe, expect, it, vi } from 'vitest'

import { ApiClient } from './client'

function streamedResponse(contentType: string) {
  let body!: ReadableStreamDefaultController<Uint8Array>
  const response = new Response(new ReadableStream<Uint8Array>({
    start(controller) { body = controller },
  }), { headers: { 'Content-Type': contentType } })
  return {
    response,
    finish(value: string) {
      body.enqueue(new TextEncoder().encode(value))
      body.close()
    },
  }
}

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

  it('assigns a bounded code to the controlled new-account invitation password response', async () => {
    const client = new ApiClient({
      fetchImpl: vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            detail: 'A new invited account requires a password of at least 12 characters.',
          }),
          { status: 422, headers: { 'Content-Type': 'application/json' } },
        ),
      ),
    })

    await expect(client.post('/invitations/accept', { token: 'synthetic-token', password: null })).rejects.toMatchObject({
      status: 422,
      code: 'invitation_password_invalid',
      message: 'Please correct the highlighted fields and try again.',
    })
  })

  it('assigns the invitation password code only to known password validation shapes', async () => {
    const client = new ApiClient({
      fetchImpl: vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            detail: [{
              type: 'string_too_long',
              loc: ['body', 'password'],
              msg: 'String should have at most 256 characters',
              input: 'not-for-ui',
            }],
          }),
          { status: 422, headers: { 'Content-Type': 'application/json' } },
        ),
      ),
    })

    await expect(client.post('/invitations/accept', { token: 'synthetic-token', password: 'x'.repeat(257) })).rejects.toMatchObject({
      status: 422,
      code: 'invitation_password_invalid',
      message: 'Please correct the highlighted fields and try again.',
    })

    const unrelated = new ApiClient({
      fetchImpl: vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            detail: [{ type: 'string_too_short', loc: ['body', 'token'], msg: 'String too short' }],
          }),
          { status: 422, headers: { 'Content-Type': 'application/json' } },
        ),
      ),
    })
    await expect(unrelated.post('/invitations/accept', { token: '', password: 'valid-password' })).rejects.toMatchObject({
      status: 422,
      code: null,
      message: 'Please correct the highlighted fields and try again.',
    })

    const malformedType = new ApiClient({
      fetchImpl: vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            detail: [{ type: ['string_too_short'], loc: ['body', 'password'], msg: 'Malformed validation type' }],
          }),
          { status: 422, headers: { 'Content-Type': 'application/json' } },
        ),
      ),
    })
    await expect(malformedType.post('/invitations/accept', { token: 'synthetic-token', password: 'short' })).rejects.toMatchObject({
      status: 422,
      code: null,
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

  it('discards an authenticated JSON body that completes after the session changes', async () => {
    const pending = streamedResponse('application/json')
    const bodyRead = vi.spyOn(pending.response, 'json')
    const client = new ApiClient({ fetchImpl: vi.fn().mockResolvedValue(pending.response) })

    client.setCsrfToken('session-a')
    const request = client.get('/auth/me')
    for (let step = 0; step < 4 && !bodyRead.mock.calls.length; step += 1) await Promise.resolve()
    expect(bodyRead).toHaveBeenCalledOnce()
    client.clearSession()
    client.setCsrfToken('session-b')
    pending.finish(JSON.stringify({ id: 'old-user' }))

    await expect(request).rejects.toMatchObject({ status: 401 })
    expect(client.csrfToken).toBe('session-b')
  })

  it('discards streamed authenticated upload and download bodies after the session changes', async () => {
    const uploadBody = streamedResponse('application/json')
    const uploadRead = vi.spyOn(uploadBody.response, 'json')
    const uploadClient = new ApiClient({ fetchImpl: vi.fn().mockResolvedValue(uploadBody.response) })
    uploadClient.setCsrfToken('upload-a')
    const upload = uploadClient.uploadWithStatus('/patient/contributions/upload', new FormData())
    for (let step = 0; step < 4 && !uploadRead.mock.calls.length; step += 1) await Promise.resolve()
    expect(uploadRead).toHaveBeenCalledOnce()
    uploadClient.clearSession()
    uploadClient.setCsrfToken('upload-b')
    uploadBody.finish(JSON.stringify({ id: 'old-upload' }))
    await expect(upload).rejects.toMatchObject({ status: 401 })

    const downloadBody = streamedResponse('application/zip')
    const downloadRead = vi.spyOn(downloadBody.response, 'blob')
    const downloadClient = new ApiClient({ fetchImpl: vi.fn().mockResolvedValue(downloadBody.response) })
    downloadClient.setCsrfToken('download-a')
    const download = downloadClient.download('/research/exports/export-a/download')
    for (let step = 0; step < 4 && !downloadRead.mock.calls.length; step += 1) await Promise.resolve()
    expect(downloadRead).toHaveBeenCalledOnce()
    downloadClient.clearSession()
    downloadClient.setCsrfToken('download-b')
    downloadBody.finish('private-export')
    await expect(download).rejects.toMatchObject({ status: 401 })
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

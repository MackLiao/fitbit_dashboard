import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { App } from './App'

const runtime = {
  demo_mode: true,
  mock_provider_available: true,
  live_google_available: false,
  synthetic_archive_import_available: true,
}

function json(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), { status, headers: { 'Content-Type': 'application/json' } })
}

function streamedJson() {
  let body!: ReadableStreamDefaultController<Uint8Array>
  const response = new Response(new ReadableStream<Uint8Array>({
    start(controller) { body = controller },
  }), { headers: { 'Content-Type': 'application/json' } })
  return {
    response,
    finish(payload: unknown) {
      body.enqueue(new TextEncoder().encode(JSON.stringify(payload)))
      body.close()
    },
  }
}

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((done) => { resolve = done })
  return { promise, resolve }
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  window.history.replaceState({}, '', '/')
})

describe('App session routing', () => {
  it('shows only the authorized researcher navigation after session bootstrap', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const target = String(input)
        if (target.endsWith('/api/runtime')) return Promise.resolve(json(runtime))
        if (target.endsWith('/api/auth/me')) {
          return Promise.resolve(
            json({
              id: 'user-1',
              email: 'researcher@example.test',
              participant_id: null,
              csrf_token: 'csrf',
              roles: [{ role: 'researcher', study_id: 'study-1', study_code: 'DEMO' }],
            }),
          )
        }
        return Promise.resolve(json({ detail: 'not found' }, 404))
      }),
    )

    render(<App />)

    await waitFor(() => expect(screen.getByRole('navigation', { name: 'Research workspace' })).toBeVisible())
    expect(screen.getByRole('link', { name: 'Overview' })).toBeVisible()
    expect(screen.getByRole('link', { name: 'Participants' })).toBeVisible()
    expect(screen.getByRole('link', { name: 'Compare' })).toBeVisible()
    expect(screen.getByRole('link', { name: 'Exports' })).toBeVisible()
    expect(screen.queryByRole('link', { name: 'Operations' })).not.toBeInTheDocument()

    await userEvent.setup().click(screen.getByRole('button', { name: 'Menu' }))
    const mobileControls = screen.getByRole('region', { name: 'Mobile workspace controls' })
    expect(within(mobileControls).getByLabelText('Mobile workspace')).toBeVisible()
    expect(within(mobileControls).getByRole('button', { name: 'Sign out' })).toBeVisible()
  })

  it('keeps an unauthenticated invitation route visible and removes its token from the address bar', async () => {
    window.history.replaceState({}, '', '/accept-invitation?token=one-time-token')
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const target = String(input)
        if (target.endsWith('/api/runtime')) return Promise.resolve(json(runtime))
        if (target.endsWith('/api/auth/me')) return Promise.resolve(json({ detail: 'not authenticated' }, 401))
        return Promise.resolve(json({ detail: 'not found' }, 404))
      }),
    )

    render(<App />)

    await waitFor(() => expect(screen.getByRole('heading', { name: 'Accept your invitation' })).toBeVisible())
    expect(window.location.pathname).toBe('/accept-invitation')
    expect(window.location.search).toBe('')
  })

  it('clears an accepted existing-account invitation token before a later route mount', async () => {
    window.history.replaceState({}, '', '/accept-invitation?token=existing-account-token')
    const fetch = vi.fn((input: RequestInfo | URL) => {
      const target = String(input)
      if (target.endsWith('/api/runtime')) return Promise.resolve(json(runtime))
      if (target.endsWith('/api/auth/me')) return Promise.resolve(json({ detail: 'not authenticated' }, 401))
      if (target.endsWith('/api/invitations/accept')) return Promise.resolve(json({
        account_created: false,
        requires_login: true,
        email: 'existing@example.test',
        enrollment_id: null,
        participant_code: null,
        csrf_token: null,
      }))
      return Promise.resolve(json({ detail: 'not found' }, 404))
    })
    vi.stubGlobal('fetch', fetch)

    const first = render(<App />)
    await screen.findByRole('heading', { name: 'Accept your invitation' })
    await userEvent.setup().click(screen.getByRole('button', { name: 'Accept invitation' }))
    expect(await screen.findByText('Sign in with existing@example.test to continue.')).toBeVisible()
    first.unmount()

    window.history.replaceState({}, '', '/accept-invitation')
    render(<App />)
    await screen.findByRole('heading', { name: 'Accept your invitation' })
    await userEvent.setup().click(screen.getByRole('button', { name: 'Accept invitation' }))

    const message = await screen.findByText('This invitation link is incomplete or has already been removed from this page.')
    const alert = message.closest('[role="alert"]')
    expect(alert).not.toBeNull()
    expect(alert).toHaveTextContent('incomplete or has already been removed')
    expect(fetch).toHaveBeenCalledWith('/api/invitations/accept', expect.anything())
  })

  it('keeps a participant selected when coverage navigation carries its coded id in the route query', async () => {
    window.history.replaceState({}, '', '/research/participants?participant=participant-2')
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const target = String(input)
        if (target.endsWith('/api/runtime')) return Promise.resolve(json(runtime))
        if (target.endsWith('/api/auth/me')) return Promise.resolve(json({
          id: 'user-1', email: 'researcher@example.test', participant_id: null, csrf_token: 'csrf', roles: [{ role: 'researcher', study_id: 'study-1', study_code: 'DEMO' }],
        }))
        if (target.endsWith('/api/research/studies/study-1/participants')) return Promise.resolve(json([
          { id: 'participant-1', participant_code: 'P-001' },
          { id: 'participant-2', participant_code: 'P-002' },
        ]))
        return Promise.resolve(json({ detail: 'not found' }, 404))
      }),
    )

    render(<App />)

    await waitFor(() => expect(screen.getByRole('button', { name: 'P-002' })).toHaveAttribute('aria-pressed', 'true'))
  })

  it('keeps an invitation route available to an authenticated matching account', async () => {
    window.history.replaceState({}, '', '/accept-invitation?token=authenticated-token')
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const target = String(input)
        if (target.endsWith('/api/runtime')) return Promise.resolve(json(runtime))
        if (target.endsWith('/api/auth/me')) return Promise.resolve(json({
          id: 'user-1', email: 'existing@example.test', participant_id: null, csrf_token: 'csrf', roles: [{ role: 'admin', study_id: null, study_code: null }],
        }))
        return Promise.resolve(json({ detail: 'not found' }, 404))
      }),
    )

    render(<App />)

    await expect(screen.findByRole('heading', { name: 'Accept your invitation' })).resolves.toBeVisible()
  })

  it('refreshes an authenticated accepted invitation even when the API retains the existing CSRF token', async () => {
    window.history.replaceState({}, '', '/accept-invitation?token=authenticated-token')
    let meCalls = 0
    const fetch = vi.fn((input: RequestInfo | URL) => {
      const target = String(input)
      if (target.endsWith('/api/runtime')) return Promise.resolve(json(runtime))
      if (target.endsWith('/api/auth/me')) {
        meCalls += 1
        return Promise.resolve(json(meCalls === 1
          ? { id: 'user-1', email: 'existing@example.test', participant_id: null, csrf_token: 'existing-csrf', roles: [{ role: 'admin', study_id: null, study_code: null }] }
          : { id: 'user-1', email: 'existing@example.test', participant_id: null, csrf_token: 'refreshed-csrf', roles: [{ role: 'researcher', study_id: 'study-1', study_code: 'DEMO' }] },
        ))
      }
      if (target.endsWith('/api/invitations/accept')) return Promise.resolve(json({
        account_created: false, requires_login: false, email: 'existing@example.test', enrollment_id: null, participant_code: null, csrf_token: null,
      }))
      if (target.endsWith('/api/research/studies/study-1/participants')) return Promise.resolve(json([]))
      return Promise.resolve(json({ detail: 'not found' }, 404))
    })
    vi.stubGlobal('fetch', fetch)

    render(<App />)
    await screen.findByRole('heading', { name: 'Accept your invitation' })
    await userEvent.setup().click(screen.getByRole('button', { name: 'Accept invitation' }))

    await waitFor(() => expect(meCalls).toBe(2))
    expect(await screen.findByRole('navigation', { name: 'Research workspace' })).toBeVisible()
    expect(fetch).toHaveBeenCalledWith('/api/invitations/accept', expect.objectContaining({ headers: expect.any(Headers) }))
  })

  it('keeps sign-in blocked with a retry when server-side sign-out cannot be confirmed', async () => {
    let logoutAttempts = 0
    vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
      const target = String(input)
      if (target.endsWith('/api/runtime')) return Promise.resolve(json(runtime))
      if (target.endsWith('/api/auth/me')) return Promise.resolve(json({
        id: 'admin-1', email: 'admin@example.test', participant_id: null, csrf_token: 'admin-csrf', roles: [{ role: 'admin', study_id: null, study_code: null }],
      }))
      if (target.endsWith('/api/auth/logout')) {
        logoutAttempts += 1
        return logoutAttempts === 1 ? Promise.reject(new TypeError('offline')) : Promise.resolve(new Response(null, { status: 204 }))
      }
      return Promise.resolve(json([]))
    }))

    render(<App />)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Sign out' }))

    const message = await screen.findByText(/Sign-out could not be confirmed/)
    const alert = message.closest('[role="alert"]')
    expect(alert).not.toBeNull()
    expect(alert).toHaveTextContent('Sign-out could not be confirmed')
    expect(screen.getByRole('button', { name: 'Sign in' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Retry sign out' }))

    await waitFor(() => expect(screen.getByRole('button', { name: 'Sign in' })).toBeEnabled())
    expect(logoutAttempts).toBe(2)
  })

  it('returns a different signed-in account to its retained invitation', async () => {
    window.history.replaceState({}, '', '/accept-invitation?token=return-to-invitation')
    vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
      const target = String(input)
      if (target.endsWith('/api/runtime')) return Promise.resolve(json(runtime))
      if (target.endsWith('/api/auth/me')) return Promise.resolve(json({
        id: 'admin-1', email: 'admin@example.test', participant_id: null, csrf_token: 'admin-csrf', roles: [{ role: 'admin', study_id: null, study_code: null }],
      }))
      if (target.endsWith('/api/auth/logout')) return Promise.resolve(new Response(null, { status: 204 }))
      if (target.endsWith('/api/auth/login')) return Promise.resolve(json({
        id: 'researcher-1', email: 'researcher@example.test', participant_id: null, csrf_token: 'researcher-csrf', roles: [{ role: 'researcher', study_id: 'study-1', study_code: 'DEMO' }],
      }))
      if (target.endsWith('/api/research/studies/study-1/participants')) return Promise.resolve(json([]))
      return Promise.resolve(json([]))
    }))

    render(<App />)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Sign out to use another account' }))
    await user.type(screen.getByLabelText('Email address'), 'researcher@example.test')
    await user.type(screen.getByLabelText('Password'), 'fieldwork-demo-only')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByRole('heading', { name: 'Accept your invitation' })).toBeVisible()
    expect(window.location.pathname).toBe('/accept-invitation')
    expect(screen.getByRole('navigation', { name: 'Research workspace' })).toBeVisible()
  })

  it('does not save an export response that resolves after sign-out', async () => {
    window.history.replaceState({}, '', '/research/exports')
    let resolveDownload: ((response: Response) => void) | undefined
    const pendingDownload = new Promise<Response>((resolve) => { resolveDownload = resolve })
    const originalCreateObjectURL = Object.getOwnPropertyDescriptor(URL, 'createObjectURL')
    const originalRevokeObjectURL = Object.getOwnPropertyDescriptor(URL, 'revokeObjectURL')
    const createObjectURL = vi.fn().mockReturnValue('blob:late-export')
    Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: createObjectURL })
    Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: vi.fn() })
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
      const target = String(input)
      if (target.endsWith('/api/runtime')) return Promise.resolve(json(runtime))
      if (target.endsWith('/api/auth/me')) return Promise.resolve(json({
        id: 'researcher-1', email: 'researcher@example.test', participant_id: null, csrf_token: 'researcher-csrf', roles: [{ role: 'researcher', study_id: 'study-1', study_code: 'DEMO' }],
      }))
      if (target.endsWith('/api/auth/logout')) return Promise.resolve(new Response(null, { status: 204 }))
      if (target.endsWith('/api/research/exports/export-1/download')) return pendingDownload
      if (target.endsWith('/api/research/studies/study-1/exports')) return Promise.resolve(json([{
        id: 'export-1', study_id: 'study-1', requested_start_date: '2026-03-08', requested_end_date: '2026-03-08', measures: ['steps'], resolution: 'daily', participant_count: 1, status: 'succeeded', attempt_count: 1, max_attempts: 3, created_at: '2026-03-08T20:00:00Z', completed_at: '2026-03-08T20:01:00Z', failure_code: null, failure_detail: null, warnings: [], result_counts: {},
      }]))
      return Promise.resolve(json([]))
    }))

    try {
      render(<App />)
      const user = userEvent.setup()
      await user.click(await screen.findByRole('button', { name: 'Download export' }))
      await user.click(screen.getByRole('button', { name: 'Sign out' }))
      await screen.findByRole('heading', { name: 'Sign in' })
      await act(async () => { resolveDownload?.(new Response('private-export', { headers: { 'Content-Type': 'application/zip' } })) })

      expect(createObjectURL).not.toHaveBeenCalled()
    } finally {
      if (originalCreateObjectURL) Object.defineProperty(URL, 'createObjectURL', originalCreateObjectURL)
      else delete (URL as { createObjectURL?: unknown }).createObjectURL
      if (originalRevokeObjectURL) Object.defineProperty(URL, 'revokeObjectURL', originalRevokeObjectURL)
      else delete (URL as { revokeObjectURL?: unknown }).revokeObjectURL
    }
  })

  it('keeps a visible invitation continuation for a new account after wrong-account sign-out', async () => {
    window.history.replaceState({}, '', '/accept-invitation?token=new-account-invitation')
    vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
      const target = String(input)
      if (target.endsWith('/api/runtime')) return Promise.resolve(json(runtime))
      if (target.endsWith('/api/auth/me')) return Promise.resolve(json({
        id: 'admin-1', email: 'admin@example.test', participant_id: null, csrf_token: 'admin-csrf', roles: [{ role: 'admin', study_id: null, study_code: null }],
      }))
      if (target.endsWith('/api/auth/logout')) return Promise.resolve(new Response(null, { status: 204 }))
      return Promise.resolve(json([]))
    }))

    render(<App />)
    await userEvent.setup().click(await screen.findByRole('button', { name: 'Sign out to use another account' }))

    expect(await screen.findByRole('button', { name: 'Continue invitation' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Sign in' })).toBeEnabled()
  })

  it('keeps invitation account creation gated if history returns to the scrubbed route during logout', async () => {
    window.history.replaceState({}, '', '/accept-invitation?token=pending-invitation')
    let resolveLogout: ((response: Response) => void) | undefined
    const pendingLogout = new Promise<Response>((resolve) => { resolveLogout = resolve })
    const acceptInvitation = vi.fn()
    vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
      const target = String(input)
      if (target.endsWith('/api/runtime')) return Promise.resolve(json(runtime))
      if (target.endsWith('/api/auth/me')) return Promise.resolve(json({
        id: 'admin-1', email: 'admin@example.test', participant_id: null, csrf_token: 'admin-csrf', roles: [{ role: 'admin', study_id: null, study_code: null }],
      }))
      if (target.endsWith('/api/auth/logout')) return pendingLogout
      if (target.endsWith('/api/invitations/accept')) return acceptInvitation()
      return Promise.resolve(json([]))
    }))

    render(<App />)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Sign out to use another account' }))
    await act(async () => {
      window.history.replaceState({}, '', '/accept-invitation')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })

    const message = screen.getByText('Confirming sign-out with the server before another account can sign in.')
    const alert = message.closest('[role="alert"]')
    expect(alert).not.toBeNull()
    expect(alert).toHaveTextContent('Confirming sign-out')
    expect(screen.queryByRole('button', { name: 'Accept invitation' })).not.toBeInTheDocument()
    expect(acceptInvitation).not.toHaveBeenCalled()
    await act(async () => { resolveLogout?.(new Response(null, { status: 204 })) })
  })

  it('does not restore a workspace from an invitation refresh body after sign-out begins', async () => {
    window.history.replaceState({}, '', '/accept-invitation?token=streamed-refresh')
    const oldUser = {
      id: 'old-user', email: 'old@example.test', participant_id: null, csrf_token: 'old-csrf',
      roles: [{ role: 'researcher', study_id: 'study', study_code: 'DEMO' }],
    }
    const refresh = streamedJson()
    const bodyRead = vi.spyOn(refresh.response, 'json')
    const logout = deferred<Response>()
    let meReads = 0
    vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
      const target = String(input)
      if (target.endsWith('/api/runtime')) return Promise.resolve(json(runtime))
      if (target.endsWith('/api/auth/me')) {
        meReads += 1
        return Promise.resolve(meReads === 1 ? json(oldUser) : refresh.response)
      }
      if (target.endsWith('/api/invitations/accept')) return Promise.resolve(json({
        account_created: false, requires_login: false, email: oldUser.email, enrollment_id: null, participant_code: null, csrf_token: null,
      }))
      if (target.endsWith('/api/auth/logout')) return logout.promise
      return Promise.resolve(json([]))
    }))

    render(<App />)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Accept invitation' }))
    await waitFor(() => expect(bodyRead).toHaveBeenCalledOnce())
    await user.click(screen.getByRole('button', { name: 'Sign out' }))
    const message = screen.getByText('Confirming sign-out with the server before another account can sign in.')
    const alert = message.closest('[role="alert"]')
    expect(alert).not.toBeNull()
    expect(alert).toHaveTextContent('Confirming sign-out')

    await act(async () => { refresh.finish(oldUser) })
    expect(screen.queryByRole('navigation', { name: 'Research workspace' })).not.toBeInTheDocument()
    expect(alert).toHaveTextContent('Confirming sign-out')
    await act(async () => { logout.resolve(new Response(null, { status: 204 })) })
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeVisible()
    expect(screen.queryByRole('navigation', { name: 'Research workspace' })).not.toBeInTheDocument()
  })

  it('serializes pending sign-in and invitation acceptance across history navigation', async () => {
    window.history.replaceState({}, '', '/accept-invitation?token=serialized-invitation')
    const oldUser = {
      id: 'old-user', email: 'old@example.test', participant_id: null, csrf_token: 'old-csrf',
      roles: [{ role: 'admin', study_id: null, study_code: null }],
    }
    const login = deferred<Response>()
    const acceptInvitation = vi.fn(() => deferred<Response>().promise)
    const loginCall = vi.fn(() => login.promise)
    vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL) => {
      const target = String(input)
      if (target.endsWith('/api/runtime')) return Promise.resolve(json(runtime))
      if (target.endsWith('/api/auth/me')) return Promise.resolve(json(oldUser))
      if (target.endsWith('/api/auth/logout')) return Promise.resolve(new Response(null, { status: 204 }))
      if (target.endsWith('/api/auth/login')) return loginCall()
      if (target.endsWith('/api/invitations/accept')) return acceptInvitation()
      return Promise.resolve(json([]))
    }))

    render(<App />)
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Sign out to use another account' }))
    await screen.findByRole('button', { name: 'Continue invitation' })
    await user.type(screen.getByLabelText('Email address'), 'other@example.test')
    await user.type(screen.getByLabelText('Password'), 'other-account-password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(loginCall).toHaveBeenCalledOnce()
    await act(async () => {
      window.history.replaceState({}, '', '/accept-invitation')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    const accept = await screen.findByRole('button', { name: 'Accept invitation' })
    expect(accept).toBeDisabled()
    await user.click(accept)
    expect(acceptInvitation).not.toHaveBeenCalled()
  })

  it('waits for a pending invitation cookie mutation and revokes the resulting session before enabling sign-in', async () => {
    window.history.replaceState({}, '', '/accept-invitation?token=logout-overlap')
    const admin = {
      id: 'admin', email: 'admin@example.test', participant_id: null, csrf_token: 'admin-token',
      roles: [{ role: 'admin', study_id: null, study_code: null }],
    }
    const invited = {
      id: 'invited', email: 'invited@example.test', participant_id: null, csrf_token: 'invited-token',
      roles: [{ role: 'researcher', study_id: 'study', study_code: 'DEMO' }],
    }
    const acceptance = deferred<void>()
    let cookie: 'admin' | 'invited' | null = 'admin'
    const logoutCsrf: string[] = []
    vi.stubGlobal('fetch', vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const target = String(input)
      if (target.endsWith('/api/runtime')) return Promise.resolve(json(runtime))
      if (target.endsWith('/api/auth/me')) {
        if (cookie === 'admin') return Promise.resolve(json(admin))
        if (cookie === 'invited') return Promise.resolve(json(invited))
        return Promise.resolve(json({ detail: 'not authenticated' }, 401))
      }
      if (target.endsWith('/api/invitations/accept')) {
        return acceptance.promise.then(() => {
          cookie = 'invited'
          return json({ account_created: true, requires_login: false, email: invited.email, enrollment_id: null, participant_code: null, csrf_token: invited.csrf_token })
        })
      }
      if (target.endsWith('/api/auth/logout')) {
        const csrf = new Headers(init?.headers).get('X-CSRF-Token')
        if (csrf) logoutCsrf.push(csrf)
        const expected = cookie === 'admin' ? admin.csrf_token : cookie === 'invited' ? invited.csrf_token : null
        if (csrf !== expected) return Promise.resolve(json({ detail: 'invalid CSRF' }, 403))
        cookie = null
        return Promise.resolve(new Response(null, { status: 204 }))
      }
      return Promise.resolve(json([]))
    }))

    render(<App />)
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText(/Password/), 'new-invited-account-password')
    await user.click(screen.getByRole('button', { name: 'Accept invitation' }))
    await user.click(screen.getByRole('button', { name: 'Sign out' }))

    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeDisabled()
    await act(async () => { acceptance.resolve() })
    await waitFor(() => expect(cookie).toBeNull())
    expect(screen.getByRole('button', { name: 'Sign in' })).toBeEnabled()
    expect(logoutCsrf).toContain(invited.csrf_token)
  })
})

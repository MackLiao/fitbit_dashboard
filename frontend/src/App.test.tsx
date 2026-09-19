import { render, screen, waitFor, within } from '@testing-library/react'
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

afterEach(() => {
  vi.unstubAllGlobals()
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

    expect(await screen.findByRole('alert')).toHaveTextContent('incomplete or has already been removed')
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
})

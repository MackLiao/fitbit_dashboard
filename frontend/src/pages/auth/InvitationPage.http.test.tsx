import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { ApiClient } from '../../api/client'
import { createFieldworkApi } from '../../api/fieldwork'
import { ThemeProvider } from '../../design/Theme'

import { InvitationPage } from './InvitationPage'

const invitationPasswordDetail = 'A new invited account requires a password of at least 12 characters.'
const genericValidationMessage = 'Please correct the highlighted fields and try again.'
const invitationToken = 'synthetic-isolated-invitation-token'

function jsonResponse(status: number, payload: unknown): Response {
  return new Response(JSON.stringify(payload), { status, headers: { 'Content-Type': 'application/json' } })
}

async function submitInvitation({
  status,
  payload,
  passwordValue,
  signedIn = false,
}: {
  status: number
  payload: unknown
  passwordValue: string
  signedIn?: boolean
}) {
  const fetchImpl = vi.fn().mockResolvedValue(jsonResponse(status, payload))
  const onUnauthorized = vi.fn()
  const api = createFieldworkApi(new ApiClient({ fetchImpl, onUnauthorized }))
  render(
    <ThemeProvider>
      <InvitationPage
        token={invitationToken}
        signedIn={signedIn}
        onAccept={(password) => api.acceptInvitation(invitationToken, password)}
        onSignIn={vi.fn()}
      />
    </ThemeProvider>,
  )

  const password = screen.getByLabelText(/Password/, { selector: 'input' })
  const user = userEvent.setup()
  if (passwordValue) await user.type(password, passwordValue)
  await user.click(screen.getByRole('button', { name: 'Accept invitation' }))

  return { fetchImpl, onUnauthorized, password }
}

function describedByAlert(password: HTMLElement, message: string): void {
  const alert = screen.getByText(message).closest('[role="alert"]')
  expect(alert).not.toBeNull()
  expect(password).toHaveAttribute('aria-invalid', 'true')
  expect(password.getAttribute('aria-describedby')?.split(/\s+/)).toContain(alert?.id)
}

describe('InvitationPage HTTP validation boundary', () => {
  it.each([
    ['a missing new-account password', ''],
    ['a short new-account password', 'short'],
  ])('associates %s through ApiClient and FieldworkApi', async (_label, passwordValue) => {
    const { fetchImpl, password } = await submitInvitation({
      status: 422,
      payload: { detail: invitationPasswordDetail },
      passwordValue,
    })

    await screen.findByText(genericValidationMessage)
    describedByAlert(password, genericValidationMessage)
    expect(screen.queryByText(invitationPasswordDetail)).not.toBeInTheDocument()
    expect(fetchImpl).toHaveBeenCalledOnce()
    expect(String(fetchImpl.mock.calls[0]?.[0])).toBe('/api/invitations/accept')
    const request = fetchImpl.mock.calls[0]?.[1]
    expect(request).toEqual(expect.objectContaining({ credentials: 'include', method: 'POST' }))
    expect(JSON.parse(String(request?.body))).toEqual({ token: invitationToken, password: passwordValue || null })
  })

  it('preserves the existing-account 401 password association through the same client path', async () => {
    const { onUnauthorized, password } = await submitInvitation({
      status: 401,
      payload: { detail: 'password verification failed' },
      passwordValue: 'wrong-existing-password',
    })

    const message = 'Sign in or enter the existing account password to accept this invitation.'
    await screen.findByText(message)
    describedByAlert(password, message)
    expect(onUnauthorized).not.toHaveBeenCalled()
  })

  it.each([
    ['an unrelated token schema error', 422, { detail: [{ type: 'string_too_short', loc: ['body', 'token'], msg: 'String too short' }] }, false, genericValidationMessage],
    ['an inactive account rejection', 403, { detail: 'This account is inactive.' }, false, 'You do not have permission for that action.'],
    ['a signed-in new-account password response', 422, { detail: invitationPasswordDetail }, true, genericValidationMessage],
  ])('keeps %s at form level', async (_label, status, payload, signedIn, message) => {
    const { password } = await submitInvitation({ status, payload, passwordValue: 'valid-example-password', signedIn })

    await screen.findByText(message)
    expect(password).not.toHaveAttribute('aria-invalid', 'true')
    expect(password).not.toHaveAttribute('aria-describedby')
  })

  it('keeps a network failure from the real client at form level', async () => {
    const fetchImpl = vi.fn().mockRejectedValue(new TypeError('synthetic disconnected transport'))
    const api = createFieldworkApi(new ApiClient({ fetchImpl }))
    render(
      <ThemeProvider>
        <InvitationPage
          token={invitationToken}
          signedIn={false}
          onAccept={(password) => api.acceptInvitation(invitationToken, password)}
          onSignIn={vi.fn()}
        />
      </ThemeProvider>,
    )

    const password = screen.getByLabelText(/Password/, { selector: 'input' })
    await userEvent.setup().click(screen.getByRole('button', { name: 'Accept invitation' }))

    await screen.findByText('The local service could not be reached. Check that it is running.')
    expect(password).not.toHaveAttribute('aria-invalid', 'true')
    expect(password).not.toHaveAttribute('aria-describedby')
  })
})

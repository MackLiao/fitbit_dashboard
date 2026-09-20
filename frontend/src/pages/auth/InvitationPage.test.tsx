import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { ApiError, INVITATION_PASSWORD_VALIDATION_CODE } from '../../api/client'
import { ThemeProvider } from '../../design/Theme'

import { InvitationPage } from './InvitationPage'

describe('InvitationPage', () => {
  it('associates a classified new-account password validation failure with the password field', async () => {
    const user = userEvent.setup()
    const message = 'A new invited account requires a password of at least 12 characters.'
    render(
      <ThemeProvider>
        <InvitationPage
          token="synthetic-token"
          signedIn={false}
          onAccept={vi.fn().mockRejectedValue(new ApiError(422, message, INVITATION_PASSWORD_VALIDATION_CODE))}
          onSignIn={vi.fn()}
        />
      </ThemeProvider>,
    )

    const password = screen.getByLabelText(/Password/, { selector: 'input' })
    await user.type(password, 'short')
    await user.click(screen.getByRole('button', { name: 'Accept invitation' }))

    expect(await screen.findByText(message)).toBeVisible()
    expect(password).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByText('Check the password.')).toBeVisible()
    expect(screen.queryByText('Choose a password with at least 12 characters.')).not.toBeInTheDocument()
    const description = (password.getAttribute('aria-describedby') ?? '')
      .split(/\s+/)
      .filter(Boolean)
      .map((id) => document.getElementById(id)?.textContent)
      .join(' ')
    expect(description).toContain(message)
  })

  it('associates the known unauthenticated existing-account password rejection with the password field', async () => {
    const user = userEvent.setup()
    const message = 'Sign in or enter the existing account password to accept this invitation.'
    render(<ThemeProvider><InvitationPage token="synthetic-token" signedIn={false} onAccept={vi.fn().mockRejectedValue(new ApiError(401, message))} onSignIn={vi.fn()} /></ThemeProvider>)

    const password = screen.getByLabelText(/Password/, { selector: 'input' })
    await user.type(password, 'wrong-existing-password')
    await user.click(screen.getByRole('button', { name: 'Accept invitation' }))

    expect(await screen.findByText(message)).toBeVisible()
    expect(password).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByText('Check the password.')).toBeVisible()
    expect(screen.queryByText('Choose a password with at least 12 characters.')).not.toBeInTheDocument()
    const description = (password.getAttribute('aria-describedby') ?? '')
      .split(/\s+/)
      .filter(Boolean)
      .map((id) => document.getElementById(id)?.textContent)
      .join(' ')
    expect(description).toContain(message)
  })

  it('keeps an incomplete invitation error at form level', async () => {
    const user = userEvent.setup()
    render(<ThemeProvider><InvitationPage token={null} signedIn={false} onAccept={vi.fn()} onSignIn={vi.fn()} /></ThemeProvider>)

    const password = screen.getByLabelText(/Password/, { selector: 'input' })
    await user.click(screen.getByRole('button', { name: 'Accept invitation' }))

    expect(await screen.findByText('This invitation link is incomplete or has already been removed from this page.')).toBeVisible()
    expect(password).not.toHaveAttribute('aria-invalid', 'true')
    expect(password).not.toHaveAttribute('aria-describedby')
  })

  it('keeps a network invitation error at form level', async () => {
    const user = userEvent.setup()
    render(<ThemeProvider><InvitationPage token="synthetic-token" signedIn={false} onAccept={vi.fn().mockRejectedValue(new ApiError(0, 'The local service could not be reached. Check that it is running.'))} onSignIn={vi.fn()} /></ThemeProvider>)

    const password = screen.getByLabelText(/Password/, { selector: 'input' })
    await user.click(screen.getByRole('button', { name: 'Accept invitation' }))

    expect(await screen.findByText('The local service could not be reached. Check that it is running.')).toBeVisible()
    expect(password).not.toHaveAttribute('aria-invalid', 'true')
    expect(password).not.toHaveAttribute('aria-describedby')
  })

  it('keeps a signed-in invitation rejection at form level', async () => {
    const user = userEvent.setup()
    const message = 'Sign in or enter the existing account password to accept this invitation.'
    render(<ThemeProvider><InvitationPage token="synthetic-token" signedIn onAccept={vi.fn().mockRejectedValue(new ApiError(401, message))} onSignIn={vi.fn()} /></ThemeProvider>)

    const password = screen.getByLabelText(/Password/, { selector: 'input' })
    await user.click(screen.getByRole('button', { name: 'Accept invitation' }))

    expect(await screen.findByText(message)).toBeVisible()
    expect(password).not.toHaveAttribute('aria-invalid', 'true')
    expect(password).not.toHaveAttribute('aria-describedby')
  })
})

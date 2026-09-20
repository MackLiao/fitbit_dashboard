import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../api/client'
import { ThemeProvider } from '../../design/Theme'

import { LoginPage } from './LoginPage'

describe('LoginPage', () => {
  it('shows the safe invalid-credentials message after a failed sign-in', async () => {
    const user = userEvent.setup()
    const onLogin = vi.fn().mockRejectedValue(new ApiError(401, 'Email or password was not accepted.'))
    render(<ThemeProvider><LoginPage onLogin={onLogin} /></ThemeProvider>)

    await user.type(screen.getByLabelText('Email address'), 'person@example.test')
    await user.type(screen.getByLabelText('Password'), 'wrong-password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    const message = await screen.findByText('Email or password was not accepted.')
    const alert = message.closest('[role="alert"]')
    expect(alert).not.toBeNull()
    expect(alert).toHaveTextContent('Email or password was not accepted.')
    for (const name of ['Email address', 'Password']) {
      const field = screen.getByLabelText(name)
      expect(field).toHaveAttribute('aria-invalid', 'true')
      const description = (field.getAttribute('aria-describedby') ?? '')
        .split(/\s+/)
        .filter(Boolean)
        .map((id) => document.getElementById(id)?.textContent)
        .join(' ')
      expect(description).toContain('Email or password was not accepted.')
    }
    expect(screen.queryByText('wrong-password')).not.toBeInTheDocument()
  })

  it('keeps an account-state sign-in error at form level', async () => {
    const user = userEvent.setup()
    render(<ThemeProvider><LoginPage onLogin={vi.fn().mockRejectedValue(new ApiError(403, 'This account is inactive.'))} /></ThemeProvider>)

    await user.type(screen.getByLabelText('Email address'), 'person@example.test')
    await user.type(screen.getByLabelText('Password'), 'correct-password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByText('This account is inactive.')).toBeVisible()
    expect(screen.getByLabelText('Email address')).not.toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByLabelText('Password')).not.toHaveAttribute('aria-invalid', 'true')
  })
})

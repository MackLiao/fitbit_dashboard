import { useState } from 'react'
import type { FormEvent } from 'react'

import { ApiError } from '../../api/client'

export function LoginPage({
  onLogin,
  signOutNotice = null,
  onRetrySignOut,
  onContinueInvitation,
  accountOperationPending = false,
}: {
  onLogin: (email: string, password: string) => Promise<void>
  signOutNotice?: { message: string; retryable: boolean } | null
  onRetrySignOut?: () => void
  onContinueInvitation?: () => void
  accountOperationPending?: boolean
}) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (signOutNotice) return
    setPending(true)
    setError(null)
    try {
      await onLogin(email, password)
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : 'Sign-in could not be completed.')
    } finally {
      setPending(false)
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-card" aria-labelledby="sign-in-title">
        <div className="wordmark auth-wordmark"><span aria-hidden="true">▦</span> Fieldwork</div>
        <p className="eyebrow">Local research workspace</p>
        <h1 id="sign-in-title">Sign in</h1>
        <p>Use an invited Fieldwork account to access the local demonstration.</p>
        {signOutNotice ? <section className="form-error sign-out-notice" role="alert"><p>{signOutNotice.message}</p>{signOutNotice.retryable && onRetrySignOut ? <button className="button button-secondary" type="button" onClick={onRetrySignOut}>Retry sign out</button> : null}</section> : null}
        {!signOutNotice && accountOperationPending ? <p role="status">Finishing the current account action before another account can be used.</p> : null}
        {!signOutNotice && onContinueInvitation ? <section className="invite-continuation" role="status"><p>Return to the invitation to create a new account or confirm access with an existing invited account.</p><button className="button button-secondary" type="button" onClick={onContinueInvitation} disabled={pending || accountOperationPending}>Continue invitation</button></section> : null}
        <form onSubmit={submit} noValidate>
          <label htmlFor="login-email">Email address</label>
          <input id="login-email" type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} required disabled={Boolean(signOutNotice) || accountOperationPending} />
          <label htmlFor="login-password">Password</label>
          <input id="login-password" type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} required disabled={Boolean(signOutNotice) || accountOperationPending} />
          {error ? <p className="form-error" role="alert">{error}</p> : null}
          <button className="button" type="submit" disabled={pending || Boolean(signOutNotice) || accountOperationPending}>{pending ? 'Signing in…' : 'Sign in'}</button>
        </form>
        <p className="auth-note">Synthetic demonstration accounts may be listed in the local setup instructions.</p>
      </section>
    </main>
  )
}

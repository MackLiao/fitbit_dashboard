import { useState } from 'react'
import type { FormEvent } from 'react'

import { ApiError } from '../../api/client'

export function LoginPage({ onLogin }: { onLogin: (email: string, password: string) => Promise<void> }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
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
        <form onSubmit={submit} noValidate>
          <label htmlFor="login-email">Email address</label>
          <input id="login-email" type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} required />
          <label htmlFor="login-password">Password</label>
          <input id="login-password" type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} required />
          {error ? <p className="form-error" role="alert">{error}</p> : null}
          <button className="button" type="submit" disabled={pending}>{pending ? 'Signing in…' : 'Sign in'}</button>
        </form>
        <p className="auth-note">Synthetic demonstration accounts may be listed in the local setup instructions.</p>
      </section>
    </main>
  )
}

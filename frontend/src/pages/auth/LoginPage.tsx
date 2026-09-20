import { Button, InlineNotification, PasswordInput, TextInput } from '@carbon/react'
import { useId, useState } from 'react'
import type { FormEvent } from 'react'

import { ApiError } from '../../api/client'
import { Fieldmark } from '../../components/Fieldmark'
import { ThemeControl } from '../../design/Theme'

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
  const [credentialError, setCredentialError] = useState(false)
  const credentialErrorId = `fieldwork-login-credentials-${useId().replace(/:/g, '')}`

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (signOutNotice) return
    setPending(true)
    setError(null)
    setCredentialError(false)
    try {
      await onLogin(email, password)
    } catch (reason) {
      setCredentialError(reason instanceof ApiError && reason.status === 401)
      setError(reason instanceof ApiError ? reason.message : 'Sign-in could not be completed.')
    } finally {
      setPending(false)
    }
  }

  return (
    <main className="auth-page">
      <div className="auth-theme"><ThemeControl id="login-theme" /></div>
      <section className="auth-card" aria-labelledby="sign-in-title">
        <div className="wordmark auth-wordmark"><Fieldmark /> <span>Fieldwork</span></div>
        <p className="eyebrow">Local research workspace</p>
        <h1 id="sign-in-title">Sign in</h1>
        <p>Use an invited Fieldwork account to access the local demonstration.</p>
        {signOutNotice ? <section className="sign-out-notice"><InlineNotification kind="warning" role="alert" hideCloseButton title="Account action needs attention" subtitle={signOutNotice.message} />{signOutNotice.retryable && onRetrySignOut ? <Button kind="tertiary" size="sm" type="button" onClick={onRetrySignOut}>Retry sign out</Button> : null}</section> : null}
        {!signOutNotice && accountOperationPending ? <p role="status">Finishing the current account action before another account can be used.</p> : null}
        {!signOutNotice && onContinueInvitation ? <section className="invite-continuation" role="status"><p>Return to the invitation to create a new account or confirm access with an existing invited account.</p><Button kind="tertiary" size="sm" type="button" onClick={onContinueInvitation} disabled={pending || accountOperationPending}>Continue invitation</Button></section> : null}
        <form onSubmit={submit} noValidate>
          <TextInput id="login-email" labelText="Email address" type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} required invalid={credentialError} invalidText="Check the email address and password." aria-describedby={credentialError ? credentialErrorId : undefined} disabled={Boolean(signOutNotice) || accountOperationPending} />
          <PasswordInput id="login-password" labelText="Password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} required invalid={credentialError} invalidText="Check the email address and password." aria-describedby={credentialError ? credentialErrorId : undefined} disabled={Boolean(signOutNotice) || accountOperationPending} />
          {error ? <InlineNotification id={credentialErrorId} kind="error" role="alert" hideCloseButton title="Sign-in could not be completed" subtitle={error} /> : null}
          <Button kind="primary" type="submit" disabled={pending || Boolean(signOutNotice) || accountOperationPending}>{pending ? 'Signing in…' : 'Sign in'}</Button>
        </form>
        <p className="auth-note">Synthetic demonstration accounts may be listed in the local setup instructions.</p>
      </section>
    </main>
  )
}

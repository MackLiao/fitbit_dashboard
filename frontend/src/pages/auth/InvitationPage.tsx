import { Button, InlineNotification, PasswordInput } from '@carbon/react'
import { useId, useState } from 'react'
import type { FormEvent } from 'react'

import { ApiError } from '../../api/client'
import { Fieldmark } from '../../components/Fieldmark'
import { ThemeControl } from '../../design/Theme'
import type { InvitationAcceptance } from '../../api/types'

function isUnauthenticatedPasswordError(reason: unknown, signedIn: boolean): boolean {
  if (signedIn || !(reason instanceof ApiError)) return false
  return (reason.status === 422 && /\bpassword\b/i.test(reason.message))
    || (reason.status === 401 && reason.message === 'Sign in or enter the existing account password to accept this invitation.')
}

export function InvitationPage({
  token,
  signedIn,
  onAccept,
  onSignIn,
  onSignOut,
  accountOperationPending = false,
  embedded = false,
}: {
  token: string | null
  signedIn: boolean
  onAccept: (password?: string) => Promise<InvitationAcceptance>
  onSignIn: () => void
  onSignOut?: () => void
  accountOperationPending?: boolean
  embedded?: boolean
}) {
  const [password, setPassword] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [passwordError, setPasswordError] = useState(false)
  const [result, setResult] = useState<InvitationAcceptance | null>(null)
  const passwordErrorId = `fieldwork-invitation-password-${useId().replace(/:/g, '')}`

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!token) {
      setPasswordError(false)
      setError('This invitation link is incomplete or has already been removed from this page.')
      return
    }
    setPending(true)
    setError(null)
    setPasswordError(false)
    try {
      setResult(await onAccept(password || undefined))
    } catch (reason) {
      setPasswordError(isUnauthenticatedPasswordError(reason, signedIn))
      setError(reason instanceof ApiError ? reason.message : 'The invitation could not be accepted.')
    } finally {
      setPending(false)
    }
  }

  const invitation = (
    <section className="auth-card" aria-labelledby="invite-title">
        <div className="wordmark auth-wordmark"><Fieldmark /> <span>Fieldwork</span></div>
        <p className="eyebrow">Invitation-only access</p>
        <h1 id="invite-title">Accept your invitation</h1>
        {result ? (
          <div className="invite-result" role="status">
            <strong>{result.account_created ? 'Your account is ready.' : 'Your invitation is accepted.'}</strong>
            <p>{result.requires_login ? `Sign in with ${result.email} to continue.` : `Signed in as ${result.email}.`}</p>
            {result.participant_code ? <p>Your study code is <code>{result.participant_code}</code>.</p> : null}
            {result.requires_login ? <Button type="button" onClick={onSignIn}>Go to sign in</Button> : null}
          </div>
        ) : (
          <>
            <p>{signedIn ? 'Accept this invitation with the account currently signed in. If it is not the invited account, sign out before continuing.' : 'For an existing invited account, enter its current password to accept this link, then sign in. For a new account, choose a password of at least 12 characters.'}</p>
            <form onSubmit={submit} noValidate>
              <PasswordInput id="invite-password" labelText={<>Password <span className="optional-label">{signedIn ? '(not needed while signed in)' : '(current password or new password)'}</span></>} autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} invalid={passwordError} invalidText="Choose a password with at least 12 characters." aria-describedby={passwordError ? passwordErrorId : undefined} disabled={accountOperationPending} />
              {error ? <InlineNotification id={passwordErrorId} kind="error" role="alert" hideCloseButton title="Invitation could not be accepted" subtitle={error} /> : null}
              {accountOperationPending ? <p role="status">Finishing the current account action before accepting this invitation.</p> : null}
              <Button type="submit" disabled={pending || accountOperationPending}>{pending ? 'Accepting…' : 'Accept invitation'}</Button>
              {signedIn && onSignOut ? <Button kind="tertiary" size="sm" type="button" onClick={onSignOut}>Sign out to use another account</Button> : null}
            </form>
          </>
        )}
    </section>
  )

  return embedded
    ? <section className="auth-page invitation-embedded">{invitation}</section>
    : <main className="auth-page"><div className="auth-theme"><ThemeControl id="invitation-theme" /></div>{invitation}</main>
}

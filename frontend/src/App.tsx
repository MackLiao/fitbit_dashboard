import { Button } from '@carbon/react'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { Dispatch, ReactNode, SetStateAction } from 'react'

import { ApiClient, ApiError } from './api/client'
import { ApiProvider } from './api/context'
import { createFieldworkApi } from './api/fieldwork'
import type { CurrentUser, RuntimeConfig } from './api/types'
import { AppShell } from './components/AppShell'
import { Fieldmark } from './components/Fieldmark'
import { ErrorState, LoadingState } from './components/State'
import { ThemeControl, ThemeProvider } from './design/Theme'
import { LoginPage } from './pages/auth/LoginPage'
import { InvitationPage } from './pages/auth/InvitationPage'
import { PatientContributePage } from './pages/patient/ContributePage'
import { PatientDataPage } from './pages/patient/DataPage'
import { PatientOverviewPage } from './pages/patient/OverviewPage'
import { PatientParticipationPage } from './pages/patient/ParticipationPage'
import { AdminOperationsPage } from './pages/admin/OperationsPage'
import { AdminPeoplePage } from './pages/admin/PeoplePage'
import { AdminStudiesPage } from './pages/admin/StudiesPage'
import { ResearchComparePage } from './pages/research/ComparePage'
import { ResearchExportsPage } from './pages/research/ExportsPage'
import { ResearchOverviewPage } from './pages/research/OverviewPage'
import { ResearchParticipantsPage } from './pages/research/ParticipantsPage'
import { ResearchScopeProvider } from './pages/research/ResearchScope'
import type { ResearchCompareSelection } from './pages/research/ResearchScope'

type WorkspaceKind = 'research' | 'patient' | 'admin'
type Workspace = { value: string; kind: WorkspaceKind; label: string; studyId?: string; studyCode?: string | null }
type LogoutState = { token: string | null; phase: 'pending' | 'failed'; error: string | null }
type CookieMutation = { id: number; settled: Promise<void>; settle: () => void }
type AccountOperation = { id: number; sessionEpoch: number; cookieMutation: CookieMutation }

let retainedInvitationToken: string | null = null

function createCookieMutation(id: number): CookieMutation {
  let resolve!: () => void
  return {
    id,
    settled: new Promise<void>((done) => { resolve = done }),
    settle: () => resolve(),
  }
}

function pathname(): string {
  return window.location.pathname || '/'
}

function locationPath(): string {
  return `${pathname()}${window.location.search}`
}

function captureInvitationToken(): string | null {
  if (pathname() !== '/accept-invitation') return retainedInvitationToken
  const candidate = new URLSearchParams(window.location.search).get('token')
  if (candidate) {
    retainedInvitationToken = candidate
    window.history.replaceState({}, '', '/accept-invitation')
  }
  return retainedInvitationToken
}

function workspaceOptions(user: CurrentUser): Workspace[] {
  const research = user.roles
    .filter((role) => role.role === 'researcher' && role.study_id)
    .map((role) => ({
      value: `research:${role.study_id}`,
      kind: 'research' as const,
      label: `Research · ${role.study_code ?? 'study'}`,
      studyId: role.study_id ?? undefined,
      studyCode: role.study_code,
    }))
  const patient = user.participant_id ? [{ value: 'patient', kind: 'patient' as const, label: 'My participant data' }] : []
  const admin = user.roles.some((role) => role.role === 'admin') ? [{ value: 'admin', kind: 'admin' as const, label: 'Administration' }] : []
  return [...research, ...patient, ...admin]
}

function defaultPath(workspace: Workspace): string {
  if (workspace.kind === 'research') return '/research/overview'
  if (workspace.kind === 'patient') return '/patient/overview'
  return '/admin/studies'
}

function navFor(workspace: Workspace) {
  if (workspace.kind === 'research') {
    return [
      { label: 'Overview', href: '/research/overview' },
      { label: 'Participants', href: '/research/participants' },
      { label: 'Compare', href: '/research/compare' },
      { label: 'Exports', href: '/research/exports' },
    ]
  }
  if (workspace.kind === 'patient') {
    return [
      { label: 'Overview', href: '/patient/overview' },
      { label: 'My data', href: '/patient/data' },
      { label: 'Contribute', href: '/patient/contribute' },
      { label: 'Participation', href: '/patient/participation' },
    ]
  }
  return [
    { label: 'Studies', href: '/admin/studies' },
    { label: 'People & access', href: '/admin/people' },
    { label: 'Operations', href: '/admin/operations' },
  ]
}

function workspaceName(workspace: Workspace): string {
  return workspace.kind === 'research' ? 'Research' : workspace.kind === 'patient' ? 'Participant' : 'Administration'
}

function useBrowserPath() {
  const [path, setPath] = useState(locationPath)
  useEffect(() => {
    const update = () => setPath(locationPath())
    window.addEventListener('popstate', update)
    return () => window.removeEventListener('popstate', update)
  }, [])
  const navigate = (next: string) => {
    window.history.pushState({}, '', next)
    setPath(next)
  }
  return { path, navigate }
}

function AccessState({ onLogout }: { onLogout: () => void }) {
  return (
    <main className="auth-page">
      <div className="auth-theme"><ThemeControl id="access-state-theme" /></div>
      <section className="auth-card">
        <div className="wordmark auth-wordmark"><Fieldmark /> <span>Fieldwork</span></div>
        <p className="eyebrow">Access status</p>
        <h1>No active workspace</h1>
        <p>This account does not currently have an active research, participant, or administration workspace. Ask a study administrator to review access.</p>
        <Button type="button" onClick={onLogout}>Sign out</Button>
      </section>
    </main>
  )
}

function RoutedWorkspace({
  workspace,
  path,
  researchRanges,
  setResearchRanges,
  researchCompareSelection,
  setResearchCompareSelection,
  navigate,
}: {
  workspace: Workspace
  path: string
  researchRanges: Record<string, { startDate: string; endDate: string }>
  setResearchRanges: (update: (current: Record<string, { startDate: string; endDate: string }>) => Record<string, { startDate: string; endDate: string }>) => void
  researchCompareSelection: ResearchCompareSelection | null
  setResearchCompareSelection: Dispatch<SetStateAction<ResearchCompareSelection | null>>
  navigate: (path: string) => void
}) {
  const routePath = path.split('?')[0] ?? path
  if (workspace.kind === 'research' && workspace.studyId) {
    const studyId = workspace.studyId
    const updateRange = (range: { startDate: string; endDate: string }) => setResearchRanges((current) => ({ ...current, [studyId]: range }))
    let page: ReactNode
    if (routePath === '/research/overview' || routePath === '/') {
      page = <ResearchOverviewPage
        studyCode={workspace.studyCode ?? null}
        onOpenParticipant={(participantId) => navigate(`/research/participants?participant=${encodeURIComponent(participantId)}`)}
      />
    } else if (routePath === '/research/participants') page = <ResearchParticipantsPage initialParticipantId={new URLSearchParams(path.split('?')[1] ?? '').get('participant')} />
    else if (routePath === '/research/compare') page = <ResearchComparePage />
    else page = <ResearchExportsPage />
    return <ResearchScopeProvider studyId={studyId} range={researchRanges[studyId] ?? null} onRangeChange={updateRange} compareSelection={researchCompareSelection} onCompareSelectionChange={setResearchCompareSelection}>{page}</ResearchScopeProvider>
  }
  if (workspace.kind === 'patient') {
    if (routePath === '/patient/data') return <PatientDataPage />
    if (routePath === '/patient/contribute') return <PatientContributePage />
    if (routePath === '/patient/participation') return <PatientParticipationPage />
    return <PatientOverviewPage onNavigate={navigate} />
  }
  if (routePath === '/admin/people') return <AdminPeoplePage />
  if (routePath === '/admin/operations') return <AdminOperationsPage />
  return <AdminStudiesPage />
}

export function App() {
  return <ThemeProvider><FieldworkApp /></ThemeProvider>
}

function FieldworkApp() {
  const { path, navigate } = useBrowserPath()
  const [runtime, setRuntime] = useState<RuntimeConfig | null>(null)
  const [session, setSession] = useState<CurrentUser | null>(null)
  const [bootStatus, setBootStatus] = useState<'loading' | 'ready' | 'error'>('loading')
  const [bootError, setBootError] = useState<string | null>(null)
  const [workspaceValue, setWorkspaceValue] = useState<string | null>(null)
  const [researchRanges, setResearchRanges] = useState<Record<string, { startDate: string; endDate: string }>>({})
  const [researchCompareSelection, setResearchCompareSelection] = useState<ResearchCompareSelection | null>(null)
  const [logoutState, setLogoutState] = useState<LogoutState | null>(null)
  const [invitationContinuation, setInvitationContinuation] = useState(false)
  const [accountOperationPending, setAccountOperationPending] = useState(false)
  const clientRef = useRef<ApiClient | null>(null)
  const logoutAttempt = useRef(0)
  const logoutStateRef = useRef<LogoutState | null>(null)
  const sessionEpoch = useRef(0)
  const accountOperation = useRef<AccountOperation | null>(null)
  const cookieMutationBarrier = useRef<CookieMutation | null>(null)
  const accountOperationId = useRef(0)
  const invitationToken = useMemo(captureInvitationToken, [])

  const setTrackedLogoutState = (next: LogoutState | null) => {
    logoutStateRef.current = next
    setLogoutState(next)
  }

  const clearHealthState = () => {
    setSession(null)
    setWorkspaceValue(null)
    setResearchRanges({})
    setResearchCompareSelection(null)
  }

  const invalidateAccountEstablishment = () => {
    sessionEpoch.current += 1
    accountOperation.current = null
    // The rendered continuation is invalid, but a cookie-mutating request can
    // still be in transit. Its barrier remains until that transport settles.
    setAccountOperationPending(false)
  }

  if (!clientRef.current) {
    clientRef.current = new ApiClient({
      onUnauthorized: () => {
        const pendingCookieMutation = cookieMutationBarrier.current
        invalidateAccountEstablishment()
        clearHealthState()
        if (pendingCookieMutation && !logoutStateRef.current) beginLogout(null, true)
      },
    })
  }
  const client = clientRef.current
  const api = useMemo(() => createFieldworkApi(client), [client])

  useEffect(() => {
    let active = true
    const bootstrapEpoch = sessionEpoch.current
    void api.runtime().then((value) => {
      if (active) setRuntime(value)
    }).catch(() => {
      if (active) setRuntime(null)
    })
    void api.me({ notifyUnauthorized: false })
      .then((user) => {
        if (!active || sessionEpoch.current !== bootstrapEpoch || logoutStateRef.current) return
        sessionEpoch.current += 1
        client.setCsrfToken(user.csrf_token)
        setSession(user)
        const first = workspaceOptions(user)[0]
        setWorkspaceValue(first?.value ?? null)
        setBootStatus('ready')
      })
      .catch((error: unknown) => {
        if (!active || sessionEpoch.current !== bootstrapEpoch) return
        client.clearSession()
        invalidateAccountEstablishment()
        clearHealthState()
        if (error instanceof ApiError && error.status === 401) {
          setBootStatus('ready')
          return
        }
        setBootError(error instanceof ApiError ? error.message : 'The local service could not be reached.')
        setBootStatus('error')
      })
    return () => { active = false }
  }, [api, client])

  const establishSession = (user: CurrentUser, expectedEpoch?: number, operationId?: number): boolean => {
    if (
      logoutStateRef.current
      || (expectedEpoch !== undefined && expectedEpoch !== sessionEpoch.current)
      || (operationId !== undefined && accountOperation.current?.id !== operationId)
    ) return false
    sessionEpoch.current += 1
    client.setCsrfToken(user.csrf_token)
    setSession(user)
    const first = workspaceOptions(user)[0]
    setWorkspaceValue(first?.value ?? null)
    setResearchRanges({})
    setResearchCompareSelection(null)
    if (invitationContinuation && retainedInvitationToken) {
      navigate('/accept-invitation')
    } else if (first) {
      navigate(defaultPath(first))
    }
    return true
  }

  const settleCookieMutation = (mutation: CookieMutation) => {
    mutation.settle()
    if (cookieMutationBarrier.current?.id === mutation.id) cookieMutationBarrier.current = null
  }

  const beginAccountOperation = (): AccountOperation => {
    if (logoutStateRef.current) throw new ApiError(409, 'Confirm sign-out with the server before establishing another account.')
    if (accountOperation.current || cookieMutationBarrier.current) throw new ApiError(409, 'Another account action is still in progress. Wait for it to finish before continuing.')
    const id = accountOperationId.current + 1
    const operation = { id, sessionEpoch: sessionEpoch.current, cookieMutation: createCookieMutation(id) }
    accountOperationId.current = operation.id
    accountOperation.current = operation
    cookieMutationBarrier.current = operation.cookieMutation
    setAccountOperationPending(true)
    return operation
  }

  const accountOperationIsCurrent = (operation: AccountOperation): boolean => (
    accountOperation.current?.id === operation.id
    && accountOperation.current.sessionEpoch === operation.sessionEpoch
    && sessionEpoch.current === operation.sessionEpoch
    && !logoutStateRef.current
  )

  const finishAccountOperation = (operation: AccountOperation) => {
    if (accountOperation.current?.id !== operation.id) return
    accountOperation.current = null
    setAccountOperationPending(false)
  }

  const signIn = async (email: string, password: string) => {
    const operation = beginAccountOperation()
    try {
      const user = await api.login(email, password).finally(() => settleCookieMutation(operation.cookieMutation))
      if (!establishSession(user, operation.sessionEpoch, operation.id)) {
        throw new ApiError(409, 'This account action was superseded. Please try again.')
      }
    } finally {
      finishAccountOperation(operation)
    }
  }

  const completeLogout = (attempt: number) => {
    if (logoutAttempt.current === attempt) setTrackedLogoutState(null)
  }

  const failLogout = (attempt: number, token: string | null, reason: unknown) => {
    if (logoutAttempt.current !== attempt) return
    // A server-side 401 means there is no session left to revoke. It is safe
    // to let the next account action begin, while other failures remain visible.
    if (reason instanceof ApiError && reason.status === 401) {
      completeLogout(attempt)
      return
    }
    const detail = reason instanceof ApiError ? reason.message : 'The server could not confirm sign-out.'
    setTrackedLogoutState({ token, phase: 'failed', error: detail })
  }

  const revokeWithCurrentCsrf = (attempt: number, token: string | null) => {
    const revocation = api.logout()
    // The request captured the current CSRF token above. Clear client state
    // again immediately so this short-lived reconciliation never renders data.
    client.clearSession()
    void revocation.then(
      () => completeLogout(attempt),
      (reason: unknown) => failLogout(attempt, token, reason),
    )
  }

  const resolveCurrentSessionAndRevoke = async (attempt: number, token: string | null) => {
    try {
      const current = await api.me({ notifyUnauthorized: false })
      if (logoutAttempt.current !== attempt) return
      // This token is used only to revoke the cookie session that exists now;
      // it is never established as rendered account state.
      client.setCsrfToken(current.csrf_token)
      revokeWithCurrentCsrf(attempt, token)
    } catch (reason) {
      failLogout(attempt, token, reason)
    }
  }

  const revokeAfterCookieMutation = async (attempt: number, token: string | null, mutation: CookieMutation) => {
    await mutation.settled
    if (logoutAttempt.current !== attempt) return
    await resolveCurrentSessionAndRevoke(attempt, token)
  }

  const beginLogout = (token: string | null, resolveCurrentSession = false) => {
    const attempt = logoutAttempt.current + 1
    logoutAttempt.current = attempt
    const pendingCookieMutation = cookieMutationBarrier.current
    invalidateAccountEstablishment()
    client.clearSession()
    clearHealthState()
    setTrackedLogoutState({ token, phase: 'pending', error: null })
    navigate('/')
    if (pendingCookieMutation) {
      void revokeAfterCookieMutation(attempt, token, pendingCookieMutation)
      return
    }
    if (resolveCurrentSession || !token) {
      void resolveCurrentSessionAndRevoke(attempt, token)
      return
    }
    client.setCsrfToken(token)
    revokeWithCurrentCsrf(attempt, token)
  }

  const signOut = () => {
    const preserveInvitation = pathname() === '/accept-invitation' && Boolean(retainedInvitationToken)
    setInvitationContinuation(preserveInvitation)
    beginLogout(client.csrfToken)
  }

  const retrySignOut = () => {
    const currentLogoutState = logoutStateRef.current
    if (!currentLogoutState || currentLogoutState.phase !== 'failed') return
    // The prior token can be stale after a pending cookie mutation. Retry from
    // a fresh current-session lookup rather than reusing it as authority.
    beginLogout(currentLogoutState.token, true)
  }

  const acceptInvitation = async (password?: string) => {
    if (!invitationToken) throw new ApiError(400, 'This invitation link is incomplete or has already been removed from this page.')
    const operation = beginAccountOperation()
    try {
      const result = await api.acceptInvitation(invitationToken, password).finally(() => settleCookieMutation(operation.cookieMutation))
      if (!accountOperationIsCurrent(operation)) {
        throw new ApiError(409, 'This account action was superseded. Please try again.')
      }
      retainedInvitationToken = null
      setInvitationContinuation(false)
      if (!result.requires_login) {
        if (result.csrf_token) client.setCsrfToken(result.csrf_token)
        const user = await api.me()
        if (!establishSession(user, operation.sessionEpoch, operation.id)) {
          throw new ApiError(409, 'This account action was superseded. Please try again.')
        }
      }
      return result
    } finally {
      finishAccountOperation(operation)
    }
  }

  const continueInvitation = () => {
    if (logoutStateRef.current || accountOperation.current) return
    navigate('/accept-invitation')
  }

  if (bootStatus === 'loading') return <main className="app-loading"><LoadingState label="Opening Fieldwork" /></main>
  if (bootStatus === 'error') return <main className="auth-page"><section className="auth-card"><ErrorState message={bootError ?? 'The local service could not be reached.'} /></section></main>
  const routePath = path.split('?')[0] ?? path
  const inviteRoute = routePath === '/accept-invitation'
  if (!session) {
    const signOutNotice = logoutState ? {
      retryable: logoutState.phase === 'failed',
      message: logoutState.phase === 'pending'
        ? 'Confirming sign-out with the server before another account can sign in.'
        : `Sign-out could not be confirmed. ${logoutState.error ?? 'Retry sign-out before signing in.'}`,
    } : null
    // The sign-out gate covers history navigation too. A scrubbed invitation
    // must not be able to establish a new account until revocation finishes.
    if (signOutNotice) return <ApiProvider value={api}><LoginPage onLogin={signIn} signOutNotice={signOutNotice} onRetrySignOut={retrySignOut} accountOperationPending={accountOperationPending} /></ApiProvider>
    if (inviteRoute) return <ApiProvider value={api}><InvitationPage token={invitationToken} signedIn={false} onAccept={acceptInvitation} onSignIn={() => { setInvitationContinuation(false); navigate('/') }} accountOperationPending={accountOperationPending} /></ApiProvider>
    return <ApiProvider value={api}><LoginPage onLogin={signIn} onContinueInvitation={invitationContinuation && retainedInvitationToken ? continueInvitation : undefined} accountOperationPending={accountOperationPending} /></ApiProvider>
  }

  const choices = workspaceOptions(session)
  const workspace = choices.find((choice) => choice.value === workspaceValue) ?? choices[0]
  if (inviteRoute && !workspace) return <ApiProvider value={api}><InvitationPage token={invitationToken} signedIn onAccept={acceptInvitation} onSignIn={() => navigate('/')} onSignOut={signOut} accountOperationPending={accountOperationPending} /></ApiProvider>
  if (!workspace) return <AccessState onLogout={signOut} />
  const allowedPaths = navFor(workspace).map((item) => item.href)
  const activePath = allowedPaths.includes(routePath) ? routePath : defaultPath(workspace)
  const routedPath = allowedPaths.includes(routePath) ? path : defaultPath(workspace)

  const changeWorkspace = (nextValue: string) => {
    const next = choices.find((choice) => choice.value === nextValue)
    if (!next) return
    setWorkspaceValue(next.value)
    setResearchCompareSelection(null)
    navigate(defaultPath(next))
  }

  return (
    <ApiProvider value={api}>
      <AppShell
        key={`${session.id}:${workspace.value}`}
        nav={navFor(workspace)}
        activeHref={activePath}
        workspaceValue={workspace.value}
        workspaceName={workspaceName(workspace)}
        workspaces={choices.map(({ value, label }) => ({ value, label }))}
        onWorkspaceChange={changeWorkspace}
        onNavigate={navigate}
        email={session.email}
        onLogout={signOut}
      >
        {inviteRoute ? <InvitationPage token={invitationToken} signedIn onAccept={acceptInvitation} onSignIn={() => navigate('/')} onSignOut={signOut} accountOperationPending={accountOperationPending} embedded /> : <RoutedWorkspace workspace={workspace} path={routedPath} researchRanges={researchRanges} setResearchRanges={setResearchRanges} researchCompareSelection={researchCompareSelection} setResearchCompareSelection={setResearchCompareSelection} navigate={navigate} />}
        {runtime && !runtime.live_google_available ? <p className="runtime-note">Live Google syncing and Google Takeout uploads are unavailable in this demonstration.</p> : null}
      </AppShell>
    </ApiProvider>
  )
}

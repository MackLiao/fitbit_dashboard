import { useEffect, useMemo, useRef, useState } from 'react'
import type { Dispatch, ReactNode, SetStateAction } from 'react'

import { ApiClient, ApiError } from './api/client'
import { ApiProvider } from './api/context'
import { createFieldworkApi } from './api/fieldwork'
import type { CurrentUser, RuntimeConfig } from './api/types'
import { AppShell } from './components/AppShell'
import { ErrorState, LoadingState } from './components/State'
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

let retainedInvitationToken: string | null = null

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
      <section className="auth-card">
        <p className="eyebrow">Access status</p>
        <h1>No active workspace</h1>
        <p>This account does not currently have an active research, participant, or administration workspace. Ask a study administrator to review access.</p>
        <button type="button" className="button" onClick={onLogout}>Sign out</button>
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
  const { path, navigate } = useBrowserPath()
  const [runtime, setRuntime] = useState<RuntimeConfig | null>(null)
  const [session, setSession] = useState<CurrentUser | null>(null)
  const [bootStatus, setBootStatus] = useState<'loading' | 'ready' | 'error'>('loading')
  const [bootError, setBootError] = useState<string | null>(null)
  const [workspaceValue, setWorkspaceValue] = useState<string | null>(null)
  const [researchRanges, setResearchRanges] = useState<Record<string, { startDate: string; endDate: string }>>({})
  const [researchCompareSelection, setResearchCompareSelection] = useState<ResearchCompareSelection | null>(null)
  const clientRef = useRef<ApiClient | null>(null)
  const invitationToken = useMemo(captureInvitationToken, [])

  if (!clientRef.current) {
    clientRef.current = new ApiClient({
      onUnauthorized: () => {
        setSession(null)
        setWorkspaceValue(null)
        setResearchRanges({})
        setResearchCompareSelection(null)
      },
    })
  }
  const client = clientRef.current
  const api = useMemo(() => createFieldworkApi(client), [client])

  useEffect(() => {
    let active = true
    void api.runtime().then((value) => {
      if (active) setRuntime(value)
    }).catch(() => {
      if (active) setRuntime(null)
    })
    void api.me({ notifyUnauthorized: false })
      .then((user) => {
        if (!active) return
        client.setCsrfToken(user.csrf_token)
        setSession(user)
        const first = workspaceOptions(user)[0]
        setWorkspaceValue(first?.value ?? null)
        setBootStatus('ready')
      })
      .catch((error: unknown) => {
        if (!active) return
        client.clearSession()
        setSession(null)
        if (error instanceof ApiError && error.status === 401) {
          setBootStatus('ready')
          return
        }
        setBootError(error instanceof ApiError ? error.message : 'The local service could not be reached.')
        setBootStatus('error')
      })
    return () => { active = false }
  }, [api, client])

  const establishSession = (user: CurrentUser) => {
    client.setCsrfToken(user.csrf_token)
    setSession(user)
    const first = workspaceOptions(user)[0]
    setWorkspaceValue(first?.value ?? null)
    setResearchRanges({})
    setResearchCompareSelection(null)
    if (first) navigate(defaultPath(first))
  }

  const signIn = async (email: string, password: string) => {
    const user = await api.login(email, password)
    establishSession(user)
  }

  const signOut = () => {
    const logout = client.csrfToken ? api.logout() : Promise.resolve()
    setSession(null)
    setWorkspaceValue(null)
    setResearchRanges({})
    setResearchCompareSelection(null)
    client.clearSession()
    navigate('/')
    void logout.catch(() => undefined)
  }

  const acceptInvitation = async (password?: string) => {
    if (!invitationToken) throw new ApiError(400, 'This invitation link is incomplete or has already been removed from this page.')
    const result = await api.acceptInvitation(invitationToken, password)
    retainedInvitationToken = null
    if (!result.requires_login) {
      if (result.csrf_token) client.setCsrfToken(result.csrf_token)
      const user = await api.me()
      establishSession(user)
    }
    return result
  }

  if (bootStatus === 'loading') return <main className="app-loading"><LoadingState label="Opening Fieldwork" /></main>
  if (bootStatus === 'error') return <main className="auth-page"><section className="auth-card"><ErrorState message={bootError ?? 'The local service could not be reached.'} /></section></main>
  if (path.split('?')[0] === '/accept-invitation') return <ApiProvider value={api}><InvitationPage token={invitationToken} signedIn={Boolean(session)} onAccept={acceptInvitation} onSignIn={() => navigate('/')} onSignOut={session ? signOut : undefined} /></ApiProvider>
  if (!session) return <ApiProvider value={api}><LoginPage onLogin={signIn} /></ApiProvider>

  const choices = workspaceOptions(session)
  const workspace = choices.find((choice) => choice.value === workspaceValue) ?? choices[0]
  if (!workspace) return <AccessState onLogout={signOut} />
  const allowedPaths = navFor(workspace).map((item) => item.href)
  const routePath = path.split('?')[0] ?? path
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
        <RoutedWorkspace workspace={workspace} path={routedPath} researchRanges={researchRanges} setResearchRanges={setResearchRanges} researchCompareSelection={researchCompareSelection} setResearchCompareSelection={setResearchCompareSelection} navigate={navigate} />
        {runtime && !runtime.live_google_available ? <p className="runtime-note">Live Google syncing and Google Takeout uploads are unavailable in this demonstration.</p> : null}
      </AppShell>
    </ApiProvider>
  )
}

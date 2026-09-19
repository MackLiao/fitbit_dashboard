import { useState } from 'react'

import { useApi } from '../../api/context'
import { EmptyState, ErrorState, LoadingState, StatusPill } from '../../components/State'
import { useAsyncResource } from '../../lib/async'
import { calendarDateLabel } from '../../lib/data'

import { PatientRangeControls, usePatientRange } from './PatientRange'
import { PersonalTrends } from './PersonalTrends'

export function PatientOverviewPage({ onNavigate }: { onNavigate: (path: string) => void }) {
  const api = useApi()
  const { available, range, committedRange, setRange, setRangeIsValid } = usePatientRange()
  const [contributionRefresh, setContributionRefresh] = useState(0)
  const [sourceRefresh, setSourceRefresh] = useState(0)
  const contributions = useAsyncResource(`patient-contribution-summary:${contributionRefresh}`, (signal) => api.patient.contributions({ signal }))
  const sources = useAsyncResource(`patient-source-summary:${sourceRefresh}`, (signal) => api.patient.sources({ signal }))
  const participation = useAsyncResource('patient-participation-summary', (signal) => api.patient.participation({ signal }))
  const latestJob = contributions.status === 'ready' ? contributions.data[0] : null
  const source = sources.status === 'ready' ? sources.data[0] : null

  return (
    <section className="page" aria-labelledby="patient-overview-title">
      <header className="page-header">
        <p className="eyebrow">Participant workspace</p>
        <h1 id="patient-overview-title">Your contribution</h1>
        <p>Review your stored synthetic demonstration data, contribution activity, and study participation.</p>
      </header>
      <section className="panel contribution-summary">
        <div><span className="panel-label">Latest contribution</span>{contributions.status === 'loading' ? <LoadingState label="Loading contribution status" /> : contributions.status === 'error' ? <ErrorState message={contributions.error.message} onRetry={() => setContributionRefresh((value) => value + 1)} /> : latestJob ? <><StatusPill status={latestJob.status} /><p>Import attempts: {latestJob.attempt_count} of {latestJob.max_attempts}. Receipts report state rather than a percentage.</p></> : <p>No archive receipt has been created yet.</p>}</div>
        <div><span className="panel-label">Automatic collection</span>{sources.status === 'loading' ? <LoadingState label="Loading source status" /> : sources.status === 'error' ? <ErrorState message={sources.error.message} onRetry={() => setSourceRefresh((value) => value + 1)} /> : source ? <><StatusPill status={source.status} /><p>{source.is_mock ? 'Mock source; it replays fixed historical fixtures.' : 'No live provider is available in this build.'}</p></> : <p>No collection source is connected.</p>}</div>
        <div className="summary-actions"><button type="button" className="button" onClick={() => onNavigate('/patient/contribute')}>Contribute data</button><button type="button" className="button button-secondary" onClick={() => onNavigate('/patient/participation')}>Review participation</button></div>
      </section>
      {available.status === 'error' ? <ErrorState message={available.error.message} /> : null}
      {available.status === 'ready' && !available.data.daily_last_date ? <EmptyState title="No personal data is available">Contribute a supported synthetic archive once an eligible participation is active.</EmptyState> : null}
      {available.status === 'ready' ? <section className="panel personal-scope"><div><span className="panel-label">Your displayed range</span><p>Available daily history: {available.data.daily_first_date ? calendarDateLabel(available.data.daily_first_date) : '—'} to {available.data.daily_last_date ? calendarDateLabel(available.data.daily_last_date) : '—'}.</p></div><PatientRangeControls range={committedRange} onChange={setRange} onValidityChange={setRangeIsValid} bounds={{ first: available.data.daily_first_date, last: available.data.daily_last_date }} /></section> : null}
      <PersonalTrends range={range} availableStatus={available.status} hasAvailableHistory={Boolean(available.status === 'ready' && available.data.daily_last_date)} compact />
      {participation.status === 'error' ? <ErrorState message={participation.error.message} /> : null}
    </section>
  )
}

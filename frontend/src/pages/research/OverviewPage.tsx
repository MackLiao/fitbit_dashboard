import { useEffect, useMemo, useState } from 'react'

import { useApi } from '../../api/context'
import type { MetricName } from '../../api/types'
import { CoverageMatrix } from '../../components/CoverageMatrix'
import { EmptyState, ErrorState, LoadingState } from '../../components/State'
import { useAsyncResource } from '../../lib/async'
import { calendarDayCount } from '../../lib/data'

import { ResearchDateScope, useResearchScope } from './ResearchScope'

export type { ResearchRange } from './ResearchScope'

export function ResearchOverviewPage({
  studyCode,
  onOpenParticipant,
}: {
  studyCode: string | null
  onOpenParticipant: (participantId: string) => void
}) {
  const api = useApi()
  const { studyId, range, participants } = useResearchScope()
  const [metric, setMetric] = useState<MetricName>('steps')
  const [page, setPage] = useState(0)
  const allParticipants = participants.status === 'ready' ? participants.data : []
  const days = range ? calendarDayCount(range.startDate, range.endDate) : 0
  const rowLimit = days > 0 ? Math.max(1, Math.min(100, Math.floor(50_000 / (days * 3)))) : 100
  const pageCount = Math.max(1, Math.ceil(allParticipants.length / rowLimit))
  const selectedParticipants = useMemo(() => allParticipants.slice(page * rowLimit, (page + 1) * rowLimit), [allParticipants, page, rowLimit])

  useEffect(() => {
    setPage((current) => Math.min(current, pageCount - 1))
  }, [pageCount])

  const coverageKey = range && selectedParticipants.length
    ? `coverage:${studyId}:${range.startDate}:${range.endDate}:${selectedParticipants.map((person) => person.id).join(',')}`
    : null
  const coverage = useAsyncResource(coverageKey, (signal) => api.research.cohortDateCoverage(
    studyId,
    selectedParticipants.map((person) => person.id),
    range?.startDate ?? '',
    range?.endDate ?? '',
    { signal },
  ))
  const coverageCurrent = coverage.key === coverageKey
  const observationCount = coverageCurrent && coverage.status === 'ready'
    ? coverage.data.filter((person) => person.rows.some((row) => row.metric === metric && row.daily_available)).length
    : null

  return (
    <section className="page" aria-labelledby="research-overview-title">
      <header className="page-header">
        <p className="eyebrow">Research workspace {studyCode ? `· ${studyCode}` : ''}</p>
        <h1 id="research-overview-title">Study overview</h1>
        <p>Coverage shows current stored records for coded participants. It cannot establish device wear or protocol adherence.</p>
      </header>

      <ResearchDateScope />

      <div className="metric-strip" aria-label="Study coverage totals">
        <div><span>Authorized study participants</span><strong>{allParticipants.length || '—'}</strong></div>
        <div><span>Dates in range</span><strong>{days || '—'}</strong></div>
        <div><span>Participants with {metric.replace('_', ' ')} on this page</span><strong>{observationCount ?? '—'}</strong></div>
      </div>

      <section className="panel matrix-panel" aria-labelledby="coverage-title">
        <div className="panel-heading">
          <div><span className="panel-label">Current record availability</span><h2 id="coverage-title">Coverage matrix</h2></div>
          <fieldset className="metric-selector"><legend>Metric</legend>{(['steps', 'heart_rate', 'sleep'] as MetricName[]).map((name) => <label key={name}><input type="radio" name="coverage-metric" checked={metric === name} onChange={() => setMetric(name)} />{name === 'heart_rate' ? 'Heart rate' : name[0]?.toUpperCase() + name.slice(1)}</label>)}</fieldset>
        </div>
        <div className="coverage-legend" aria-label="Coverage legend"><span><i className="coverage-cell coverage-raw" />Stored raw detail</span><span><i className="coverage-cell coverage-daily" />Daily summary only</span><span><i className="coverage-cell coverage-none" />No stored observation</span></div>
        {participants.status === 'ready' && participants.data.length === 0 ? <EmptyState title="No authorized participants">This study has no currently eligible, actively sharing participants.</EmptyState> : null}
        {!range && participants.status === 'ready' && participants.data.length ? <EmptyState title="Choose complete dates">Enter a valid inclusive study range before loading coverage.</EmptyState> : null}
        {coverageCurrent && coverage.status === 'loading' ? <LoadingState label="Loading coverage" /> : null}
        {coverageCurrent && coverage.status === 'error' ? <ErrorState message={coverage.error.message} /> : null}
        {coverageCurrent && coverage.status === 'ready' && range ? <CoverageMatrix rows={coverage.data} metric={metric} startDate={range.startDate} endDate={range.endDate} onParticipant={onOpenParticipant} /> : null}
        {pageCount > 1 ? <div className="pagination"><span>Rows {page * rowLimit + 1}–{Math.min((page + 1) * rowLimit, allParticipants.length)} of {allParticipants.length}. Move between row pages while keeping the selected date range.</span><button type="button" className="button button-secondary" disabled={page === 0} onClick={() => setPage((current) => current - 1)}>Previous rows</button><button type="button" className="button button-secondary" disabled={page >= pageCount - 1} onClick={() => setPage((current) => current + 1)}>Next rows</button></div> : null}
      </section>
    </section>
  )
}

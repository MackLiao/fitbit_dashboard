import { useEffect, useMemo, useState } from 'react'

import { useApi } from '../../api/context'
import type { CohortAvailableDateRange, MetricName } from '../../api/types'
import { CoverageMatrix } from '../../components/CoverageMatrix'
import { EmptyState, ErrorState, LoadingState } from '../../components/State'
import { useAsyncResource } from '../../lib/async'
import { calendarDateLabel, calendarDates } from '../../lib/data'

export type ResearchRange = { startDate: string; endDate: string }

function shiftCalendarDate(value: string, days: number): string {
  const [year, month, day] = value.split('-').map(Number)
  return new Date(Date.UTC(year, month - 1, day + days)).toISOString().slice(0, 10)
}

function initialRange(firstDate: string, lastDate: string): ResearchRange {
  return { startDate: [firstDate, shiftCalendarDate(lastDate, -27)].sort()[1] ?? firstDate, endDate: lastDate }
}

function inCohortChunks<T>(items: readonly T[], size = 100): T[][] {
  const chunks: T[][] = []
  for (let index = 0; index < items.length; index += size) chunks.push([...items.slice(index, index + size)])
  return chunks
}

function mergeRanges(ranges: CohortAvailableDateRange[]): CohortAvailableDateRange {
  const nonNull = (field: keyof CohortAvailableDateRange) => ranges.map((range) => range[field]).filter((value): value is string => typeof value === 'string')
  const first = (field: keyof CohortAvailableDateRange) => {
    const values = nonNull(field)
    return values.length ? values.sort()[0] ?? null : null
  }
  const last = (field: keyof CohortAvailableDateRange) => {
    const values = nonNull(field)
    return values.length ? values.sort().at(-1) ?? null : null
  }
  const exemplar = ranges[0]
  return {
    participant_count: ranges.reduce((count, range) => count + range.participant_count, 0),
    daily_first_date: first('daily_first_date'),
    daily_last_date: last('daily_last_date'),
    raw_first_date: first('raw_first_date'),
    raw_last_date: last('raw_last_date'),
    time_basis: exemplar?.time_basis ?? 'participant local calendar date',
    availability_meaning: exemplar?.availability_meaning ?? 'current stored records',
  }
}

export function ResearchOverviewPage({
  studyId,
  studyCode,
  range,
  onRangeChange,
  onOpenParticipant,
}: {
  studyId: string
  studyCode: string | null
  range: ResearchRange | null
  onRangeChange: (range: ResearchRange) => void
  onOpenParticipant: (participantId: string) => void
}) {
  const api = useApi()
  const [metric, setMetric] = useState<MetricName>('steps')
  const [page, setPage] = useState(0)
  const participants = useAsyncResource(`research-participants:${studyId}`, (signal) => api.research.participants(studyId, { signal }))
  const allParticipants = participants.status === 'ready' ? participants.data : []
  const rangeParticipantIds = allParticipants.map((person) => person.id)
  const rangeKey = rangeParticipantIds.length ? `research-range:${studyId}:${rangeParticipantIds.join(',')}` : null
  const available = useAsyncResource(rangeKey, async (signal) => {
    const chunks = inCohortChunks(rangeParticipantIds)
    const ranges = await Promise.all(chunks.map((ids) => api.research.cohortAvailableRange(studyId, ids, { signal })))
    return mergeRanges(ranges)
  })

  useEffect(() => {
    if (range || available.status !== 'ready' || !available.data.daily_first_date || !available.data.daily_last_date) return
    onRangeChange(initialRange(available.data.daily_first_date, available.data.daily_last_date))
  }, [available, onRangeChange, range])

  const days = range ? calendarDates(range.startDate, range.endDate).length : 0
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

  const updateRange = (field: keyof ResearchRange, value: string) => {
    if (!range) return
    onRangeChange(field === 'startDate' ? { ...range, startDate: value } : { ...range, endDate: value })
  }

  const observationCount = coverage.status === 'ready'
    ? coverage.data.filter((person) => person.rows.some((row) => row.metric === metric && row.daily_available)).length
    : null

  return (
    <section className="page" aria-labelledby="research-overview-title">
      <header className="page-header">
        <p className="eyebrow">Research workspace {studyCode ? `· ${studyCode}` : ''}</p>
        <h1 id="research-overview-title">Study overview</h1>
        <p>Coverage shows current stored records for coded participants. It cannot establish device wear or protocol adherence.</p>
      </header>

      <section className="panel scope-panel" aria-label="Research date range">
        <div>
          <span className="panel-label">Inclusive participant-local calendar dates</span>
          {available.status === 'ready' ? <p>Available daily history across {available.data.participant_count} authorized participants: {available.data.daily_first_date ? calendarDateLabel(available.data.daily_first_date) : '—'} to {available.data.daily_last_date ? calendarDateLabel(available.data.daily_last_date) : '—'}.</p> : null}
        </div>
        <div className="date-controls">
          <label>From<input type="date" value={range?.startDate ?? ''} min={available.status === 'ready' ? available.data.daily_first_date ?? undefined : undefined} max={available.status === 'ready' ? available.data.daily_last_date ?? undefined : undefined} onChange={(event) => updateRange('startDate', event.target.value)} disabled={!range} /></label>
          <label>To<input type="date" value={range?.endDate ?? ''} min={available.status === 'ready' ? available.data.daily_first_date ?? undefined : undefined} max={available.status === 'ready' ? available.data.daily_last_date ?? undefined : undefined} onChange={(event) => updateRange('endDate', event.target.value)} disabled={!range} /></label>
        </div>
      </section>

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
        {available.status === 'loading' || participants.status === 'loading' || !range ? <LoadingState label="Loading authorized study range" /> : null}
        {available.status === 'error' ? <ErrorState message={available.error.message} /> : null}
        {participants.status === 'error' ? <ErrorState message={participants.error.message} /> : null}
        {participants.status === 'ready' && participants.data.length === 0 ? <EmptyState title="No authorized participants">This study has no currently eligible, actively sharing participants.</EmptyState> : null}
        {coverage.status === 'loading' ? <LoadingState label="Loading coverage" /> : null}
        {coverage.status === 'error' ? <ErrorState message={coverage.error.message} /> : null}
        {coverage.status === 'ready' && range ? <CoverageMatrix rows={coverage.data} metric={metric} startDate={range.startDate} endDate={range.endDate} onParticipant={onOpenParticipant} /> : null}
        {pageCount > 1 ? <div className="pagination"><span>Rows {page * rowLimit + 1}–{Math.min((page + 1) * rowLimit, allParticipants.length)} of {allParticipants.length}; limited so all three metrics remain within the API’s 50,000-cell budget.</span><button type="button" className="button button-secondary" disabled={page === 0} onClick={() => setPage((current) => current - 1)}>Previous rows</button><button type="button" className="button button-secondary" disabled={page >= pageCount - 1} onClick={() => setPage((current) => current + 1)}>Next rows</button></div> : null}
      </section>
    </section>
  )
}

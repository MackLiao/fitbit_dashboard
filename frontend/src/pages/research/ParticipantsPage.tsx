import { useEffect, useMemo, useState } from 'react'

import { useApi } from '../../api/context'
import type { MetricName } from '../../api/types'
import { DailyLineChart, DailyValuesTable, IntradayLineChart, SleepTimeline } from '../../components/Charts'
import { EmptyState, ErrorState, LoadingState } from '../../components/State'
import { useAsyncResource } from '../../lib/async'
import type { AsyncResource } from '../../lib/async'
import { calendarDateLabel } from '../../lib/data'
import { formatOffset, formatUtcInstant } from '../../lib/time'

import { ResearchDateScope, useResearchScope } from './ResearchScope'

function metricLabel(metric: MetricName): string {
  return metric === 'heart_rate' ? 'Heart rate' : metric[0]?.toUpperCase() + metric.slice(1)
}

function permissionErrorMessage<T>(resource: AsyncResource<T>, key: string | null): string | null {
  return key && resource.key === key && resource.status === 'error' && resource.error.status === 403 ? resource.error.message : null
}

export function ResearchParticipantsPage({ initialParticipantId }: { initialParticipantId: string | null }) {
  const api = useApi()
  const { studyId, range, participants } = useResearchScope()
  const [search, setSearch] = useState('')
  const [participantId, setParticipantId] = useState<string | null>(initialParticipantId)
  const [metric, setMetric] = useState<MetricName>('steps')
  const [detailDate, setDetailDate] = useState<string | null>(null)
  const [deniedScope, setDeniedScope] = useState<{ key: string; message: string } | null>(null)
  const participant = useMemo(
    () => participants.status === 'ready' ? participants.data.find((item) => item.id === participantId) ?? null : null,
    [participantId, participants],
  )
  const visibleParticipants = useMemo(
    () => participants.status === 'ready'
      ? participants.data.filter((item) => item.participant_code.toLowerCase().includes(search.trim().toLowerCase()))
      : [],
    [participants, search],
  )

  useEffect(() => {
    if (initialParticipantId) setParticipantId(initialParticipantId)
  }, [initialParticipantId])

  useEffect(() => {
    if (participants.status !== 'ready') return
    setParticipantId((current) => current && participants.data.some((item) => item.id === current) ? current : participants.data[0]?.id ?? null)
  }, [participants])

  const personScopeKey = participantId && range ? `${studyId}:${participantId}:${range.startDate}:${range.endDate}` : null
  const scopeLocked = Boolean(personScopeKey && deniedScope?.key === personScopeKey)
  const activePersonScopeKey = scopeLocked ? null : personScopeKey
  const availabilityKey = participantId ? `research-person:${studyId}:${participantId}` : null
  const activeAvailabilityKey = scopeLocked ? null : availabilityKey
  const available = useAsyncResource(activeAvailabilityKey, (signal) => api.research.participantAvailableRange(studyId, participantId ?? '', { signal }))
  const dailyKey = activePersonScopeKey ? `research-person-daily:${activePersonScopeKey}` : null
  const coverageKey = activePersonScopeKey ? `research-person-coverage:${activePersonScopeKey}` : null
  const detailDatesKey = activePersonScopeKey ? `research-detail-dates:${activePersonScopeKey}:${metric}` : null
  const daily = useAsyncResource(dailyKey, (signal) => api.research.participantDaily(studyId, participantId ?? '', range ?? { startDate: '', endDate: '' }, undefined, { signal }))
  const coverage = useAsyncResource(coverageKey, (signal) => api.research.participantCoverage(studyId, participantId ?? '', range ?? { startDate: '', endDate: '' }, { signal }))
  const detailDates = useAsyncResource(detailDatesKey, (signal) => api.research.participantDetailDates(studyId, participantId ?? '', metric, range ?? { startDate: '', endDate: '' }, { signal }))
  const dailyCurrent = daily.key === dailyKey
  const coverageCurrent = coverage.key === coverageKey
  const detailDatesCurrent = detailDates.key === detailDatesKey

  useEffect(() => {
    if (!detailDatesCurrent || detailDates.status !== 'ready') return
    setDetailDate((current) => current && detailDates.data.local_dates.includes(current) ? current : detailDates.data.local_dates.at(-1) ?? null)
  }, [detailDates, detailDatesCurrent])

  const selectedDetailKey = detailDatesCurrent && detailDates.status === 'ready' && detailDate && detailDates.data.local_dates.includes(detailDate)
    ? `${detailDatesKey}:${detailDate}`
    : null
  const stepsKey = metric === 'steps' && selectedDetailKey ? `research-steps:${selectedDetailKey}` : null
  const heartRateKey = metric === 'heart_rate' && selectedDetailKey ? `research-heart-rate:${selectedDetailKey}` : null
  const sleepKey = metric === 'sleep' && selectedDetailKey ? `research-sleep:${selectedDetailKey}` : null
  const steps = useAsyncResource(stepsKey, (signal) => api.research.participantSteps(studyId, participantId ?? '', detailDate ?? '', { signal }))
  const heartRate = useAsyncResource(heartRateKey, (signal) => api.research.participantHeartRate(studyId, participantId ?? '', detailDate ?? '', { signal }))
  const sleep = useAsyncResource(sleepKey, (signal) => api.research.participantSleep(studyId, participantId ?? '', { startDate: detailDate ?? '', endDate: detailDate ?? '' }, { signal }))
  const permissionError = [
    permissionErrorMessage(available, activeAvailabilityKey),
    permissionErrorMessage(daily, dailyKey),
    permissionErrorMessage(coverage, coverageKey),
    permissionErrorMessage(detailDates, detailDatesKey),
    permissionErrorMessage(steps, stepsKey),
    permissionErrorMessage(heartRate, heartRateKey),
    permissionErrorMessage(sleep, sleepKey),
  ].find((message): message is string => Boolean(message)) ?? null
  const healthScopeDenied = scopeLocked || Boolean(permissionError)
  const deniedMessage = permissionError ?? (scopeLocked ? deniedScope?.message ?? null : null)

  useEffect(() => {
    if (!personScopeKey || !permissionError) return
    setDeniedScope((current) => current?.key === personScopeKey && current.message === permissionError ? current : { key: personScopeKey, message: permissionError })
  }, [permissionError, personScopeKey])

  return (
    <section className="page" aria-labelledby="research-participants-title">
      <header className="page-header">
        <p className="eyebrow">Research workspace</p>
        <h1 id="research-participants-title">Participants</h1>
        <p>Use coded identities only. Daily series reflect participant-local calendar dates, while raw-detail tables preserve UTC instants and the original offset.</p>
      </header>
      <ResearchDateScope />

      <div className="research-person-layout">
        <aside className="panel participant-list" aria-label="Authorized participant list">
          <label htmlFor="participant-search">Find a participant code</label>
          <input id="participant-search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search codes" />
          {participants.status === 'loading' ? <LoadingState label="Loading participant codes" /> : null}
          {participants.status === 'error' ? <ErrorState message={participants.error.message} /> : null}
          {participants.status === 'ready' && !visibleParticipants.length ? <EmptyState title="No matching participant code">Try a different code search.</EmptyState> : null}
          {visibleParticipants.length ? <div className="participant-code-list">{visibleParticipants.map((item) => <button type="button" key={item.id} className={item.id === participantId ? 'participant-code selected' : 'participant-code'} aria-pressed={item.id === participantId} onClick={() => setParticipantId(item.id)}>{item.participant_code}</button>)}</div> : null}
        </aside>

        <div className="research-person-content">
          {!range ? <EmptyState title="Choose complete dates">Enter a valid inclusive study range above before inspecting a participant.</EmptyState> : null}
          {participant ? <section className="panel participant-heading"><div><span className="panel-label">Coded participant</span><h2>{participant.participant_code}</h2></div>{!healthScopeDenied && available.key === activeAvailabilityKey && available.status === 'ready' ? <p>Stored daily history: {available.data.daily_first_date ? calendarDateLabel(available.data.daily_first_date) : '—'} to {available.data.daily_last_date ? calendarDateLabel(available.data.daily_last_date) : '—'}. Raw-detail availability is separate.</p> : !healthScopeDenied && available.key === activeAvailabilityKey && available.status === 'loading' ? <LoadingState label="Checking available dates" /> : !healthScopeDenied && available.key === activeAvailabilityKey && available.status === 'error' ? <ErrorState message={available.error.message} /> : null}</section> : null}
          {range && participant && healthScopeDenied ? <section className="panel research-daily-panel"><ErrorState message={deniedMessage ?? 'Participant health data is no longer authorized for this scope.'} /></section> : null}
          {range && participant && !healthScopeDenied ? <section className="panel research-daily-panel" aria-labelledby="participant-daily-title"><div className="panel-heading"><div><span className="panel-label">Selected calendar range</span><h2 id="participant-daily-title">Daily trends</h2><p>{calendarDateLabel(range.startDate)} to {calendarDateLabel(range.endDate)}</p></div></div>{dailyCurrent && daily.status === 'loading' ? <LoadingState label="Loading daily values" /> : null}{dailyCurrent && daily.status === 'error' ? <ErrorState message={daily.error.message} /> : null}{dailyCurrent && daily.status === 'ready' ? <><div className="trend-grid">{(['steps', 'heart_rate', 'sleep'] as MetricName[]).map((item) => <DailyLineChart key={item} rows={daily.data.rows} metric={item} startDate={range.startDate} endDate={range.endDate} />)}</div><DailyValuesTable rows={daily.data.rows} startDate={range.startDate} endDate={range.endDate} /></> : null}{coverageCurrent && coverage.status === 'loading' ? <LoadingState label="Checking metric availability" /> : null}{coverageCurrent && coverage.status === 'error' ? <ErrorState message={coverage.error.message} /> : null}{coverageCurrent && coverage.status === 'ready' ? <dl className="coverage-facts">{coverage.data.map((item) => <div key={item.metric}><dt>{metricLabel(item.metric)}</dt><dd>{item.available_days} daily dates; {item.raw_detail_days} detail dates</dd></div>)}</dl> : null}</section> : null}

          {range && participant && !healthScopeDenied ? <section className="panel detail-panel" aria-labelledby="research-detail-title"><div className="panel-heading"><div><span className="panel-label">Focused day inspector</span><h2 id="research-detail-title">Stored detail</h2><p>Only returned dates have stored detail. The inspector never infers measurements from a daily summary.</p></div><fieldset className="metric-selector"><legend>Detail type</legend>{(['steps', 'heart_rate', 'sleep'] as MetricName[]).map((item) => <label key={item}><input type="radio" name="research-detail-metric" checked={metric === item} onChange={() => setMetric(item)} />{metricLabel(item)}</label>)}</fieldset></div>{detailDatesCurrent && detailDates.status === 'loading' ? <LoadingState label="Checking detail-date availability" /> : null}{detailDatesCurrent && detailDates.status === 'error' ? <ErrorState message={detailDates.error.message} /> : null}{detailDatesCurrent && detailDates.status === 'ready' && !detailDates.data.local_dates.length ? <EmptyState title="No stored detail for this metric">The selected range may contain daily-only records. No detail rows are fabricated.</EmptyState> : null}{detailDatesCurrent && detailDates.status === 'ready' && detailDates.data.local_dates.length ? <label className="detail-date-label">Available participant-local date<select value={detailDate ?? ''} onChange={(event) => setDetailDate(event.target.value)}>{detailDates.data.local_dates.map((date) => <option value={date} key={date}>{calendarDateLabel(date)}</option>)}</select></label> : null}{metric === 'steps' && steps.key === stepsKey && steps.status === 'loading' ? <LoadingState label="Loading stored step intervals" /> : null}{metric === 'steps' && steps.key === stepsKey && steps.status === 'error' ? <ErrorState message={steps.error.message} /> : null}{metric === 'steps' && steps.key === stepsKey && steps.status === 'ready' ? <><IntradayLineChart title="Step intervals" unit={steps.data.units.steps ?? 'steps'} originalObservationCount={steps.data.original_observation_count} aggregation={steps.data.aggregation} points={steps.data.rows.map((row) => ({ instant: row.start_time_utc, value: row.count }))} /><ResearchDetailTable headers={['UTC start', 'Original offset', 'UTC end', 'Count']} rows={steps.data.rows.map((row) => [formatUtcInstant(row.start_time_utc), formatOffset(row.start_offset_seconds), formatUtcInstant(row.end_time_utc), String(row.count)])} /></> : null}{metric === 'heart_rate' && heartRate.key === heartRateKey && heartRate.status === 'loading' ? <LoadingState label="Loading observed heart-rate samples" /> : null}{metric === 'heart_rate' && heartRate.key === heartRateKey && heartRate.status === 'error' ? <ErrorState message={heartRate.error.message} /> : null}{metric === 'heart_rate' && heartRate.key === heartRateKey && heartRate.status === 'ready' ? <><IntradayLineChart title="Observed heart-rate samples" unit={heartRate.data.units.heart_rate ?? 'beats per minute'} originalObservationCount={heartRate.data.original_observation_count} aggregation={heartRate.data.aggregation} points={heartRate.data.rows.map((row) => ({ instant: row.sample_time_utc, value: Number(row.beats_per_minute) }))} /><ResearchDetailTable headers={['UTC sample', 'Original offset', 'Observed value']} rows={heartRate.data.rows.map((row) => [formatUtcInstant(row.sample_time_utc), formatOffset(row.offset_seconds), `${row.beats_per_minute} beats per minute`])} /></> : null}{metric === 'sleep' && sleep.key === sleepKey && sleep.status === 'loading' ? <LoadingState label="Loading stored sleep sessions" /> : null}{metric === 'sleep' && sleep.key === sleepKey && sleep.status === 'error' ? <ErrorState message={sleep.error.message} /> : null}{metric === 'sleep' && sleep.key === sleepKey && sleep.status === 'ready' ? <SleepTimeline sessions={sleep.data.rows} /> : null}</section> : null}
        </div>
      </div>
    </section>
  )
}

function ResearchDetailTable({ headers, rows }: { headers: string[]; rows: string[][] }) {
  if (!rows.length) return <EmptyState title="No returned observations">This stored-detail request returned no rows for the selected date.</EmptyState>
  return <div className="detail-table-region" role="region" aria-label="Participant stored detail table" tabIndex={0}><table className="detail-table"><thead><tr>{headers.map((header) => <th key={header} scope="col">{header}</th>)}</tr></thead><tbody>{rows.map((row, index) => <tr key={`${row[0]}-${index}`}>{row.map((value, cell) => <td key={`${cell}-${value}`}>{value}</td>)}</tr>)}</tbody></table></div>
}

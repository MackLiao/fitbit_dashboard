import { useEffect, useMemo, useState } from 'react'

import { useApi } from '../../api/context'
import type { MetricName } from '../../api/types'
import { DailyLineChart, IntradayLineChart, SleepTimeline } from '../../components/Charts'
import { EmptyState, ErrorState, LoadingState } from '../../components/State'
import { useAsyncResource } from '../../lib/async'
import { calendarDateLabel } from '../../lib/data'
import { formatOffset, formatUtcInstant } from '../../lib/time'

import type { ResearchRange } from './OverviewPage'

function metricLabel(metric: MetricName): string {
  return metric === 'heart_rate' ? 'Heart rate' : metric[0]?.toUpperCase() + metric.slice(1)
}

export function ResearchParticipantsPage({
  studyId,
  range,
  initialParticipantId,
}: {
  studyId: string
  range: ResearchRange | null
  initialParticipantId: string | null
}) {
  const api = useApi()
  const [search, setSearch] = useState('')
  const [participantId, setParticipantId] = useState<string | null>(initialParticipantId)
  const [metric, setMetric] = useState<MetricName>('steps')
  const [detailDate, setDetailDate] = useState<string | null>(null)
  const participants = useAsyncResource(`research-participant-list:${studyId}`, (signal) => api.research.participants(studyId, { signal }))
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

  const selectedKey = participantId ? `research-person:${studyId}:${participantId}` : null
  const available = useAsyncResource(selectedKey, (signal) => api.research.participantAvailableRange(studyId, participantId ?? '', { signal }))
  const dailyKey = participantId && range ? `research-person-daily:${studyId}:${participantId}:${range.startDate}:${range.endDate}` : null
  const daily = useAsyncResource(dailyKey, (signal) => api.research.participantDaily(studyId, participantId ?? '', range ?? { startDate: '', endDate: '' }, undefined, { signal }))
  const coverage = useAsyncResource(dailyKey ? `${dailyKey}:coverage` : null, (signal) => api.research.participantCoverage(studyId, participantId ?? '', range ?? { startDate: '', endDate: '' }, { signal }))
  const detailDates = useAsyncResource(
    participantId && range ? `research-detail-dates:${studyId}:${participantId}:${metric}:${range.startDate}:${range.endDate}` : null,
    (signal) => api.research.participantDetailDates(studyId, participantId ?? '', metric, range ?? { startDate: '', endDate: '' }, { signal }),
  )

  useEffect(() => {
    if (detailDates.status !== 'ready') return
    setDetailDate((current) => current && detailDates.data.local_dates.includes(current) ? current : detailDates.data.local_dates.at(-1) ?? null)
  }, [detailDates])

  const steps = useAsyncResource(metric === 'steps' && participantId && detailDate ? `research-steps:${studyId}:${participantId}:${detailDate}` : null, (signal) =>
    api.research.participantSteps(studyId, participantId ?? '', detailDate ?? '', { signal }),
  )
  const heartRate = useAsyncResource(metric === 'heart_rate' && participantId && detailDate ? `research-heart-rate:${studyId}:${participantId}:${detailDate}` : null, (signal) =>
    api.research.participantHeartRate(studyId, participantId ?? '', detailDate ?? '', { signal }),
  )
  const sleep = useAsyncResource(metric === 'sleep' && participantId && detailDate ? `research-sleep:${studyId}:${participantId}:${detailDate}` : null, (signal) =>
    api.research.participantSleep(studyId, participantId ?? '', { startDate: detailDate ?? '', endDate: detailDate ?? '' }, { signal }),
  )

  return (
    <section className="page" aria-labelledby="research-participants-title">
      <header className="page-header">
        <p className="eyebrow">Research workspace</p>
        <h1 id="research-participants-title">Participants</h1>
        <p>Use coded identities only. Daily series reflect participant-local calendar dates, while raw-detail tables preserve UTC instants and the original offset.</p>
      </header>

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
          {!range ? <EmptyState title="Choose a study range first">Select inclusive dates on Study overview before inspecting a participant.</EmptyState> : null}
          {participant ? <section className="panel participant-heading"><div><span className="panel-label">Coded participant</span><h2>{participant.participant_code}</h2></div>{available.status === 'ready' ? <p>Stored daily history: {available.data.daily_first_date ? calendarDateLabel(available.data.daily_first_date) : '—'} to {available.data.daily_last_date ? calendarDateLabel(available.data.daily_last_date) : '—'}. Raw-detail availability is separate.</p> : available.status === 'loading' ? <LoadingState label="Checking available dates" /> : available.status === 'error' ? <ErrorState message={available.error.message} /> : null}</section> : null}
          {range && participant ? <section className="panel research-daily-panel" aria-labelledby="participant-daily-title"><div className="panel-heading"><div><span className="panel-label">Selected calendar range</span><h2 id="participant-daily-title">Daily trends</h2><p>{calendarDateLabel(range.startDate)} to {calendarDateLabel(range.endDate)}</p></div></div>{daily.status === 'loading' ? <LoadingState label="Loading daily values" /> : null}{daily.status === 'error' ? <ErrorState message={daily.error.message} /> : null}{daily.status === 'ready' ? <div className="trend-grid">{(['steps', 'heart_rate', 'sleep'] as MetricName[]).map((item) => <DailyLineChart key={item} rows={daily.data.rows} metric={item} startDate={range.startDate} endDate={range.endDate} />)}</div> : null}{coverage.status === 'loading' ? <LoadingState label="Checking metric availability" /> : null}{coverage.status === 'error' ? <ErrorState message={coverage.error.message} /> : null}{coverage.status === 'ready' ? <dl className="coverage-facts">{coverage.data.map((item) => <div key={item.metric}><dt>{metricLabel(item.metric)}</dt><dd>{item.available_days} daily dates; {item.raw_detail_days} detail dates</dd></div>)}</dl> : null}</section> : null}

          {range && participant ? <section className="panel detail-panel" aria-labelledby="research-detail-title"><div className="panel-heading"><div><span className="panel-label">Focused day inspector</span><h2 id="research-detail-title">Stored detail</h2><p>Only returned dates have stored detail. The inspector never infers measurements from a daily summary.</p></div><fieldset className="metric-selector"><legend>Detail type</legend>{(['steps', 'heart_rate', 'sleep'] as MetricName[]).map((item) => <label key={item}><input type="radio" name="research-detail-metric" checked={metric === item} onChange={() => setMetric(item)} />{metricLabel(item)}</label>)}</fieldset></div>{detailDates.status === 'loading' ? <LoadingState label="Checking detail-date availability" /> : null}{detailDates.status === 'error' ? <ErrorState message={detailDates.error.message} /> : null}{detailDates.status === 'ready' && !detailDates.data.local_dates.length ? <EmptyState title="No stored detail for this metric">The selected range may contain daily-only records. No detail rows are fabricated.</EmptyState> : null}{detailDates.status === 'ready' && detailDates.data.local_dates.length ? <label className="detail-date-label">Available participant-local date<select value={detailDate ?? ''} onChange={(event) => setDetailDate(event.target.value)}>{detailDates.data.local_dates.map((date) => <option value={date} key={date}>{calendarDateLabel(date)}</option>)}</select></label> : null}{metric === 'steps' && steps.status === 'loading' ? <LoadingState label="Loading stored step intervals" /> : null}{metric === 'steps' && steps.status === 'error' ? <ErrorState message={steps.error.message} /> : null}{metric === 'steps' && steps.status === 'ready' ? <><IntradayLineChart title="Step intervals" unit={steps.data.units.steps ?? 'steps'} originalObservationCount={steps.data.original_observation_count} aggregation={steps.data.aggregation} points={steps.data.rows.map((row) => ({ instant: row.start_time_utc, value: row.count }))} /><ResearchDetailTable headers={['UTC start', 'Original offset', 'UTC end', 'Count']} rows={steps.data.rows.map((row) => [formatUtcInstant(row.start_time_utc), formatOffset(row.start_offset_seconds), formatUtcInstant(row.end_time_utc), String(row.count)])} /></> : null}{metric === 'heart_rate' && heartRate.status === 'loading' ? <LoadingState label="Loading observed heart-rate samples" /> : null}{metric === 'heart_rate' && heartRate.status === 'error' ? <ErrorState message={heartRate.error.message} /> : null}{metric === 'heart_rate' && heartRate.status === 'ready' ? <><IntradayLineChart title="Observed heart-rate samples" unit={heartRate.data.units.heart_rate ?? 'beats per minute'} originalObservationCount={heartRate.data.original_observation_count} aggregation={heartRate.data.aggregation} points={heartRate.data.rows.map((row) => ({ instant: row.sample_time_utc, value: Number(row.beats_per_minute) }))} /><ResearchDetailTable headers={['UTC sample', 'Original offset', 'Observed value']} rows={heartRate.data.rows.map((row) => [formatUtcInstant(row.sample_time_utc), formatOffset(row.offset_seconds), `${row.beats_per_minute} beats per minute`])} /></> : null}{metric === 'sleep' && sleep.status === 'loading' ? <LoadingState label="Loading stored sleep sessions" /> : null}{metric === 'sleep' && sleep.status === 'error' ? <ErrorState message={sleep.error.message} /> : null}{metric === 'sleep' && sleep.status === 'ready' ? <SleepTimeline sessions={sleep.data.rows} /> : null}</section> : null}
        </div>
      </div>
    </section>
  )
}

function ResearchDetailTable({ headers, rows }: { headers: string[]; rows: string[][] }) {
  if (!rows.length) return <EmptyState title="No returned observations">This stored-detail request returned no rows for the selected date.</EmptyState>
  return <div className="detail-table-region" role="region" aria-label="Participant stored detail table" tabIndex={0}><table className="detail-table"><thead><tr>{headers.map((header) => <th key={header} scope="col">{header}</th>)}</tr></thead><tbody>{rows.map((row, index) => <tr key={`${row[0]}-${index}`}>{row.map((value, cell) => <td key={`${cell}-${value}`}>{value}</td>)}</tr>)}</tbody></table></div>
}

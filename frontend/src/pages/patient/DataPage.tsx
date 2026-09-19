import { useEffect, useState } from 'react'

import { useApi } from '../../api/context'
import type { MetricName } from '../../api/types'
import { IntradayLineChart, SleepTimeline } from '../../components/Charts'
import { EmptyState, ErrorState, LoadingState } from '../../components/State'
import { useAsyncResource } from '../../lib/async'
import { calendarDateLabel } from '../../lib/data'
import { formatOffset, formatUtcInstant } from '../../lib/time'

import { PatientRangeControls, usePatientRange } from './PatientRange'
import { PersonalTrends } from './PersonalTrends'

export function PatientDataPage() {
  const api = useApi()
  const { available, range, committedRange, setRange, setRangeIsValid } = usePatientRange()
  const [metric, setMetric] = useState<MetricName>('steps')
  const [detailDate, setDetailDate] = useState<string | null>(null)
  const detailDatesKey = range ? `patient-detail-dates:${metric}:${range.startDate}:${range.endDate}` : null
  const details = useAsyncResource(detailDatesKey, (signal) =>
    api.patient.detailDates(metric, range ?? { startDate: '', endDate: '' }, { signal }),
  )
  const detailsCurrent = details.key === detailDatesKey

  useEffect(() => {
    if (!detailsCurrent || details.status !== 'ready') return
    setDetailDate((current) => current && details.data.local_dates.includes(current) ? current : details.data.local_dates.at(-1) ?? null)
  }, [details, detailsCurrent])

  const selectedDetailKey = detailsCurrent && details.status === 'ready' && detailDate && details.data.local_dates.includes(detailDate)
    ? `${detailDatesKey}:${detailDate}`
    : null
  const stepsKey = metric === 'steps' && selectedDetailKey ? `patient-steps:${selectedDetailKey}` : null
  const heartRateKey = metric === 'heart_rate' && selectedDetailKey ? `patient-heart-rate:${selectedDetailKey}` : null
  const sleepKey = metric === 'sleep' && selectedDetailKey ? `patient-sleep:${selectedDetailKey}` : null
  const steps = useAsyncResource(stepsKey, (signal) => api.patient.steps(detailDate ?? '', { signal }))
  const heartRate = useAsyncResource(heartRateKey, (signal) => api.patient.heartRate(detailDate ?? '', { signal }))
  const sleep = useAsyncResource(sleepKey, (signal) => api.patient.sleep({ startDate: detailDate ?? '', endDate: detailDate ?? '' }, { signal }))

  return (
    <section className="page" aria-labelledby="my-data-title">
      <header className="page-header"><p className="eyebrow">Participant workspace</p><h1 id="my-data-title">My data</h1><p>Your charts use participant-local calendar dates. Missing days remain gaps; a recorded zero remains a recorded value.</p></header>
      {available.status === 'loading' ? <LoadingState label="Loading available personal dates" /> : null}
      {available.status === 'error' ? <ErrorState message={available.error.message} /> : null}
      {available.status === 'ready' && available.data.daily_last_date ? <section className="panel personal-scope"><div><span className="panel-label">Displayed local dates</span><p>Raw detail is only stored for selected dates; daily-only history is stated honestly below.</p></div><PatientRangeControls range={committedRange} onChange={setRange} onValidityChange={setRangeIsValid} bounds={{ first: available.data.daily_first_date, last: available.data.daily_last_date }} /></section> : null}
      <PersonalTrends range={range} availableStatus={available.status} hasAvailableHistory={Boolean(available.status === 'ready' && available.data.daily_last_date)} />
      <section className="panel detail-panel" aria-labelledby="detail-title">
        <div className="panel-heading"><div><span className="panel-label">Focused day inspector</span><h2 id="detail-title">Stored detail</h2></div><fieldset className="metric-selector"><legend>Detail type</legend>{(['steps', 'heart_rate', 'sleep'] as MetricName[]).map((item) => <label key={item}><input type="radio" name="patient-detail-metric" checked={metric === item} onChange={() => setMetric(item)} />{item === 'heart_rate' ? 'Heart rate' : item[0]?.toUpperCase() + item.slice(1)}</label>)}</fieldset></div>
        {!range ? <EmptyState title="Choose complete dates">Complete a valid inclusive date range before inspecting stored detail.</EmptyState> : null}
        {detailsCurrent && details.status === 'loading' ? <LoadingState label="Checking stored detail dates" /> : null}
        {detailsCurrent && details.status === 'error' ? <ErrorState message={details.error.message} /> : null}
        {detailsCurrent && details.status === 'ready' && details.data.local_dates.length === 0 ? <EmptyState title="No stored raw detail in this range">Daily-only history has summaries but no reconstructed intraday or sleep-session detail.</EmptyState> : null}
        {detailsCurrent && details.status === 'ready' && details.data.local_dates.length ? <label className="detail-date-label">Available local date<select value={detailDate ?? ''} onChange={(event) => setDetailDate(event.target.value)}>{details.data.local_dates.map((date) => <option key={date} value={date}>{calendarDateLabel(date)}</option>)}</select></label> : null}
        {metric === 'steps' && steps.key === stepsKey && steps.status === 'loading' ? <LoadingState label="Loading stored step intervals" /> : null}
        {metric === 'steps' && steps.key === stepsKey && steps.status === 'error' ? <ErrorState message={steps.error.message} /> : null}
        {metric === 'steps' && steps.key === stepsKey && steps.status === 'ready' ? <><IntradayLineChart title="Step intervals" unit="steps" originalObservationCount={steps.data.original_observation_count} aggregation={steps.data.aggregation} points={steps.data.rows.map((row) => ({ instant: row.start_time_utc, value: row.count }))} /><DetailTable headers={['UTC start', 'Original offset', 'UTC end', 'Count']} rows={steps.data.rows.map((row) => [formatUtcInstant(row.start_time_utc), formatOffset(row.start_offset_seconds), formatUtcInstant(row.end_time_utc), String(row.count)])} /></> : null}
        {metric === 'heart_rate' && heartRate.key === heartRateKey && heartRate.status === 'loading' ? <LoadingState label="Loading stored heart-rate samples" /> : null}
        {metric === 'heart_rate' && heartRate.key === heartRateKey && heartRate.status === 'error' ? <ErrorState message={heartRate.error.message} /> : null}
        {metric === 'heart_rate' && heartRate.key === heartRateKey && heartRate.status === 'ready' ? <><IntradayLineChart title="Observed heart-rate samples" unit="beats per minute" originalObservationCount={heartRate.data.original_observation_count} aggregation={heartRate.data.aggregation} points={heartRate.data.rows.map((row) => ({ instant: row.sample_time_utc, value: Number(row.beats_per_minute) }))} /><DetailTable headers={['UTC sample', 'Original offset', 'Observed value']} rows={heartRate.data.rows.map((row) => [formatUtcInstant(row.sample_time_utc), formatOffset(row.offset_seconds), `${row.beats_per_minute} beats per minute`])} /></> : null}
        {metric === 'sleep' && sleep.key === sleepKey && sleep.status === 'loading' ? <LoadingState label="Loading stored sleep sessions" /> : null}
        {metric === 'sleep' && sleep.key === sleepKey && sleep.status === 'error' ? <ErrorState message={sleep.error.message} /> : null}
        {metric === 'sleep' && sleep.key === sleepKey && sleep.status === 'ready' ? <SleepTimeline sessions={sleep.data.rows} /> : null}
      </section>
    </section>
  )
}

function DetailTable({ headers, rows }: { headers: string[]; rows: string[][] }) {
  if (!rows.length) return <EmptyState title="No returned observations">This selected date has no stored rows for the requested detail type.</EmptyState>
  return <div className="detail-table-region" role="region" aria-label="Stored detail table" tabIndex={0}><table className="detail-table"><thead><tr>{headers.map((header) => <th key={header} scope="col">{header}</th>)}</tr></thead><tbody>{rows.map((row, index) => <tr key={`${row[0]}-${index}`}>{row.map((value, cell) => <td key={`${cell}-${value}`}>{value}</td>)}</tr>)}</tbody></table></div>
}

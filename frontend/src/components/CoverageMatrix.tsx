import { useEffect, useMemo, useState } from 'react'

import type { CohortDateCoverage, MetricName } from '../api/types'
import { calendarDateLabel, calendarDates } from '../lib/data'

type Bucket = { label: string; headerLabel: string; dates: string[]; yearLabel: string }
type CoverageState = { name: 'raw' | 'daily' | 'none'; rawDays: number; dailyDays: number }
type SelectedCell = { participantCode: string; metric: MetricName; bucket: Bucket; state: CoverageState; scope: string }

function dateFromParts(value: string): Date {
  const [year, month, day] = value.split('-').map(Number)
  return new Date(Date.UTC(year, month - 1, day))
}

function bucketLabel(dates: string[]): string {
  if (dates.length === 1) return calendarDateLabel(dates[0] ?? '')
  const first = calendarDateLabel(dates[0] ?? '')
  const last = calendarDateLabel(dates.at(-1) ?? '')
  return `${first} – ${last}`
}

function yearLabel(dates: string[]): string {
  return [...new Set(dates.map((date) => date.slice(0, 4)))].join('/')
}

function shortDateLabel(value: string): string {
  const [year, month, day] = value.split('-').map(Number)
  return new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' }).format(new Date(Date.UTC(year, month - 1, day)))
}

function headerLabel(dates: string[]): string {
  if (dates.length === 1) return shortDateLabel(dates[0] ?? '')
  return `${shortDateLabel(dates[0] ?? '')} – ${shortDateLabel(dates.at(-1) ?? '')}`
}

export function coverageBuckets(startDate: string, endDate: string): Bucket[] {
  const dates = calendarDates(startDate, endDate)
  if (dates.length <= 42) return dates.map((date) => ({ label: calendarDateLabel(date), headerLabel: shortDateLabel(date), dates: [date], yearLabel: date.slice(0, 4) }))
  const groups = new Map<string, string[]>()
  for (const date of dates) {
    const instant = dateFromParts(date)
    instant.setUTCDate(instant.getUTCDate() - instant.getUTCDay())
    const weekStart = instant.toISOString().slice(0, 10)
    const group = groups.get(weekStart) ?? []
    group.push(date)
    groups.set(weekStart, group)
  }
  return [...groups.values()].map((group) => ({ label: bucketLabel(group), headerLabel: headerLabel(group), dates: group, yearLabel: yearLabel(group) }))
}

function coverageState(rows: CohortDateCoverage['rows'], metric: MetricName, dates: string[]): CoverageState {
  const dateSet = new Set(dates)
  const relevant = rows.filter((row) => row.metric === metric && dateSet.has(row.local_date))
  const rawDays = relevant.filter((row) => row.raw_detail_available).length
  const dailyDays = relevant.filter((row) => row.daily_available).length
  if (rawDays > 0) return { name: 'raw', rawDays, dailyDays }
  if (dailyDays > 0) return { name: 'daily', rawDays, dailyDays }
  return { name: 'none', rawDays, dailyDays }
}

function metricLabel(metric: MetricName): string {
  return metric === 'heart_rate' ? 'Heart rate' : metric[0]?.toUpperCase() + metric.slice(1)
}

function cellDescription(participantCode: string, bucket: Bucket, metric: MetricName, state: CoverageState): string {
  const dateWord = bucket.dates.length === 1 ? 'date' : 'dates'
  return `${participantCode}, ${bucket.label}, ${metricLabel(metric)}: ${state.dailyDays} daily records and ${state.rawDays} raw-detail ${dateWord} of ${bucket.dates.length} calendar ${dateWord}`
}

export function CoverageMatrix({
  rows,
  metric,
  startDate,
  endDate,
  onParticipant,
}: {
  rows: CohortDateCoverage[]
  metric: MetricName
  startDate: string
  endDate: string
  onParticipant: (participantId: string) => void
}) {
  const buckets = useMemo(() => coverageBuckets(startDate, endDate), [endDate, startDate])
  const weekly = buckets.some((bucket) => bucket.dates.length > 1)
  const scope = `${metric}:${startDate}:${endDate}`
  const [selected, setSelected] = useState<SelectedCell | null>(null)
  useEffect(() => { setSelected(null) }, [scope])
  const activeSelection = selected?.scope === scope ? selected : null

  return (
    <>
      <div className="matrix-scroll-region" role="region" aria-label="Participant coverage matrix" tabIndex={0}>
        <table className="coverage-matrix">
          <thead>
            <tr>
              <th scope="col">Participant</th>
              {buckets.map((bucket) => <th key={bucket.label} scope="col" title={bucket.label}><span>{bucket.headerLabel}</span><small>{bucket.yearLabel}</small></th>)}
            </tr>
          </thead>
          <tbody>
            {rows.map((participant) => (
              <tr key={participant.participant_id}>
                <th scope="row"><button type="button" className="code-button" onClick={() => onParticipant(participant.participant_id)}>{participant.participant_code}</button></th>
                {buckets.map((bucket) => {
                  const state = coverageState(participant.rows, metric, bucket.dates)
                  const selectedCell = activeSelection?.participantCode === participant.participant_code && activeSelection.bucket.label === bucket.label
                  return <td key={bucket.label}><button type="button" className={`coverage-cell coverage-${state.name}`} aria-pressed={selectedCell} aria-label={cellDescription(participant.participant_code, bucket, metric, state)} onClick={() => setSelected({ participantCode: participant.participant_code, metric, bucket, state, scope })}><span className="coverage-count">{state.dailyDays}/{bucket.dates.length}</span>{state.rawDays ? <span className="coverage-raw-count">r{state.rawDays}</span> : null}</button></td>
                })}
              </tr>
            ))}
          </tbody>
        </table>
        {weekly ? <p className="matrix-note">Each cell shows daily records over the actual calendar-day denominator; <b>r</b> marks stored raw-detail dates. Select a cell for its exact dates and counts. Availability is not wear or adherence.</p> : null}
      </div>
      {activeSelection ? <section className="coverage-inspector" aria-live="polite"><span className="panel-label">Selected coverage cell</span><h3>{activeSelection.participantCode} · {metricLabel(activeSelection.metric)}</h3><p>{activeSelection.state.dailyDays} daily record{activeSelection.state.dailyDays === 1 ? '' : 's'}; {activeSelection.state.rawDays} raw-detail date{activeSelection.state.rawDays === 1 ? '' : 's'}; {activeSelection.bucket.dates.length} calendar date{activeSelection.bucket.dates.length === 1 ? '' : 's'} in this {activeSelection.bucket.dates.length < 7 ? 'partial week' : 'week'}.</p><dl><div><dt>Calendar dates</dt><dd>{activeSelection.bucket.label}</dd></div><div><dt>Stored daily records</dt><dd>{activeSelection.state.dailyDays} of {activeSelection.bucket.dates.length}</dd></div><div><dt>Stored raw detail</dt><dd>{activeSelection.state.rawDays} date{activeSelection.state.rawDays === 1 ? '' : 's'}</dd></div></dl></section> : null}
    </>
  )
}

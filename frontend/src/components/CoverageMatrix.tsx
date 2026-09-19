import type { CohortDateCoverage, MetricName } from '../api/types'
import { calendarDateLabel, calendarDates } from '../lib/data'

type Bucket = { label: string; dates: string[] }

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

export function coverageBuckets(startDate: string, endDate: string): Bucket[] {
  const dates = calendarDates(startDate, endDate)
  if (dates.length <= 42) return dates.map((date) => ({ label: calendarDateLabel(date), dates: [date] }))
  const groups = new Map<string, string[]>()
  for (const date of dates) {
    const instant = dateFromParts(date)
    instant.setUTCDate(instant.getUTCDate() - instant.getUTCDay())
    const weekStart = instant.toISOString().slice(0, 10)
    const group = groups.get(weekStart) ?? []
    group.push(date)
    groups.set(weekStart, group)
  }
  return [...groups.values()].map((group) => ({ label: bucketLabel(group), dates: group }))
}

function coverageState(rows: CohortDateCoverage['rows'], metric: MetricName, dates: string[]) {
  const relevant = rows.filter((row) => row.metric === metric && dates.includes(row.local_date))
  const rawDays = relevant.filter((row) => row.raw_detail_available).length
  const dailyDays = relevant.filter((row) => row.daily_available).length
  if (rawDays > 0) return { name: 'raw', rawDays, dailyDays }
  if (dailyDays > 0) return { name: 'daily', rawDays, dailyDays }
  return { name: 'none', rawDays, dailyDays }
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
  const buckets = coverageBuckets(startDate, endDate)
  const weekly = buckets.some((bucket) => bucket.dates.length > 1)
  return (
    <div className="matrix-scroll-region" role="region" aria-label="Participant coverage matrix" tabIndex={0}>
      <table className="coverage-matrix">
        <thead>
          <tr>
            <th scope="col">Participant</th>
            {buckets.map((bucket) => <th key={bucket.label} scope="col" title={bucket.label}>{bucket.label}</th>)}
          </tr>
        </thead>
        <tbody>
          {rows.map((participant) => (
            <tr key={participant.participant_id}>
              <th scope="row"><button type="button" className="code-button" onClick={() => onParticipant(participant.participant_id)}>{participant.participant_code}</button></th>
              {buckets.map((bucket) => {
                const state = coverageState(participant.rows, metric, bucket.dates)
                const readable = state.name === 'none'
                  ? 'no stored observation'
                  : `${state.rawDays} raw-detail and ${state.dailyDays} daily-available ${state.dailyDays === 1 ? 'day' : 'days'} of ${bucket.dates.length}`
                return <td key={bucket.label}><span className={`coverage-cell coverage-${state.name}`} aria-label={`${participant.participant_code}, ${bucket.label}: ${readable}`} /></td>
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {weekly ? <p className="matrix-note">Weekly cells state how many of the selected calendar days have stored daily or raw-detail records; they do not imply complete weeks, wear, or adherence.</p> : null}
    </div>
  )
}

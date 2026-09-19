import { useState } from 'react'

import type { DailyTrendRow, MetricName, SleepSession } from '../api/types'
import { calendarDateLabel, calendarDates, dailySeries } from '../lib/data'
import { formatMeasure, formatOffset, formatUtcInstant } from '../lib/time'

type Point = { x: number; y: number; value: number; date: string }

function lineSegments(points: Array<Point | null>): string[] {
  const segments: string[] = []
  let current: Point[] = []
  const finish = () => {
    if (!current.length) return
    segments.push(current.map((point, index) => `${index ? 'L' : 'M'} ${point.x.toFixed(1)} ${point.y.toFixed(1)}`).join(' '))
    current = []
  }
  for (const point of points) {
    if (point) current.push(point)
    else finish()
  }
  finish()
  return segments
}

function chartPoints(values: Array<{ date: string; value: number | null }>, width: number, height: number): Array<Point | null> {
  const numeric = values.flatMap((item) => item.value === null ? [] : [item.value])
  if (!numeric.length) return values.map(() => null)
  const min = Math.min(0, ...numeric)
  const max = Math.max(...numeric, min + 1)
  const span = max - min || 1
  const padding = 12
  return values.map((item, index) => {
    if (item.value === null) return null
    const x = padding + (index / Math.max(1, values.length - 1)) * (width - padding * 2)
    const y = height - padding - ((item.value - min) / span) * (height - padding * 2)
    return { x, y, value: item.value, date: item.date }
  })
}

const metricTitle: Record<MetricName, string> = {
  steps: 'Steps',
  heart_rate: 'Mean observed heart rate',
  sleep: 'Minutes asleep',
}

const metricUnit: Record<MetricName, string> = {
  steps: 'steps',
  heart_rate: 'beats per minute',
  sleep: 'minutes asleep',
}

export function DailyLineChart({
  rows,
  metric,
  startDate,
  endDate,
  compact = false,
}: {
  rows: DailyTrendRow[]
  metric: MetricName
  startDate: string
  endDate: string
  compact?: boolean
}) {
  const [valuesOpen, setValuesOpen] = useState(false)
  const metricRows = rows.filter((row) => row.metric === metric)
  const values = dailySeries(calendarDates(startDate, endDate), metricRows)
  const rowsByDate = new Map(metricRows.map((row) => [row.local_date, row]))
  const present = values.filter((point) => point.value !== null)
  const missing = values.length - present.length
  const width = 760
  const height = compact ? 126 : 206
  const points = chartPoints(values, width, height)
  const segments = lineSegments(points)
  const zeroes = points.filter((point) => point?.value === 0)
  const singlePoint = present.length === 1 ? points.find((point) => point !== null) ?? null : null
  const maximum = present.length ? Math.max(...present.map((point) => point.value ?? 0)) : null
  const minimum = present.length ? Math.min(...present.map((point) => point.value ?? 0)) : null
  const description = `${present.length} recorded ${present.length === 1 ? 'day' : 'days'} and ${missing} missing ${missing === 1 ? 'day' : 'days'} from ${calendarDateLabel(startDate)} to ${calendarDateLabel(endDate)}. Missing dates are gaps; recorded zero remains a value. Units: ${metricUnit[metric]}.`

  return (
    <figure className={`chart-figure ${compact ? 'chart-compact' : ''}`}>
      <figcaption><strong>{metricTitle[metric]}</strong><span>{metricUnit[metric]}</span></figcaption>
      {present.length ? (
        <svg className="line-chart" viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`${metricTitle[metric]}. ${description}`}>
          <title>{metricTitle[metric]}</title>
          <line x1="12" x2={width - 12} y1={height - 12} y2={height - 12} className="chart-axis" />
          <text x="12" y="19" className="chart-tick">{maximum === null ? '—' : formatMeasure(maximum)}</text>
          <text x="12" y={height - 18} className="chart-tick">0</text>
          <text x="12" y={height - 1} className="chart-date-label">{calendarDateLabel(startDate)}</text>
          <text x={width - 12} y={height - 1} textAnchor="end" className="chart-date-label">{calendarDateLabel(endDate)}</text>
          {segments.map((segment) => <path key={segment} d={segment} className={`chart-line chart-${metric}`} fill="none" />)}
          {zeroes.map((point) => point ? <circle key={point.date} cx={point.x} cy={point.y} r="3.5" className="chart-zero" /> : null)}
          {singlePoint ? <><circle cx={singlePoint.x} cy={singlePoint.y} r="4" className={`chart-single-point chart-${metric}`} /><text x={singlePoint.x + 7} y={singlePoint.y < 29 ? singlePoint.y + 15 : singlePoint.y - 7} className="chart-value-label">{formatMeasure(singlePoint.value, metricUnit[metric])}</text></> : null}
        </svg>
      ) : <div className="chart-empty">No stored {metricTitle[metric].toLowerCase()} values fall in this selected calendar range.</div>}
      {present.length ? <p className="chart-axis-context"><span><b>0</b> baseline</span><span><b>{formatMeasure(maximum)}</b> high value</span><span>Recorded range: {formatMeasure(minimum, metricUnit[metric])} to {formatMeasure(maximum, metricUnit[metric])}</span></p> : null}
      <p className="chart-summary">{description}</p>
      <details className="daily-values" onToggle={(event) => setValuesOpen(event.currentTarget.open)}><summary>Read daily values</summary>{valuesOpen ? <div className="detail-table-region" role="region" aria-label={`${metricTitle[metric]} daily values`} tabIndex={0}><table className="detail-table"><thead><tr><th scope="col">Participant-local date</th><th scope="col">Recorded value</th><th scope="col">Stored record</th></tr></thead><tbody>{values.map((point) => { const row = rowsByDate.get(point.date); const status = point.value === null ? row ? 'Daily value is null' : 'No daily record' : row?.raw_observation_count ? `Daily summary; ${row.raw_observation_count} raw observations` : 'Daily summary'; return <tr key={point.date}><td>{calendarDateLabel(point.date)}</td><td>{point.value === null ? '—' : formatMeasure(point.value, metricUnit[metric])}</td><td>{status}</td></tr> })}</tbody></table></div> : null}</details>
    </figure>
  )
}

export function IntradayLineChart({
  title,
  unit,
  points,
  originalObservationCount,
  aggregation,
}: {
  title: string
  unit: string
  points: Array<{ instant: string; value: number }>
  originalObservationCount: number
  aggregation: string
}) {
  const numeric = points.map((point) => ({ date: point.instant, value: point.value }))
  const plotted = chartPoints(numeric, 760, 180).filter((point): point is Point => point !== null)
  const path = plotted.map((point, index) => `${index ? 'L' : 'M'} ${point.x.toFixed(1)} ${point.y.toFixed(1)}`).join(' ')
  return (
    <figure className="chart-figure detail-chart">
      <figcaption><strong>{title}</strong><span>{unit}</span></figcaption>
      {plotted.length ? <svg className="line-chart" viewBox="0 0 760 180" role="img" aria-label={`${title}: ${plotted.length} returned points from ${originalObservationCount} original observations. ${aggregation}. UTC instants are shown with original offsets in the table.`}><path d={path} className="chart-line chart-detail" fill="none" /></svg> : <div className="chart-empty">No stored raw-detail rows were returned for this date.</div>}
      <p className="chart-summary">{plotted.length} returned plotting points from {originalObservationCount} original observations. {aggregation}. UTC instants and original offsets remain distinct.</p>
    </figure>
  )
}

const sleepColors: Record<string, string> = {
  awake: '#bf8543', deep: '#1d5b57', light: '#8eb2a1', rem: '#627b94', asleep: '#4d887d', restless: '#c19e70', unknown: '#a7ada6',
}

export function SleepTimeline({ sessions }: { sessions: SleepSession[] }) {
  if (!sessions.length) return <div className="chart-empty">No stored sleep sessions are available for these selected local end dates.</div>
  return (
    <div className="sleep-timeline" aria-label="Sleep sessions with UTC instants and original offsets">
      {sessions.map((session) => (
        <article className="sleep-session" key={session.session_revision_id}>
          <header><strong>Ends {calendarDateLabel(session.end_local_date)}</strong><span>{session.stages_status} stages · {session.synthetic_status}</span></header>
          <p>{formatUtcInstant(session.start_time_utc)} ({formatOffset(session.start_offset_seconds)}) to {formatUtcInstant(session.end_time_utc)} ({formatOffset(session.end_offset_seconds)}). Asleep duration: {formatMeasure(session.asleep_minutes, 'minutes')}.</p>
          {session.stages.length ? <div className="sleep-stages">{session.stages.map((stage) => <span key={stage.position} style={{ background: sleepColors[stage.stage_type] ?? sleepColors.unknown }} title={`${stage.stage_type}: ${formatUtcInstant(stage.start_time_utc)} to ${formatUtcInstant(stage.end_time_utc)}`}>{stage.stage_type}</span>)}</div> : <p className="chart-summary">Stages are {session.stages_status}; an absent duration remains unknown, not zero.</p>}
        </article>
      ))}
    </div>
  )
}

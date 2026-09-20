import { useEffect, useRef, useState } from 'react'
import type { RefObject } from 'react'

import type { DailyTrendRow, MetricName, SleepSession, SleepStage } from '../api/types'
import { calendarDateLabel, calendarDates, dailySeries, decimalValue } from '../lib/data'
import { formatMeasure, formatOffset, formatUtcInstant } from '../lib/time'

type Point = { x: number; y: number; value: number; date: string }
type TimedPoint = Point & { instant: string; instantMs: number }

const dailyWidth = 360
const detailWidth = 720
const narrowDetailWidth = 360
const detailHeight = 212
const narrowDetailContainerWidth = 600
const utcTimeFormatter = new Intl.DateTimeFormat('en-US', {
  timeZone: 'UTC', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', hour12: false,
})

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

function scaleDomain(values: number[], includeZero: boolean): { minimum: number; maximum: number } {
  let minimum = includeZero ? Math.min(0, ...values) : Math.min(...values)
  let maximum = Math.max(...values)
  if (minimum === maximum) {
    if (includeZero) maximum = minimum + 1
    else {
      minimum = Math.max(0, minimum - 1)
      maximum += 1
    }
  }
  return { minimum, maximum }
}

function chartPoints(
  values: Array<{ date: string; value: number | null }>,
  width: number,
  height: number,
  includeZero: boolean,
): {
  points: Array<Point | null>
  minimum: number | null
  maximum: number | null
  observedMinimum: number | null
  observedMaximum: number | null
  left: number
  right: number
  top: number
  bottom: number
} {
  const numeric = values.flatMap((item) => item.value === null ? [] : [item.value])
  const left = 45
  const right = 12
  const top = 24
  const bottom = 37
  if (!numeric.length) return {
    points: values.map(() => null), minimum: null, maximum: null, observedMinimum: null, observedMaximum: null, left, right, top, bottom,
  }
  const { minimum, maximum } = scaleDomain(numeric, includeZero)
  const observedMinimum = Math.min(...numeric)
  const observedMaximum = Math.max(...numeric)
  const span = maximum - minimum || 1
  return {
    minimum,
    maximum,
    observedMinimum,
    observedMaximum,
    left,
    right,
    top,
    bottom,
    points: values.map((item, index) => {
      if (item.value === null) return null
      const x = left + (index / Math.max(1, values.length - 1)) * (width - left - right)
      const y = height - bottom - ((item.value - minimum) / span) * (height - top - bottom)
      return { x, y, value: item.value, date: item.date }
    }),
  }
}

function parseTimedPoints(points: Array<{ instant: string; value: number }>): Array<{ instant: string; instantMs: number; value: number }> {
  return points.flatMap((point) => {
    const instantMs = Date.parse(point.instant)
    return Number.isFinite(instantMs) && Number.isFinite(point.value) ? [{ ...point, instantMs }] : []
  }).sort((left, right) => left.instantMs - right.instantMs)
}

function timedChartPoints(points: Array<{ instant: string; instantMs: number; value: number }>, width: number, height: number): {
  points: TimedPoint[]; minimum: number; maximum: number; startMs: number; endMs: number; left: number; right: number; top: number; bottom: number
} | null {
  if (!points.length) return null
  const left = 48
  const right = 14
  const top = 24
  const bottom = 38
  const { minimum, maximum } = scaleDomain(points.map((point) => point.value), false)
  const first = points[0]!
  const last = points.at(-1)!
  const padding = first.instantMs === last.instantMs ? 30 * 60_000 : 0
  const startMs = first.instantMs - padding
  const endMs = last.instantMs + padding
  const elapsed = Math.max(1, endMs - startMs)
  const span = maximum - minimum || 1
  return {
    minimum,
    maximum,
    startMs,
    endMs,
    left,
    right,
    top,
    bottom,
    points: points.map((point) => ({
      ...point,
      date: point.instant,
      x: left + ((point.instantMs - startMs) / elapsed) * (width - left - right),
      y: height - bottom - ((point.value - minimum) / span) * (height - top - bottom),
    })),
  }
}

function timedLineSegments(points: TimedPoint[]): string[] {
  const maxContinuousGapMs = 30 * 60_000
  const segments: TimedPoint[][] = []
  let current: TimedPoint[] = []
  for (const point of points) {
    const previous = current.at(-1)
    if (previous && point.instantMs - previous.instantMs > maxContinuousGapMs) {
      segments.push(current)
      current = []
    }
    current.push(point)
  }
  if (current.length) segments.push(current)
  return segments.map((segment) => segment.map((point, index) => `${index ? 'L' : 'M'} ${point.x.toFixed(1)} ${point.y.toFixed(1)}`).join(' '))
}

function utcTimeLabel(instantMs: number): string {
  return `${utcTimeFormatter.format(new Date(instantMs))} UTC`
}

function useNarrowViewport(): boolean {
  const query = '(max-width: 720px)'
  const [narrow, setNarrow] = useState(() => typeof window.matchMedia === 'function' && window.matchMedia(query).matches)

  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return
    const media = window.matchMedia(query)
    const update = () => setNarrow(media.matches)
    update()
    media.addEventListener('change', update)
    return () => media.removeEventListener('change', update)
  }, [])

  return narrow
}

function useNarrowDetailChart(): { detailRef: RefObject<HTMLElement | null>; narrow: boolean } {
  const detailRef = useRef<HTMLElement | null>(null)
  const viewportNarrow = useNarrowViewport()
  const [containerNarrow, setContainerNarrow] = useState(false)

  useEffect(() => {
    const element = detailRef.current
    if (!element) return
    const update = (width: number) => {
      if (!Number.isFinite(width) || width <= 0) return
      setContainerNarrow(width < narrowDetailContainerWidth)
    }
    update(element.getBoundingClientRect().width)
    if (typeof ResizeObserver !== 'function') return
    const observer = new ResizeObserver((entries) => {
      const entry = entries[0]
      if (entry) update(entry.contentRect.width)
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  return { detailRef, narrow: viewportNarrow || containerNarrow }
}

function titleCase(value: string): string {
  return value ? value[0]!.toUpperCase() + value.slice(1) : value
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
  const metricRows = rows.filter((row) => row.metric === metric)
  const values = dailySeries(calendarDates(startDate, endDate), metricRows)
  const present = values.filter((point) => point.value !== null)
  const missing = values.length - present.length
  const height = compact ? 148 : 192
  const chart = chartPoints(values, dailyWidth, height, metric !== 'heart_rate')
  const segments = lineSegments(chart.points)
  const singlePoint = present.length === 1 ? chart.points.find((point) => point !== null) ?? null : null
  const description = `${present.length} recorded ${present.length === 1 ? 'day' : 'days'} and ${missing} missing ${missing === 1 ? 'day' : 'days'} from ${calendarDateLabel(startDate)} to ${calendarDateLabel(endDate)}. Missing dates are gaps; recorded zero remains a value. Units: ${metricUnit[metric]}.`

  return (
    <figure className={`chart-figure ${compact ? 'chart-compact' : ''}`}>
      <figcaption><strong>{metricTitle[metric]}</strong><span>{metricUnit[metric]}</span></figcaption>
      {present.length ? (
        <svg className="line-chart" viewBox={`0 0 ${dailyWidth} ${height}`} role="img" aria-label={`${metricTitle[metric]}. ${description}`}>
          <title>{metricTitle[metric]}</title>
          <line x1={chart.left} x2={dailyWidth - chart.right} y1={height - chart.bottom} y2={height - chart.bottom} className="chart-axis" />
          <line x1={chart.left} x2={chart.left} y1={chart.top} y2={height - chart.bottom} className="chart-axis" />
          <text x={chart.left - 5} y={chart.top + 3} textAnchor="end" className="chart-tick">{formatMeasure(chart.maximum)}</text>
          <text x={chart.left - 5} y={height - chart.bottom + 3} textAnchor="end" className="chart-tick">{formatMeasure(chart.minimum)}</text>
          {startDate === endDate ? <text x={dailyWidth / 2} y={height - 8} textAnchor="middle" className="chart-date-label">{calendarDateLabel(startDate)}</text> : <><text x={chart.left} y={height - 8} className="chart-date-label">{calendarDateLabel(startDate)}</text><text x={dailyWidth - chart.right} y={height - 8} textAnchor="end" className="chart-date-label">{calendarDateLabel(endDate)}</text></>}
          {segments.map((segment) => <path key={segment} d={segment} className={`chart-line chart-${metric}`} fill="none" />)}
          {chart.points.map((point) => point ? <circle key={point.date} cx={point.x} cy={point.y} r={point.value === 0 ? 3.4 : 2.8} className={`chart-data-point ${point.value === 0 ? 'chart-zero' : `chart-${metric}`}`}><title>{`${calendarDateLabel(point.date)}: ${formatMeasure(point.value, metricUnit[metric])}`}</title></circle> : null)}
          {singlePoint ? <text x={singlePoint.x + 6} y={singlePoint.y < 35 ? singlePoint.y + 15 : singlePoint.y - 7} className="chart-value-label">{formatMeasure(singlePoint.value, metricUnit[metric])}</text> : null}
        </svg>
      ) : <div className="chart-empty">No stored {metricTitle[metric].toLowerCase()} values fall in this selected calendar range.</div>}
      {present.length ? <p className="chart-axis-context"><span><b>{formatMeasure(chart.observedMinimum)}</b> observed low value</span><span><b>{formatMeasure(chart.observedMaximum)}</b> observed high value</span><span>Values by participant-local date</span></p> : null}
      <p className="chart-summary">{description}</p>
    </figure>
  )
}

export function DailyValuesTable({ rows, startDate, endDate }: { rows: DailyTrendRow[]; startDate: string; endDate: string }) {
  const rowsByMetric = new Map<MetricName, Map<string, DailyTrendRow>>([
    ['steps', new Map()],
    ['heart_rate', new Map()],
    ['sleep', new Map()],
  ])
  for (const row of rows) rowsByMetric.get(row.metric)?.set(row.local_date, row)
  const dates = calendarDates(startDate, endDate)
  const renderedValue = (metric: MetricName, date: string) => formatMeasure(decimalValue(rowsByMetric.get(metric)?.get(date) ?? { value_integer: null, value_decimal: null }), metricUnit[metric])
  const recordState = (metric: MetricName, date: string) => {
    const row = rowsByMetric.get(metric)?.get(date)
    if (!row) return 'No daily record'
    if (decimalValue(row) === null) return 'Daily value is null'
    return row.raw_observation_count ? `Daily summary; ${row.raw_observation_count} raw observations` : 'Daily summary'
  }
  return (
    <section className="daily-values-panel" aria-labelledby="daily-values-title">
      <div className="panel-heading"><div><span className="panel-label">Readable daily history</span><h2 id="daily-values-title">Daily values</h2><p>Each row is a participant-local calendar date. An em dash means the summary value is unavailable; zero remains a recorded value.</p></div></div>
      <div className="detail-table-region" role="region" aria-label="Daily value table" tabIndex={0}>
        <table className="detail-table daily-value-table"><thead><tr><th scope="col">Participant-local date</th><th scope="col">Steps</th><th scope="col">Mean observed heart rate</th><th scope="col">Minutes asleep</th><th scope="col">Stored record status</th></tr></thead><tbody>{dates.map((date) => <tr key={date}><td>{calendarDateLabel(date)}</td><td>{renderedValue('steps', date)}</td><td>{renderedValue('heart_rate', date)}</td><td>{renderedValue('sleep', date)}</td><td>{(['steps', 'heart_rate', 'sleep'] as MetricName[]).map((metric) => `${metricTitle[metric]}: ${recordState(metric, date)}`).join(' · ')}</td></tr>)}</tbody></table>
      </div>
    </section>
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
  const { detailRef, narrow } = useNarrowDetailChart()
  const width = narrow ? narrowDetailWidth : detailWidth
  const parsed = parseTimedPoints(points)
  const chart = timedChartPoints(parsed, width, detailHeight)
  const segments = chart ? timedLineSegments(chart.points) : []
  return (
    <figure ref={detailRef} className={`chart-figure detail-chart ${narrow ? 'detail-chart-narrow' : ''}`}>
      <figcaption><strong>{title}</strong><span>{unit}</span></figcaption>
      {chart ? <svg className="line-chart" viewBox={`0 0 ${width} ${detailHeight}`} role="img" aria-label={`${title}: ${chart.points.length} returned points from ${originalObservationCount} original observations. UTC time is proportional; lines break across gaps longer than 30 minutes. ${aggregation}.`}>
        <title>{title}</title>
        <line x1={chart.left} x2={width - chart.right} y1={detailHeight - chart.bottom} y2={detailHeight - chart.bottom} className="chart-axis" />
        <line x1={chart.left} x2={chart.left} y1={chart.top} y2={detailHeight - chart.bottom} className="chart-axis" />
        <text x={chart.left - 5} y={chart.top + 3} textAnchor="end" className="chart-tick">{formatMeasure(chart.maximum)}</text>
        <text x={chart.left - 5} y={detailHeight - chart.bottom + 3} textAnchor="end" className="chart-tick">{formatMeasure(chart.minimum)}</text>
        <text x={chart.left} y={detailHeight - 10} className="chart-date-label">{utcTimeLabel(chart.startMs)}</text>
        <text x={width - chart.right} y={detailHeight - 10} textAnchor="end" className="chart-date-label">{utcTimeLabel(chart.endMs)}</text>
        {segments.map((segment) => <path key={segment} d={segment} className="chart-line chart-detail" fill="none" />)}
        {chart.points.map((point) => <circle key={`${point.instant}-${point.value}`} cx={point.x} cy={point.y} r="3" className="chart-detail-point"><title>{`${utcTimeLabel(point.instantMs)}: ${formatMeasure(point.value, unit)}`}</title></circle>)}
      </svg> : <div className="chart-empty">No stored raw-detail rows were returned for this date.</div>}
      {chart ? <p className="chart-axis-context"><span><b>UTC time</b> {utcTimeLabel(chart.startMs)} to {utcTimeLabel(chart.endMs)}</span><span><b>{formatMeasure(chart.minimum)}</b> to <b>{formatMeasure(chart.maximum)}</b> {unit}</span></p> : null}
      <p className="chart-summary">{chart?.points.length ?? 0} returned plotting points from {originalObservationCount} original observations. {aggregation}. The chart uses UTC elapsed time and breaks lines across gaps over 30 minutes; the table below preserves each original offset.</p>
    </figure>
  )
}

const sleepColors: Record<string, string> = {
  awake: 'var(--fw-stage-awake)',
  deep: 'var(--fw-stage-deep)',
  light: 'var(--fw-stage-light)',
  rem: 'var(--fw-stage-rem)',
  asleep: 'var(--fw-stage-asleep)',
  restless: 'var(--fw-stage-restless)',
  unknown: 'var(--fw-stage-unknown)',
}

type PositionedStage = SleepStage & { left: number; width: number; durationPercent: number }

function positionedStages(session: SleepSession): PositionedStage[] {
  const sessionStart = Date.parse(session.start_time_utc)
  const sessionEnd = Date.parse(session.end_time_utc)
  const sessionDuration = sessionEnd - sessionStart
  if (!Number.isFinite(sessionStart) || !Number.isFinite(sessionEnd) || sessionDuration <= 0) return []
  return session.stages.flatMap((stage) => {
    const stageStart = Date.parse(stage.start_time_utc)
    const stageEnd = Date.parse(stage.end_time_utc)
    if (!Number.isFinite(stageStart) || !Number.isFinite(stageEnd) || stageEnd <= stageStart) return []
    const left = Math.max(0, Math.min(100, ((stageStart - sessionStart) / sessionDuration) * 100))
    const right = Math.max(0, Math.min(100, ((stageEnd - sessionStart) / sessionDuration) * 100))
    const width = Math.max(0, right - left)
    return width ? [{ ...stage, left, width, durationPercent: ((stageEnd - stageStart) / sessionDuration) * 100 }] : []
  })
}

function stageDescription(stage: SleepStage): string {
  return `${titleCase(stage.stage_type)} stage: ${formatUtcInstant(stage.start_time_utc)} (${formatOffset(stage.start_offset_seconds)}) to ${formatUtcInstant(stage.end_time_utc)} (${formatOffset(stage.end_offset_seconds)}).`
}

export function SleepTimeline({ sessions }: { sessions: SleepSession[] }) {
  const [selectedKey, setSelectedKey] = useState<string | null>(null)
  if (!sessions.length) return <div className="chart-empty">No stored sleep sessions are available for these selected local end dates.</div>
  return (
    <div className="sleep-timeline" aria-label="Sleep sessions with UTC instants and original offsets">
      {sessions.map((session) => {
        const stages = positionedStages(session)
        const selected = stages.find((stage) => `${session.session_revision_id}:${stage.position}` === selectedKey) ?? null
        return <article className="sleep-session" key={session.session_revision_id}>
          <header><strong>Ends {calendarDateLabel(session.end_local_date)}</strong><span>{session.stages_status} stages · {session.synthetic_status}</span></header>
          <p>{formatUtcInstant(session.start_time_utc)} ({formatOffset(session.start_offset_seconds)}) to {formatUtcInstant(session.end_time_utc)} ({formatOffset(session.end_offset_seconds)}). Asleep duration: {formatMeasure(session.asleep_minutes, 'minutes')}.</p>
          {stages.length ? <><div className="sleep-stages" aria-hidden="true">{stages.map((stage) => <span key={stage.position} style={{ left: `${stage.left}%`, width: `${stage.width}%`, background: sleepColors[stage.stage_type] ?? sleepColors.unknown }} />)}</div><div className="sleep-stage-details" role="list" aria-label="Sleep stage details">{stages.map((stage) => {
            const key = `${session.session_revision_id}:${stage.position}`
            return <div role="listitem" key={key}><button type="button" aria-pressed={selectedKey === key} data-duration-percent={stage.durationPercent.toFixed(3)} onFocus={() => setSelectedKey(key)} onClick={() => setSelectedKey(key)}><strong>{titleCase(stage.stage_type)}</strong><span>{formatUtcInstant(stage.start_time_utc)} ({formatOffset(stage.start_offset_seconds)}) to {formatUtcInstant(stage.end_time_utc)} ({formatOffset(stage.end_offset_seconds)})</span></button></div>
          })}</div>{selected ? <p className="sleep-stage-selection" aria-live="polite">Selected {selected.stage_type} stage: {stageDescription(selected)}</p> : <p className="chart-summary">Select a stage for its UTC instants and original offsets. Blank spans in the track are stored gaps, not inferred sleep.</p>}</> : <p className="chart-summary">Stages are {session.stages_status}; an absent duration remains unknown, not zero.</p>}
        </article>
      })}
    </div>
  )
}

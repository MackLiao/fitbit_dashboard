import { calendarDateLabel } from './data'

const utcFormatter = new Intl.DateTimeFormat('en-US', {
  timeZone: 'UTC',
  month: 'short',
  day: 'numeric',
  hour: 'numeric',
  minute: '2-digit',
  hour12: false,
})

export function formatUtcInstant(value: string): string {
  const instant = new Date(value)
  if (Number.isNaN(instant.getTime())) return 'Unavailable instant'
  return `${utcFormatter.format(instant)} UTC`
}

export function formatOffset(offsetSeconds: number): string {
  const sign = offsetSeconds < 0 ? '−' : '+'
  const absolute = Math.abs(offsetSeconds)
  const hours = Math.floor(absolute / 3600).toString().padStart(2, '0')
  const minutes = Math.floor((absolute % 3600) / 60).toString().padStart(2, '0')
  return `UTC${sign}${hours}:${minutes}`
}

export function formatCalendarRange(startDate: string, endDate: string): string {
  return startDate === endDate ? calendarDateLabel(startDate) : `${calendarDateLabel(startDate)} – ${calendarDateLabel(endDate)}`
}

export function formatMeasure(value: number | string | null, unit?: string): string {
  if (value === null) return '—'
  const number = typeof value === 'string' ? Number(value) : value
  if (!Number.isFinite(number)) return '—'
  const rendered = new Intl.NumberFormat('en-US', { maximumFractionDigits: 1 }).format(number)
  return unit ? `${rendered} ${unit}` : rendered
}

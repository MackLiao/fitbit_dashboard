export type DailyValue = {
  local_date: string
  value_integer: number | null
  value_decimal: string | null
}

export type DailyPoint = {
  date: string
  value: number | null
}

export const MAX_CALENDAR_RANGE_DAYS = 1_096

const calendarDatePattern = /^(\d{4})-(\d{2})-(\d{2})$/

const calendarFormatter = new Intl.DateTimeFormat('en-US', {
  month: 'short',
  day: 'numeric',
  year: 'numeric',
  timeZone: 'UTC',
})

export function calendarDateLabel(value: string): string {
  if (!isCalendarDate(value)) return '—'
  const [year, month, day] = value.split('-').map(Number)
  return calendarFormatter.format(new Date(Date.UTC(year, month - 1, day)))
}

export function isCalendarDate(value: string): boolean {
  const match = calendarDatePattern.exec(value)
  if (!match) return false
  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  const instant = new Date(Date.UTC(year, month - 1, day))
  return instant.getUTCFullYear() === year && instant.getUTCMonth() === month - 1 && instant.getUTCDate() === day
}

function calendarDateMillis(value: string): number {
  const [year, month, day] = value.split('-').map(Number)
  return Date.UTC(year, month - 1, day)
}

export function validateCalendarRange(startDate: string, endDate: string, maxDays = MAX_CALENDAR_RANGE_DAYS): string | null {
  if (!startDate || !endDate) return 'Choose both inclusive calendar dates.'
  if (!isCalendarDate(startDate) || !isCalendarDate(endDate)) return 'Enter valid calendar dates.'
  const elapsedDays = Math.floor((calendarDateMillis(endDate) - calendarDateMillis(startDate)) / 86_400_000) + 1
  if (elapsedDays < 1) return 'The end date must be on or after the start date.'
  if (elapsedDays > maxDays) return `Choose no more than ${maxDays.toLocaleString('en-US')} inclusive calendar days.`
  return null
}

export function calendarDayCount(startDate: string, endDate: string, maxDays = MAX_CALENDAR_RANGE_DAYS): number {
  if (validateCalendarRange(startDate, endDate, maxDays)) return 0
  return Math.floor((calendarDateMillis(endDate) - calendarDateMillis(startDate)) / 86_400_000) + 1
}

export function decimalValue(row: Pick<DailyValue, 'value_integer' | 'value_decimal'>): number | null {
  if (row.value_integer !== null) return row.value_integer
  if (row.value_decimal === null) return null
  const parsed = Number(row.value_decimal)
  return Number.isFinite(parsed) ? parsed : null
}

function nextCalendarDate(value: string): string {
  const [year, month, day] = value.split('-').map(Number)
  const date = new Date(Date.UTC(year, month - 1, day + 1))
  return date.toISOString().slice(0, 10)
}

export function dailySeries(dates: readonly string[], rows: readonly DailyValue[]): DailyPoint[] {
  const values = new Map(rows.map((row) => [row.local_date, decimalValue(row)]))
  return dates.map((date) => ({ date, value: values.get(date) ?? null }))
}

export function calendarDates(startDate: string, endDate: string): string[] {
  if (validateCalendarRange(startDate, endDate)) return []
  const result: string[] = []
  for (let date = startDate; date <= endDate; date = nextCalendarDate(date)) result.push(date)
  return result
}

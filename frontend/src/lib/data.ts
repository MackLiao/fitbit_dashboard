export type DailyValue = {
  local_date: string
  value_integer: number | null
  value_decimal: string | null
}

export type DailyPoint = {
  date: string
  value: number | null
}

const calendarFormatter = new Intl.DateTimeFormat('en-US', {
  month: 'short',
  day: 'numeric',
  year: 'numeric',
  timeZone: 'UTC',
})

export function calendarDateLabel(value: string): string {
  const [year, month, day] = value.split('-').map(Number)
  return calendarFormatter.format(new Date(Date.UTC(year, month - 1, day)))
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
  const result: string[] = []
  for (let date = startDate; date <= endDate; date = nextCalendarDate(date)) result.push(date)
  return result
}

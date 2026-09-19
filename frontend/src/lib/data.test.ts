import { describe, expect, it } from 'vitest'

import { calendarDateLabel, calendarDates, dailySeries, decimalValue, validateCalendarRange } from './data'

describe('calendar and measurement utilities', () => {
  it('formats an API calendar date without browser time-zone conversion', () => {
    expect(calendarDateLabel('2026-03-08')).toBe('Mar 8, 2026')
  })

  it('keeps a recorded zero while leaving absent and null values as gaps', () => {
    expect(decimalValue({ value_integer: 0, value_decimal: null })).toBe(0)
    expect(decimalValue({ value_integer: null, value_decimal: null })).toBeNull()
    expect(
      dailySeries(
        ['2026-03-07', '2026-03-08', '2026-03-09'],
        [
          { local_date: '2026-03-07', value_integer: 0, value_decimal: null },
          { local_date: '2026-03-09', value_integer: null, value_decimal: '72.4' },
        ],
      ),
    ).toEqual([
      { date: '2026-03-07', value: 0 },
      { date: '2026-03-08', value: null },
      { date: '2026-03-09', value: 72.4 },
    ])
  })

  it('does not enumerate incomplete, reversed, or excessive calendar ranges', () => {
    expect(calendarDates('', '2026-03-08')).toEqual([])
    expect(calendarDates('2026-03-09', '2026-03-08')).toEqual([])
    expect(calendarDates('2020-01-01', '2035-01-01')).toEqual([])
    expect(validateCalendarRange('2026-03-09', '2026-03-08')).toMatch(/end date/i)
    expect(validateCalendarRange('2023-03-09', '2026-03-08', 366)).toMatch(/366/)
  })
})

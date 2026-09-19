import { useEffect, useState } from 'react'

import { useApi } from '../../api/context'
import { useAsyncResource } from '../../lib/async'

export type PatientRange = { startDate: string; endDate: string }

function shiftDate(value: string, days: number): string {
  const [year, month, day] = value.split('-').map(Number)
  return new Date(Date.UTC(year, month - 1, day + days)).toISOString().slice(0, 10)
}

export function usePatientRange() {
  const api = useApi()
  const available = useAsyncResource('patient-available-range', (signal) => api.patient.availableRange({ signal }))
  const [range, setRange] = useState<PatientRange | null>(null)

  useEffect(() => {
    if (range || available.status !== 'ready' || !available.data.daily_first_date || !available.data.daily_last_date) return
    const startDate = shiftDate(available.data.daily_last_date, -27)
    setRange({
      startDate: startDate < available.data.daily_first_date ? available.data.daily_first_date : startDate,
      endDate: available.data.daily_last_date,
    })
  }, [available, range])

  return { available, range, setRange }
}

export function PatientRangeControls({
  range,
  onChange,
  bounds,
}: {
  range: PatientRange | null
  onChange: (range: PatientRange) => void
  bounds: { first: string | null; last: string | null }
}) {
  if (!range) return null
  return (
    <div className="date-controls patient-date-controls" aria-label="Personal date range">
      <label>From<input type="date" value={range.startDate} min={bounds.first ?? undefined} max={bounds.last ?? undefined} onChange={(event) => onChange({ ...range, startDate: event.target.value })} /></label>
      <label>To<input type="date" value={range.endDate} min={bounds.first ?? undefined} max={bounds.last ?? undefined} onChange={(event) => onChange({ ...range, endDate: event.target.value })} /></label>
    </div>
  )
}

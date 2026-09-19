import { useEffect, useState } from 'react'

import { useApi } from '../../api/context'
import { InclusiveDateRangeControls } from '../../components/DateRangeControls'
import { useAsyncResource } from '../../lib/async'

export type PatientRange = { startDate: string; endDate: string }

function shiftDate(value: string, days: number): string {
  const [year, month, day] = value.split('-').map(Number)
  return new Date(Date.UTC(year, month - 1, day + days)).toISOString().slice(0, 10)
}

export function usePatientRange() {
  const api = useApi()
  const available = useAsyncResource('patient-available-range', (signal) => api.patient.availableRange({ signal }))
  const [committedRange, setCommittedRange] = useState<PatientRange | null>(null)
  const [rangeIsValid, setRangeIsValid] = useState(true)

  useEffect(() => {
    if (committedRange || available.status !== 'ready' || !available.data.daily_first_date || !available.data.daily_last_date) return
    const startDate = shiftDate(available.data.daily_last_date, -27)
    setCommittedRange({
      startDate: startDate < available.data.daily_first_date ? available.data.daily_first_date : startDate,
      endDate: available.data.daily_last_date,
    })
    setRangeIsValid(true)
  }, [available, committedRange])

  return {
    available,
    range: rangeIsValid ? committedRange : null,
    committedRange,
    setRange: setCommittedRange,
    setRangeIsValid,
  }
}

export function PatientRangeControls({
  range,
  onChange,
  onValidityChange,
  bounds,
}: {
  range: PatientRange | null
  onChange: (range: PatientRange) => void
  onValidityChange: (valid: boolean) => void
  bounds: { first: string | null; last: string | null }
}) {
  return (
    <InclusiveDateRangeControls
      range={range}
      bounds={bounds}
      onValidRange={onChange}
      onValidityChange={onValidityChange}
      label="Personal date range"
      className="patient-date-controls"
    />
  )
}

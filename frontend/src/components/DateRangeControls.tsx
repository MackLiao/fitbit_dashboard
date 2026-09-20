import { TextInput } from '@carbon/react'
import { useId, useLayoutEffect, useMemo, useState } from 'react'

import { MAX_CALENDAR_RANGE_DAYS, validateCalendarRange } from '../lib/data'

export type InclusiveDateRange = { startDate: string; endDate: string }

type Bounds = { first: string | null; last: string | null }

function rangeValidation(draft: InclusiveDateRange, bounds: Bounds, maxDays: number): string | null {
  const basic = validateCalendarRange(draft.startDate, draft.endDate, maxDays)
  if (basic) return basic
  if (bounds.first && draft.startDate < bounds.first) return `Choose dates on or after ${bounds.first}.`
  if (bounds.last && draft.endDate > bounds.last) return `Choose dates on or before ${bounds.last}.`
  return null
}

export function InclusiveDateRangeControls({
  range,
  bounds,
  onValidRange,
  onValidityChange,
  maxDays = MAX_CALENDAR_RANGE_DAYS,
  label = 'Inclusive calendar dates',
  className = '',
}: {
  range: InclusiveDateRange | null
  bounds: Bounds
  onValidRange: (range: InclusiveDateRange) => void
  onValidityChange: (valid: boolean) => void
  maxDays?: number
  label?: string
  className?: string
}) {
  const instanceId = useId().replace(/:/g, '')
  const errorId = `fieldwork-range-${instanceId}-error`
  const rangeKey = range ? `${range.startDate}:${range.endDate}` : ''
  const [draft, setDraft] = useState<InclusiveDateRange>(() => range ?? { startDate: '', endDate: '' })

  useLayoutEffect(() => {
    if (range) setDraft(range)
  }, [rangeKey])

  const validation = useMemo(() => rangeValidation(draft, bounds, maxDays), [bounds.first, bounds.last, draft, maxDays])
  const update = (field: keyof InclusiveDateRange, value: string) => {
    const next = { ...draft, [field]: value }
    setDraft(next)
    const nextValidation = rangeValidation(next, bounds, maxDays)
    onValidityChange(!nextValidation)
    if (!nextValidation) onValidRange(next)
  }

  return (
    <fieldset className={`date-controls ${className}`.trim()} aria-label={label}>
      <legend className="visually-hidden">{label}</legend>
      <TextInput
        id={`fieldwork-range-${instanceId}-from`}
        labelText="From"
        type="date"
        value={draft.startDate}
        min={bounds.first ?? undefined}
        max={bounds.last ?? undefined}
        invalid={Boolean(validation)}
        aria-describedby={validation ? errorId : undefined}
        onChange={(event) => update('startDate', event.target.value)}
        disabled={!range}
        size="sm"
      />
      <TextInput
        id={`fieldwork-range-${instanceId}-to`}
        labelText="To"
        type="date"
        value={draft.endDate}
        min={bounds.first ?? undefined}
        max={bounds.last ?? undefined}
        invalid={Boolean(validation)}
        aria-describedby={validation ? errorId : undefined}
        onChange={(event) => update('endDate', event.target.value)}
        disabled={!range}
        size="sm"
      />
      {validation ? <p id={errorId} className="date-validation" role="status">{validation}</p> : null}
    </fieldset>
  )
}

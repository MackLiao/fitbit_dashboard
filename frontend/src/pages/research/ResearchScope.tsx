import { createContext, useContext, useEffect, useLayoutEffect, useMemo, useState } from 'react'
import type { Dispatch, PropsWithChildren, SetStateAction } from 'react'

import { useApi } from '../../api/context'
import type { CohortAvailableDateRange, MetricName, ResearchParticipant } from '../../api/types'
import { InclusiveDateRangeControls } from '../../components/DateRangeControls'
import { EmptyState, ErrorState, LoadingState } from '../../components/State'
import type { AsyncResource } from '../../lib/async'
import { useAsyncResource } from '../../lib/async'
import { calendarDateLabel, isCalendarDate } from '../../lib/data'

export type ResearchRange = { startDate: string; endDate: string }
export type ResearchCompareSelection = { metric: MetricName; selectedIds: string[] }

type ResearchScope = {
  studyId: string
  range: ResearchRange | null
  committedRange: ResearchRange | null
  participants: AsyncResource<ResearchParticipant[]>
  available: AsyncResource<CohortAvailableDateRange>
  compareSelection: ResearchCompareSelection | null
  setRange: (range: ResearchRange) => void
  setRangeIsValid: (valid: boolean) => void
  setCompareSelection: Dispatch<SetStateAction<ResearchCompareSelection | null>>
}

const ResearchScopeContext = createContext<ResearchScope | null>(null)

function shiftCalendarDate(value: string, days: number): string {
  const [year, month, day] = value.split('-').map(Number)
  return new Date(Date.UTC(year, month - 1, day + days)).toISOString().slice(0, 10)
}

export function initialResearchRange(firstDate: string, lastDate: string): ResearchRange {
  const recentStart = shiftCalendarDate(lastDate, -27)
  return { startDate: recentStart < firstDate ? firstDate : recentStart, endDate: lastDate }
}

export function inCohortChunks<T>(items: readonly T[], size = 100): T[][] {
  const chunks: T[][] = []
  for (let index = 0; index < items.length; index += size) chunks.push([...items.slice(index, index + size)])
  return chunks
}

export function mergeCohortRanges(ranges: CohortAvailableDateRange[]): CohortAvailableDateRange {
  const values = (field: keyof CohortAvailableDateRange) => ranges
    .map((range) => range[field])
    .filter((value): value is string => typeof value === 'string')
    .sort()
  const first = (field: keyof CohortAvailableDateRange) => values(field)[0] ?? null
  const last = (field: keyof CohortAvailableDateRange) => values(field).at(-1) ?? null
  const exemplar = ranges[0]
  return {
    participant_count: ranges.reduce((count, range) => count + range.participant_count, 0),
    daily_first_date: first('daily_first_date'),
    daily_last_date: last('daily_last_date'),
    raw_first_date: first('raw_first_date'),
    raw_last_date: last('raw_last_date'),
    time_basis: exemplar?.time_basis ?? 'participant local calendar date',
    availability_meaning: exemplar?.availability_meaning ?? 'current stored records',
  }
}

export function ResearchScopeProvider({
  studyId,
  range,
  onRangeChange,
  compareSelection,
  onCompareSelectionChange,
  children,
}: PropsWithChildren<{
  studyId: string
  range: ResearchRange | null
  onRangeChange: (range: ResearchRange) => void
  compareSelection: ResearchCompareSelection | null
  onCompareSelectionChange: Dispatch<SetStateAction<ResearchCompareSelection | null>>
}>) {
  const api = useApi()
  const [rangeIsValid, setRangeIsValid] = useState(true)
  const participants = useAsyncResource(`research-participants:${studyId}`, (signal) => api.research.participants(studyId, { signal }))
  const participantIds = participants.status === 'ready' ? participants.data.map((person) => person.id) : []
  const availabilityKey = participantIds.length ? `research-range:${studyId}:${participantIds.join(',')}` : null
  const available = useAsyncResource(availabilityKey, async (signal) => {
    const chunks = inCohortChunks(participantIds)
    const ranges = await Promise.all(chunks.map((ids) => api.research.cohortAvailableRange(studyId, ids, { signal })))
    return mergeCohortRanges(ranges)
  })

  useEffect(() => {
    setRangeIsValid(true)
  }, [studyId])

  useEffect(() => {
    if (range || available.status !== 'ready' || !available.data.daily_first_date || !available.data.daily_last_date) return
    const initial = initialResearchRange(available.data.daily_first_date, available.data.daily_last_date)
    setRangeIsValid(true)
    onRangeChange(initial)
  }, [available, onRangeChange, range])

  const scope = useMemo<ResearchScope>(() => ({
    studyId,
    range: rangeIsValid ? range : null,
    committedRange: range,
    participants,
    available,
    compareSelection,
    setRange: (next) => {
      setRangeIsValid(true)
      onRangeChange(next)
    },
    setRangeIsValid,
    setCompareSelection: onCompareSelectionChange,
  }), [available, compareSelection, onCompareSelectionChange, onRangeChange, participants, range, rangeIsValid, studyId])

  return <ResearchScopeContext.Provider value={scope}>{children}</ResearchScopeContext.Provider>
}

export function useResearchScope(): ResearchScope {
  const scope = useContext(ResearchScopeContext)
  if (!scope) throw new Error('Research pages must be nested in ResearchScopeProvider.')
  return scope
}

export function ResearchDateScope() {
  const { available, committedRange, participants, range, setRange, setRangeIsValid } = useResearchScope()
  const committedRangeKey = committedRange ? `${committedRange.startDate}:${committedRange.endDate}` : ''

  useLayoutEffect(() => {
    setRangeIsValid(true)
  }, [committedRangeKey, setRangeIsValid])

  const dailyBounds = available.status === 'ready'
    ? { first: available.data.daily_first_date, last: available.data.daily_last_date }
    : { first: null, last: null }
  const hasValidBounds = Boolean(dailyBounds.first && dailyBounds.last && isCalendarDate(dailyBounds.first) && isCalendarDate(dailyBounds.last))
  return (
    <section className="panel scope-panel" aria-label="Research date range">
      <div>
        <span className="panel-label">Inclusive participant-local calendar dates</span>
        {participants.status === 'loading' || available.status === 'loading' ? <LoadingState label="Loading authorized study range" /> : null}
        {participants.status === 'error' ? <ErrorState message={participants.error.message} /> : null}
        {available.status === 'error' ? <ErrorState message={available.error.message} /> : null}
        {participants.status === 'ready' && !participants.data.length ? <EmptyState title="No authorized participants">This study has no currently eligible, actively sharing participants.</EmptyState> : null}
        {available.status === 'ready' ? <p>Available daily history across {available.data.participant_count} authorized participants: {available.data.daily_first_date ? calendarDateLabel(available.data.daily_first_date) : '—'} to {available.data.daily_last_date ? calendarDateLabel(available.data.daily_last_date) : '—'}.</p> : null}
      </div>
      {hasValidBounds ? <InclusiveDateRangeControls range={committedRange} bounds={dailyBounds} onValidRange={setRange} onValidityChange={setRangeIsValid} label="Research date range" /> : null}
      {!range && committedRange && hasValidBounds ? <p className="date-validation" role="status">Complete a valid inclusive range before requesting study data.</p> : null}
    </section>
  )
}

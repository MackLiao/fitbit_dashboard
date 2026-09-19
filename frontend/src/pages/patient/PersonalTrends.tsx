import { useApi } from '../../api/context'
import { DailyLineChart, DailyValuesTable } from '../../components/Charts'
import { EmptyState, ErrorState, LoadingState } from '../../components/State'
import { useAsyncResource } from '../../lib/async'
import { formatCalendarRange } from '../../lib/time'

import type { PatientRange } from './PatientRange'

export function PersonalTrends({
  range,
  availableStatus,
  hasAvailableHistory = false,
  compact = false,
}: {
  range: PatientRange | null
  availableStatus: 'idle' | 'loading' | 'ready' | 'error'
  hasAvailableHistory?: boolean
  compact?: boolean
}) {
  const api = useApi()
  const daily = useAsyncResource(range ? `patient-daily:${range.startDate}:${range.endDate}` : null, (signal) =>
    api.patient.daily(range ?? { startDate: '', endDate: '' }, { signal }),
  )

  if (!range && (availableStatus === 'idle' || availableStatus === 'loading')) return <LoadingState label="Loading your available dates" />
  if (!range && availableStatus === 'ready' && !hasAvailableHistory) return <EmptyState title="No personal data is available">Contribute a supported synthetic archive once an eligible participation is active.</EmptyState>
  if (!range) return <EmptyState title="Choose complete dates">Enter a valid inclusive calendar range to view stored trends.</EmptyState>
  if (daily.status === 'loading') return <LoadingState label="Loading your stored trends" />
  if (daily.status === 'error') return <ErrorState message={daily.error.message} />
  if (daily.status !== 'ready') return null
  if (!daily.data.rows.length) return <EmptyState title="No stored trends in this range">Choose dates within your available history or contribute a supported synthetic archive.</EmptyState>
  return (
    <section className="personal-trends" aria-label={`Personal trends from ${formatCalendarRange(range.startDate, range.endDate)}`}>
      <div className={`trend-grid ${compact ? 'trend-grid-compact' : ''}`}>
        <DailyLineChart rows={daily.data.rows} metric="steps" startDate={range.startDate} endDate={range.endDate} compact={compact} />
        <DailyLineChart rows={daily.data.rows} metric="heart_rate" startDate={range.startDate} endDate={range.endDate} compact={compact} />
        <DailyLineChart rows={daily.data.rows} metric="sleep" startDate={range.startDate} endDate={range.endDate} compact={compact} />
      </div>
      <DailyValuesTable rows={daily.data.rows} startDate={range.startDate} endDate={range.endDate} />
      <p className="chart-data-note">{daily.data.observation_availability} Daily means are not resting-heart-rate values. {daily.data.missing_convention}</p>
    </section>
  )
}

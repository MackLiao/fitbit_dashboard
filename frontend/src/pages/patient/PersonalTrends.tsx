import { useApi } from '../../api/context'
import { DailyLineChart } from '../../components/Charts'
import { EmptyState, ErrorState, LoadingState } from '../../components/State'
import { useAsyncResource } from '../../lib/async'
import { formatCalendarRange } from '../../lib/time'

import type { PatientRange } from './PatientRange'

export function PersonalTrends({ range, compact = false }: { range: PatientRange | null; compact?: boolean }) {
  const api = useApi()
  const daily = useAsyncResource(range ? `patient-daily:${range.startDate}:${range.endDate}` : null, (signal) =>
    api.patient.daily(range ?? { startDate: '', endDate: '' }, { signal }),
  )

  if (!range) return <LoadingState label="Loading your available dates" />
  if (daily.status === 'loading') return <LoadingState label="Loading your stored trends" />
  if (daily.status === 'error') return <ErrorState message={daily.error.message} />
  if (daily.status !== 'ready') return null
  if (!daily.data.rows.length) return <EmptyState title="No stored trends in this range">Choose dates within your available history or contribute a supported synthetic archive.</EmptyState>
  return (
    <section className={`trend-grid ${compact ? 'trend-grid-compact' : ''}`} aria-label={`Personal trends from ${formatCalendarRange(range.startDate, range.endDate)}`}>
      <DailyLineChart rows={daily.data.rows} metric="steps" startDate={range.startDate} endDate={range.endDate} compact={compact} />
      <DailyLineChart rows={daily.data.rows} metric="heart_rate" startDate={range.startDate} endDate={range.endDate} compact={compact} />
      <DailyLineChart rows={daily.data.rows} metric="sleep" startDate={range.startDate} endDate={range.endDate} compact={compact} />
      <p className="chart-data-note">{daily.data.observation_availability} Daily means are not resting-heart-rate values. {daily.data.missing_convention}</p>
    </section>
  )
}

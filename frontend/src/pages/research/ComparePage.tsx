import { useEffect, useMemo, useState } from 'react'

import { useApi } from '../../api/context'
import type { MetricName, ResearchParticipant } from '../../api/types'
import { DailyLineChart } from '../../components/Charts'
import { EmptyState, ErrorState, LoadingState, StatusPill } from '../../components/State'
import { useAsyncResource } from '../../lib/async'
import type { AsyncResource } from '../../lib/async'
import { formatMeasure } from '../../lib/time'

import { ResearchDateScope, useResearchScope } from './ResearchScope'

const metrics: MetricName[] = ['steps', 'heart_rate', 'sleep']

function metricLabel(metric: MetricName): string {
  return metric === 'heart_rate' ? 'Heart rate' : metric[0]?.toUpperCase() + metric.slice(1)
}

function permissionErrorMessage<T>(resource: AsyncResource<T>, key: string | null): string | null {
  return key && resource.key === key && resource.status === 'error' && resource.error.status === 403 ? resource.error.message : null
}

type SelectedDaily = { participant: ResearchParticipant; rows: Awaited<ReturnType<ReturnType<typeof useApi>['research']['participantDaily']>> }

export function ResearchComparePage() {
  const api = useApi()
  const { studyId, range, participants, compareSelection, setCompareSelection } = useResearchScope()
  const metric = compareSelection?.metric ?? 'steps'
  const selectedIds = compareSelection?.selectedIds ?? []
  const [deniedScope, setDeniedScope] = useState<{ key: string; message: string } | null>(null)

  useEffect(() => {
    if (participants.status !== 'ready') return
    setCompareSelection((current) => {
      const currentIds = current?.selectedIds ?? []
      const currentMetric = current?.metric ?? 'steps'
      const authorized = currentIds.filter((id) => participants.data.some((item) => item.id === id))
      return { metric: currentMetric, selectedIds: authorized.length ? authorized : participants.data.slice(0, 2).map((item) => item.id) }
    })
  }, [participants, setCompareSelection])

  const selectedParticipants = useMemo(
    () => participants.status === 'ready' ? participants.data.filter((item) => selectedIds.includes(item.id)) : [],
    [participants, selectedIds],
  )
  const scopeKey = range && selectedIds.length ? `${studyId}:${range.startDate}:${range.endDate}:${metric}:${selectedIds.join(',')}` : null
  const scopeLocked = Boolean(scopeKey && deniedScope?.key === scopeKey)
  const activeScopeKey = scopeLocked ? null : scopeKey
  const comparisonKey = activeScopeKey ? `research-comparison:${activeScopeKey}` : null
  const dailyKey = activeScopeKey ? `research-comparison-daily:${activeScopeKey}` : null
  const comparison = useAsyncResource(comparisonKey, (signal) => api.research.comparison(
    studyId,
    selectedIds,
    range ?? { startDate: '', endDate: '' },
    [metric],
    { signal },
  ))
  const daily = useAsyncResource(dailyKey, async (signal): Promise<SelectedDaily[]> => {
    const data = await Promise.all(selectedParticipants.map(async (participant) => ({
      participant,
      rows: await api.research.participantDaily(studyId, participant.id, range ?? { startDate: '', endDate: '' }, [metric], { signal }),
    })))
    return data
  })
  const comparisonCurrent = comparison.key === comparisonKey
  const dailyCurrent = daily.key === dailyKey
  const permissionError = [permissionErrorMessage(comparison, comparisonKey), permissionErrorMessage(daily, dailyKey)].find((message): message is string => Boolean(message)) ?? null
  const cohortScopeDenied = scopeLocked || Boolean(permissionError)
  const deniedMessage = permissionError ?? (scopeLocked ? deniedScope?.message ?? null : null)

  useEffect(() => {
    if (!scopeKey || !permissionError) return
    setDeniedScope((current) => current?.key === scopeKey && current.message === permissionError ? current : { key: scopeKey, message: permissionError })
  }, [permissionError, scopeKey])

  const toggleParticipant = (id: string) => {
    setCompareSelection((current) => {
      const currentIds = current?.selectedIds ?? []
      if (currentIds.includes(id)) return { metric: current?.metric ?? 'steps', selectedIds: currentIds.filter((item) => item !== id) }
      if (currentIds.length >= 8) return current
      return { metric: current?.metric ?? 'steps', selectedIds: [...currentIds, id] }
    })
  }

  return (
    <section className="page" aria-labelledby="research-compare-title">
      <header className="page-header"><p className="eyebrow">Research workspace</p><h1 id="research-compare-title">Compare</h1><p>Compare a small, selected coded cohort across the study range. Values and provenance come directly from the authorized API response.</p></header>
      <ResearchDateScope />
      {!range ? <EmptyState title="Choose complete dates">Enter a valid inclusive study range above before comparing participants.</EmptyState> : null}
      <section className="panel compare-controls"><div><span className="panel-label">Selected cohort</span><h2>Up to eight participant codes</h2><p>Selected: {selectedIds.length} of 8. This does not change the study-wide coverage range.</p></div><fieldset className="metric-selector"><legend>Metric</legend>{metrics.map((item) => <label key={item}><input type="radio" name="compare-metric" checked={metric === item} onChange={() => setCompareSelection((current) => ({ metric: item, selectedIds: current?.selectedIds ?? selectedIds }))} />{metricLabel(item)}</label>)}</fieldset></section>
      {participants.status === 'loading' ? <LoadingState label="Loading authorized participant codes" /> : null}
      {participants.status === 'error' ? <ErrorState message={participants.error.message} /> : null}
      {participants.status === 'ready' && !participants.data.length ? <EmptyState title="No authorized participants">This study has no participants eligible for this research workspace.</EmptyState> : null}
      {participants.status === 'ready' && participants.data.length ? <section className="panel cohort-picker" aria-label="Select comparison cohort"><div className="cohort-picker-list">{participants.data.map((participant) => <label key={participant.id}><input type="checkbox" checked={selectedIds.includes(participant.id)} disabled={!selectedIds.includes(participant.id) && selectedIds.length >= 8} onChange={() => toggleParticipant(participant.id)} />{participant.participant_code}</label>)}</div></section> : null}
      {range && selectedIds.length === 0 ? <EmptyState title="Select at least one participant">Choose one or more coded participants to request an aligned comparison.</EmptyState> : null}
      {cohortScopeDenied ? <ErrorState message={deniedMessage ?? 'Cohort health data is no longer authorized for this scope.'} /> : null}
      {!cohortScopeDenied && comparisonCurrent && comparison.status === 'loading' ? <LoadingState label="Calculating descriptive values" /> : null}
      {!cohortScopeDenied && comparisonCurrent && comparison.status === 'error' ? <ErrorState message={comparison.error.message} /> : null}
      {!cohortScopeDenied && comparisonCurrent && comparison.status === 'ready' ? <section className="comparison-results"><header className="section-heading"><span className="panel-label">Returned descriptive values</span><h2>{metricLabel(metric)}</h2>{metric === 'heart_rate' ? <p>Heart-rate summaries weight each available daily mean equally; they are not a resting-heart-rate measure.</p> : null}</header><div className="comparison-cards">{comparison.data.map((item) => <article className="panel comparison-card" key={`${item.participant_id}-${item.metric}`}><header><code>{item.participant_code}</code><StatusPill status={item.synthetic_status ?? 'mixed'} /></header><strong>{formatMeasure(item.value_integer ?? item.value_decimal, item.units)}</strong><dl><div><dt>Value days</dt><dd>{item.value_days} of {item.available_days}</dd></div><div><dt>Aggregation</dt><dd>{item.aggregation}</dd></div><div><dt>Provenance</dt><dd>{item.provenance.join(', ') || '—'}</dd></div><div><dt>Time basis</dt><dd>{item.time_basis}</dd></div></dl><p>{item.observation_availability} Missing values follow: {item.missing_convention}</p></article>)}</div></section> : null}
      {!cohortScopeDenied && dailyCurrent && daily.status === 'loading' ? <LoadingState label="Loading aligned daily series" /> : null}
      {!cohortScopeDenied && dailyCurrent && daily.status === 'error' ? <ErrorState message={daily.error.message} /> : null}
      {!cohortScopeDenied && dailyCurrent && daily.status === 'ready' && range ? <section className="panel comparison-series" aria-labelledby="aligned-series-title"><div className="section-heading"><span className="panel-label">Aligned daily series</span><h2 id="aligned-series-title">Same inclusive calendar range</h2><p>Each line breaks for absent or null daily values. A stored zero remains plotted.</p></div><div className="trend-grid">{daily.data.map(({ participant, rows }) => <article key={participant.id}><h3>{participant.participant_code}</h3><DailyLineChart rows={rows.rows} metric={metric} startDate={range.startDate} endDate={range.endDate} compact /></article>)}</div></section> : null}
    </section>
  )
}

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent } from 'react'

import { ApiError } from '../../api/client'
import { useApi } from '../../api/context'
import type { ExportReceipt, ExportResolution, MetricName } from '../../api/types'
import { EmptyState, ErrorState, LoadingState, StatusPill } from '../../components/State'
import { useAsyncResource } from '../../lib/async'
import { downloadBlob } from '../../lib/download'
import { useReceiptPolling } from '../../lib/polling'
import { calendarDates } from '../../lib/data'
import { formatUtcInstant } from '../../lib/time'

import type { ResearchRange } from './OverviewPage'

const allMeasures: MetricName[] = ['steps', 'heart_rate', 'sleep']

function metricLabel(metric: MetricName): string {
  return metric === 'heart_rate' ? 'Heart rate' : metric[0]?.toUpperCase() + metric.slice(1)
}

export function ResearchExportsPage({ studyId, range }: { studyId: string; range: ResearchRange | null }) {
  const api = useApi()
  const [refresh, setRefresh] = useState(0)
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [measures, setMeasures] = useState<MetricName[]>(['steps'])
  const [resolution, setResolution] = useState<ExportResolution>('daily')
  const [startDate, setStartDate] = useState(range?.startDate ?? '')
  const [endDate, setEndDate] = useState(range?.endDate ?? '')
  const [pending, setPending] = useState(false)
  const [downloading, setDownloading] = useState<string | null>(null)
  const [submitted, setSubmitted] = useState<ExportReceipt | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const settledReceiptId = useRef<string | null>(null)
  const participants = useAsyncResource(`research-export-participants:${studyId}`, (signal) => api.research.participants(studyId, { signal }))
  const history = useAsyncResource(`research-export-history:${studyId}:${refresh}`, (signal) => api.research.exports(studyId, { signal }))
  const currentReceipt = useReceiptPolling(submitted, useCallback((id, signal) => api.research.export(id, { signal }), [api]))

  useEffect(() => {
    if (!currentReceipt || currentReceipt.status === 'queued' || currentReceipt.status === 'running') return
    if (settledReceiptId.current === currentReceipt.id) return
    settledReceiptId.current = currentReceipt.id
    setRefresh((current) => current + 1)
  }, [currentReceipt])

  useEffect(() => {
    if (!range) return
    setStartDate(range.startDate)
    setEndDate(range.endDate)
  }, [range?.startDate, range?.endDate])

  const dayCount = startDate && endDate && startDate <= endDate ? calendarDates(startDate, endDate).length : 0
  const maxDays = resolution === 'daily' ? 1096 : 366
  const rangeError = dayCount === 0
    ? 'Choose an inclusive start and end date.'
    : dayCount > maxDays
      ? `${resolution === 'daily' ? 'Daily' : 'Detail'} exports can include at most ${maxDays} calendar days.`
      : null
  const toggleId = (id: string) => setSelectedIds((current) => current.includes(id) ? current.filter((item) => item !== id) : current.length >= 100 ? current : [...current, id])
  const toggleMeasure = (measure: MetricName) => setMeasures((current) => current.includes(measure) ? current.filter((item) => item !== measure) : [...current, measure])

  const requestExport = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!selectedIds.length || !measures.length || rangeError) return
    setPending(true)
    setMessage(null)
    setError(null)
    try {
      const receipt = await api.research.requestExport(studyId, {
        participant_ids: selectedIds,
        start_date: startDate,
        end_date: endDate,
        measures,
        resolution,
      })
      setSubmitted(receipt)
      setRefresh((value) => value + 1)
      setMessage('A durable export receipt was created. Its worker state will update below.')
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : 'The export request could not be created.')
    } finally {
      setPending(false)
    }
  }

  const download = async (receipt: ExportReceipt) => {
    setDownloading(receipt.id)
    setError(null)
    try {
      downloadBlob(await api.research.downloadExport(receipt.id), `fieldwork-${receipt.resolution}-export-${receipt.id}.zip`)
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : 'The export could not be downloaded.')
    } finally {
      setDownloading(null)
    }
  }

  const selectionHint = useMemo(() => selectedIds.length ? `${selectedIds.length} coded participant${selectedIds.length === 1 ? '' : 's'} selected` : 'No participant codes selected', [selectedIds])

  return (
    <section className="page" aria-labelledby="research-exports-title">
      <header className="page-header"><p className="eyebrow">Research workspace</p><h1 id="research-exports-title">Exports</h1><p>Exports are durable requests over authorized, stored records. Detail exports include only stored detail; they never construct raw observations from daily summaries.</p></header>
      {message ? <p className="action-message" role="status">{message}</p> : null}
      {error ? <p className="form-error action-error" role="alert">{error}</p> : null}
      <form className="panel export-form" onSubmit={requestExport}>
        <div className="panel-heading"><div><span className="panel-label">New authorized export</span><h2>Choose stored data</h2><p>{selectionHint}. Cohort requests are limited to 100 participant codes.</p></div></div>
        <fieldset className="export-fieldset"><legend>Participant codes</legend>{participants.status === 'loading' ? <LoadingState label="Loading authorized participant codes" /> : null}{participants.status === 'error' ? <ErrorState message={participants.error.message} /> : null}{participants.status === 'ready' ? <div className="cohort-picker-list export-picker">{participants.data.map((participant) => <label key={participant.id}><input type="checkbox" checked={selectedIds.includes(participant.id)} disabled={!selectedIds.includes(participant.id) && selectedIds.length >= 100} onChange={() => toggleId(participant.id)} />{participant.participant_code}</label>)}</div> : null}</fieldset>
        <div className="export-options"><fieldset><legend>Measures</legend>{allMeasures.map((measure) => <label key={measure}><input type="checkbox" checked={measures.includes(measure)} onChange={() => toggleMeasure(measure)} />{metricLabel(measure)}</label>)}</fieldset><fieldset><legend>Resolution</legend><label><input type="radio" name="export-resolution" checked={resolution === 'daily'} onChange={() => setResolution('daily')} />Daily summaries</label><label><input type="radio" name="export-resolution" checked={resolution === 'detail'} onChange={() => setResolution('detail')} />Stored detail only</label></fieldset><div className="date-controls"><label>From<input type="date" value={startDate} onChange={(event) => setStartDate(event.target.value)} required /></label><label>To<input type="date" value={endDate} onChange={(event) => setEndDate(event.target.value)} required /></label></div></div>
        <p className="export-limit">{dayCount ? `${dayCount} inclusive calendar days selected.` : 'No valid range selected.'} {resolution === 'daily' ? 'Daily exports allow up to 1,096 days.' : 'Detail exports allow up to 366 days.'}</p>
        {rangeError ? <p className="form-error">{rangeError}</p> : null}
        <button className="button" type="submit" disabled={pending || !selectedIds.length || !measures.length || Boolean(rangeError)}>{pending ? 'Creating export receipt…' : 'Create export receipt'}</button>
      </form>
      {currentReceipt ? <section className="panel current-export" role="status"><div><span className="panel-label">Current receipt</span><h2><StatusPill status={currentReceipt.status} /> Export queued</h2></div><p>Attempts: {currentReceipt.attempt_count} of {currentReceipt.max_attempts}. {currentReceipt.failure_detail ?? 'The receipt reports worker state; it does not invent a completion percentage.'}</p>{currentReceipt.status === 'succeeded' ? <button className="button button-secondary" type="button" disabled={downloading === currentReceipt.id} onClick={() => void download(currentReceipt)}>{downloading === currentReceipt.id ? 'Preparing download…' : 'Download this export'}</button> : null}</section> : null}
      <section className="panel export-history" aria-labelledby="export-history-title"><span className="panel-label">Durable export history</span><h2 id="export-history-title">Requested exports</h2>{history.status === 'loading' ? <LoadingState label="Loading export history" /> : null}{history.status === 'error' ? <ErrorState message={history.error.message} /> : null}{history.status === 'ready' && !history.data.length ? <EmptyState title="No export receipts">Create an authorized export request to see its durable history.</EmptyState> : null}{history.status === 'ready' && history.data.length ? <div className="receipt-list">{history.data.map((receipt) => <article className="receipt-card" key={receipt.id}><header><StatusPill status={receipt.status} /><span>{receipt.resolution} · {receipt.participant_count} participant{receipt.participant_count === 1 ? '' : 's'}</span></header><p>{receipt.requested_start_date} to {receipt.requested_end_date}; {receipt.measures.map(metricLabel).join(', ')}. Attempts: {receipt.attempt_count} of {receipt.max_attempts}.</p>{receipt.warnings.length ? <p>Warnings: {receipt.warnings.join('; ')}</p> : null}{receipt.failure_detail ? <p className="form-error">{receipt.failure_detail}</p> : null}{receipt.completed_at ? <p>Completed {formatUtcInstant(receipt.completed_at)}.</p> : null}{receipt.status === 'succeeded' ? <button className="text-button" type="button" disabled={downloading === receipt.id} onClick={() => void download(receipt)}>{downloading === receipt.id ? 'Preparing download…' : 'Download export'}</button> : null}</article>)}</div> : null}</section>
    </section>
  )
}

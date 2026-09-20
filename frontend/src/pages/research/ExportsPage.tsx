import { Button, Checkbox, InlineNotification, RadioButton, RadioButtonGroup } from '@carbon/react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent } from 'react'

import { ApiError } from '../../api/client'
import { useApi } from '../../api/context'
import type { ExportReceipt, ExportResolution, MetricName } from '../../api/types'
import { EmptyState, ErrorState, LoadingState, StatusPill } from '../../components/State'
import { useAsyncResource } from '../../lib/async'
import { downloadBlob } from '../../lib/download'
import { useReceiptPolling } from '../../lib/polling'
import { calendarDayCount, validateCalendarRange } from '../../lib/data'
import { formatUtcInstant } from '../../lib/time'

import { ResearchDateScope, useResearchScope } from './ResearchScope'

const allMeasures: MetricName[] = ['steps', 'heart_rate', 'sleep']

function metricLabel(metric: MetricName): string {
  return metric === 'heart_rate' ? 'Heart rate' : metric[0]?.toUpperCase() + metric.slice(1)
}

function exportReceiptTitle(status: ExportReceipt['status']): string {
  if (status === 'queued') return 'Export queued'
  if (status === 'running') return 'Export running'
  if (status === 'succeeded') return 'Export ready'
  if (status === 'failed') return 'Export failed'
  return 'Export cancelled'
}

function exportReceiptCopy(receipt: ExportReceipt): string {
  if (receipt.status === 'queued') return 'The export is waiting for the durable worker.'
  if (receipt.status === 'running') return 'The durable worker is preparing this export.'
  if (receipt.status === 'succeeded') return 'The export completed and is ready to download.'
  if (receipt.status === 'failed') return 'The export worker stopped with the reported failure.'
  return 'The export was cancelled before completion.'
}

export function ResearchExportsPage() {
  const api = useApi()
  const { studyId, range, participants } = useResearchScope()
  const [refresh, setRefresh] = useState(0)
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [measures, setMeasures] = useState<MetricName[]>(['steps'])
  const [resolution, setResolution] = useState<ExportResolution>('daily')
  const [pending, setPending] = useState(false)
  const [downloading, setDownloading] = useState<string | null>(null)
  const [submitted, setSubmitted] = useState<ExportReceipt | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pollError, setPollError] = useState<string | null>(null)
  const settledReceiptId = useRef<string | null>(null)
  const activeDownload = useRef<AbortController | null>(null)
  const activePage = useRef(true)
  const history = useAsyncResource(`research-export-history:${studyId}:${refresh}`, (signal) => api.research.exports(studyId, { signal }))
  const currentReceipt = useReceiptPolling(
    submitted,
    useCallback((id, signal) => api.research.export(id, { signal }), [api]),
    2_000,
    (reason) => setPollError(reason.message),
  )

  useEffect(() => {
    if (!currentReceipt || currentReceipt.status === 'queued' || currentReceipt.status === 'running') return
    if (settledReceiptId.current === currentReceipt.id) return
    settledReceiptId.current = currentReceipt.id
    setMessage(exportReceiptCopy(currentReceipt))
    setRefresh((current) => current + 1)
  }, [currentReceipt])

  useEffect(() => {
    activePage.current = true
    return () => {
      activePage.current = false
      activeDownload.current?.abort()
      activeDownload.current = null
    }
  }, [])

  useEffect(() => {
    if (participants.status !== 'ready') return
    setSelectedIds((current) => current.filter((id) => participants.data.some((participant) => participant.id === id)))
  }, [participants])

  const maxDays = resolution === 'daily' ? 1_096 : 366
  const rangeError = range ? validateCalendarRange(range.startDate, range.endDate, maxDays) : 'Choose an inclusive start and end date.'
  const dayCount = range && !rangeError ? calendarDayCount(range.startDate, range.endDate, maxDays) : 0
  const toggleId = (id: string) => setSelectedIds((current) => current.includes(id) ? current.filter((item) => item !== id) : current.length >= 100 ? current : [...current, id])
  const toggleMeasure = (measure: MetricName) => setMeasures((current) => current.includes(measure) ? current.filter((item) => item !== measure) : [...current, measure])

  const requestExport = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!range || !selectedIds.length || !measures.length || rangeError) return
    setPending(true)
    setMessage(null)
    setError(null)
    setPollError(null)
    try {
      const receipt = await api.research.requestExport(studyId, {
        participant_ids: selectedIds,
        start_date: range.startDate,
        end_date: range.endDate,
        measures,
        resolution,
      })
      setSubmitted(receipt)
      setRefresh((value) => value + 1)
      setMessage(exportReceiptCopy(receipt))
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : 'The export request could not be created.')
    } finally {
      setPending(false)
    }
  }

  const download = async (receipt: ExportReceipt) => {
    activeDownload.current?.abort()
    const controller = new AbortController()
    activeDownload.current = controller
    setDownloading(receipt.id)
    setError(null)
    try {
      const archive = await api.research.downloadExport(receipt.id, { signal: controller.signal })
      if (!activePage.current || controller.signal.aborted || activeDownload.current !== controller) return
      downloadBlob(archive, `fieldwork-${receipt.resolution}-export-${receipt.id}.zip`)
    } catch (reason) {
      if (!activePage.current || controller.signal.aborted || activeDownload.current !== controller) return
      setError(reason instanceof ApiError ? reason.message : 'The export could not be downloaded.')
    } finally {
      if (!activePage.current || activeDownload.current !== controller) return
      activeDownload.current = null
      setDownloading(null)
    }
  }

  const selectionHint = useMemo(() => selectedIds.length ? `${selectedIds.length} coded participant${selectedIds.length === 1 ? '' : 's'} selected` : 'No participant codes selected', [selectedIds])

  return (
    <section className="page" aria-labelledby="research-exports-title">
      <header className="page-header"><h1 id="research-exports-title">Exports</h1><p>Exports are durable requests over authorized, stored records. Detail exports include only stored detail; they never construct raw observations from daily summaries.</p></header>
      <ResearchDateScope />
      {message ? <InlineNotification className="action-message" kind="success" role="status" hideCloseButton title="Export update" subtitle={message} /> : null}
      {error ? <InlineNotification className="action-error" kind="error" role="alert" hideCloseButton title="Export action could not be completed" subtitle={error} /> : null}
      {pollError ? <InlineNotification className="action-error" kind="error" role="alert" hideCloseButton title="Receipt updates could not be refreshed" subtitle={pollError} /> : null}
      <form className="panel export-form" onSubmit={requestExport}>
        <div className="panel-heading"><div><span className="panel-label">New authorized export</span><h2>Choose stored data</h2><p>{selectionHint}. Cohort requests are limited to 100 participant codes. The inclusive dates above stay selected when you move between research pages.</p></div></div>
        <fieldset className="export-fieldset"><legend>Participant codes</legend>{participants.status === 'loading' ? <LoadingState label="Loading authorized participant codes" /> : null}{participants.status === 'error' ? <ErrorState message={participants.error.message} /> : null}{participants.status === 'ready' && !participants.data.length ? <EmptyState title="No authorized participants">There are no coded participants available for an export.</EmptyState> : null}{participants.status === 'ready' && participants.data.length ? <div className="cohort-picker-list export-picker">{participants.data.map((participant) => <Checkbox key={participant.id} id={`export-participant-${participant.id}`} labelText={participant.participant_code} checked={selectedIds.includes(participant.id)} disabled={!selectedIds.includes(participant.id) && selectedIds.length >= 100} onChange={() => toggleId(participant.id)} />)}</div> : null}</fieldset>
        <div className="export-options"><fieldset><legend>Measures</legend>{allMeasures.map((measure) => <Checkbox key={measure} id={`export-measure-${measure}`} labelText={metricLabel(measure)} checked={measures.includes(measure)} onChange={() => toggleMeasure(measure)} />)}</fieldset><RadioButtonGroup legendText="Resolution" name="export-resolution" valueSelected={resolution} onChange={(selection) => setResolution(selection as ExportResolution)}><RadioButton id="export-resolution-daily" labelText="Daily summaries" value="daily" /><RadioButton id="export-resolution-detail" labelText="Stored detail only" value="detail" /></RadioButtonGroup><div className="export-range-note"><strong>Selected dates</strong><span>{range ? `${range.startDate} to ${range.endDate}` : 'No complete range selected'}</span></div></div>
        <p className="export-limit">{dayCount ? `${dayCount} inclusive calendar days selected.` : 'No valid range selected.'} {resolution === 'daily' ? 'Daily exports allow up to 1,096 days.' : 'Detail exports allow up to 366 days.'}</p>
        {rangeError ? <p className="form-error">{rangeError}</p> : null}
        <Button type="submit" disabled={pending || !selectedIds.length || !measures.length || Boolean(rangeError)}>{pending ? 'Creating export receipt…' : 'Create export receipt'}</Button>
      </form>
      {currentReceipt ? <section className="panel current-export" role="status"><div><span className="panel-label">Current receipt</span><h2><StatusPill status={currentReceipt.status} /> {exportReceiptTitle(currentReceipt.status)}</h2></div><p>{exportReceiptCopy(currentReceipt)} Attempts: {currentReceipt.attempt_count} of {currentReceipt.max_attempts}. {currentReceipt.failure_detail ?? 'The receipt reports worker state; it does not invent a completion percentage.'}</p>{currentReceipt.status === 'succeeded' ? <Button kind="secondary" type="button" disabled={downloading === currentReceipt.id} onClick={() => void download(currentReceipt)}>{downloading === currentReceipt.id ? 'Preparing download…' : 'Download this export'}</Button> : null}</section> : null}
      <section className="panel export-history" aria-labelledby="export-history-title"><span className="panel-label">Durable export history</span><h2 id="export-history-title">Requested exports</h2>{history.status === 'loading' ? <LoadingState label="Loading export history" /> : null}{history.status === 'error' ? <ErrorState message={history.error.message} /> : null}{history.status === 'ready' && !history.data.length ? <EmptyState title="No export receipts">Create an authorized export request to see its durable history.</EmptyState> : null}{history.status === 'ready' && history.data.length ? <div className="receipt-list">{history.data.map((receipt) => <article className="receipt-card" key={receipt.id}><header><StatusPill status={receipt.status} /><span>{exportReceiptTitle(receipt.status)} · {receipt.resolution} · {receipt.participant_count} participant{receipt.participant_count === 1 ? '' : 's'}</span></header><p>{exportReceiptCopy(receipt)} {receipt.requested_start_date} to {receipt.requested_end_date}; {receipt.measures.map(metricLabel).join(', ')}. Attempts: {receipt.attempt_count} of {receipt.max_attempts}.</p>{receipt.warnings.length ? <p>Warnings: {receipt.warnings.join('; ')}</p> : null}{receipt.failure_detail ? <p className="form-error">{receipt.failure_detail}</p> : null}{receipt.completed_at ? <p>Completed {formatUtcInstant(receipt.completed_at)}.</p> : null}{receipt.status === 'succeeded' ? <Button kind="tertiary" size="sm" type="button" disabled={downloading === receipt.id} onClick={() => void download(receipt)}>{downloading === receipt.id ? 'Preparing download…' : 'Download export'}</Button> : null}</article>)}</div> : null}</section>
    </section>
  )
}

import { Button, FileUploaderButton, InlineNotification } from '@carbon/react'
import { useCallback, useEffect, useRef, useState } from 'react'
import type { ChangeEvent, FormEvent } from 'react'

import { GoogleSourcePanel } from './GoogleSourcePanel'

import { ApiError } from '../../api/client'
import { useApi } from '../../api/context'
import type { JobReceipt, SourceStatus } from '../../api/types'
import { EmptyState, ErrorState, LoadingState, StatusPill } from '../../components/State'
import { useAsyncResource } from '../../lib/async'
import { downloadBlob } from '../../lib/download'
import { useReceiptPolling } from '../../lib/polling'
import { formatUtcInstant } from '../../lib/time'

function receiptSubject(receipt: JobReceipt): string {
  return receipt.kind === 'sync_source' ? 'Source sync' : 'Archive import'
}

function receiptCopy(receipt: JobReceipt): string {
  const subject = receiptSubject(receipt)
  if (receipt.status === 'queued') return `${subject} is waiting to be processed.`
  if (receipt.status === 'running') return `${subject} is being processed.`
  if (receipt.status === 'succeeded') return receipt.kind === 'sync_source'
    ? 'The source sync completed and stored records are ready to review.'
    : 'The archive import completed and stored records are ready to review.'
  if (receipt.status === 'failed') return `${subject} could not finish; please try again or contact your study team.`
  return `${subject} was cancelled before completion.`
}

function Receipt({ receipt, duplicate = false }: { receipt: JobReceipt; duplicate?: boolean }) {
  return <div className="receipt-card" role="status"><div><StatusPill status={receipt.status} /><code>{receipt.id}</code></div><p>{duplicate ? 'This identical archive already has a durable receipt; no duplicate contribution was created.' : receiptCopy(receipt)} Attempts: {receipt.attempt_count} of {receipt.max_attempts}.</p>{receipt.failure_detail ? <p className="form-error">{receipt.failure_detail}</p> : null}{receipt.completed_at ? <p>Finished {formatUtcInstant(receipt.completed_at)}.</p> : null}</div>
}

export function PatientContributePage() {
  const api = useApi()
  const [refresh, setRefresh] = useState(0)
  const [file, setFile] = useState<File | null>(null)
  const [submitted, setSubmitted] = useState<(JobReceipt & { duplicate: boolean }) | null>(null)
  const [uploadPending, setUploadPending] = useState(false)
  const [downloadPending, setDownloadPending] = useState(false)
  const [actionPending, setActionPending] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pollError, setPollError] = useState<string | null>(null)
  const settledReceiptId = useRef<string | null>(null)
  const providers = useAsyncResource(`patient-provider:${refresh}`, (signal) => api.patient.providerStatus({ signal }))
  const contributions = useAsyncResource(`patient-contributions:${refresh}`, (signal) => api.patient.contributions({ signal }))
  const sources = useAsyncResource(`patient-sources:${refresh}`, (signal) => api.patient.sources({ signal }))
  const currentReceipt = useReceiptPolling(
    submitted,
    useCallback((id, signal) => api.patient.contribution(id, { signal }), [api]),
    2_000,
    (reason) => setPollError(reason.message),
  )

  useEffect(() => {
    if (!currentReceipt || currentReceipt.status === 'queued' || currentReceipt.status === 'running') return
    if (settledReceiptId.current === currentReceipt.id) return
    settledReceiptId.current = currentReceipt.id
    setMessage(receiptCopy(currentReceipt))
    setRefresh((current) => current + 1)
  }, [currentReceipt])

  const chooseFile = (event: ChangeEvent<HTMLInputElement>) => {
    setFile(event.target.files?.[0] ?? null)
    setError(null)
    setMessage(null)
    setPollError(null)
  }

  const downloadSample = async () => {
    setDownloadPending(true)
    setError(null)
    try {
      downloadBlob(await api.patient.sampleArchive(), 'fieldwork-sample.zip')
      setMessage('The supported synthetic sample archive was downloaded.')
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : 'The sample archive could not be downloaded.')
    } finally {
      setDownloadPending(false)
    }
  }

  const upload = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!file) return
    setUploadPending(true)
    setError(null)
    setMessage(null)
    try {
      const receipt = await api.patient.upload(file)
      setSubmitted(receipt)
      setMessage(receipt.duplicate ? 'An existing receipt was returned for this identical archive.' : receiptCopy(receipt))
      setRefresh((current) => current + 1)
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : 'The archive could not be submitted.')
    } finally {
      setUploadPending(false)
    }
  }

  const mutateSource = async (action: 'connect' | 'sync' | 'disconnect', source?: SourceStatus) => {
    setActionPending(`${action}:${source?.id ?? 'mock'}`)
    setError(null)
    setMessage(null)
    setPollError(null)
    try {
      if (action === 'connect') {
        const result = await api.patient.connectMock()
        setSubmitted({ ...result.job, duplicate: false })
        setMessage(receiptCopy(result.job))
      }
      if (action === 'sync' && source) {
        const job = await api.patient.sync(source.id)
        setSubmitted({ ...job, duplicate: false })
        setMessage(`${receiptCopy(job)} It does not imply observations were recorded today.`)
      }
      if (action === 'disconnect' && source) {
        await api.patient.disconnect(source.id)
        setMessage('The source is disconnected. Future collection from this source has stopped.')
      }
      setRefresh((current) => current + 1)
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : 'The source action could not be completed.')
    } finally {
      setActionPending(null)
    }
  }

  const mockSource = sources.status === 'ready' ? sources.data.find((source) => source.provider === 'mock') ?? null : null
  const googleSource = sources.status === 'ready' ? sources.data.find((source) => source.provider === 'google_health') ?? null : null
  useEffect(() => {
    if (googleSource?.status !== 'active') return
    const timer = window.setInterval(() => setRefresh((value) => value + 1), 10_000)
    return () => window.clearInterval(timer)
  }, [googleSource?.status])
  const showDemo = providers.status === 'ready' && providers.data.mock_available
  const connectionPending = actionPending?.startsWith('connect:') ?? false
  const archiveReceipt = currentReceipt?.kind === 'import_archive' ? currentReceipt : null
  const sourceReceipt = currentReceipt?.kind === 'sync_source' ? currentReceipt : null

  return (
    <section className="page" aria-labelledby="contribute-title">
      <header className="page-header"><h1 id="contribute-title">Contribute</h1><p>Connect Fitbit to contribute the measurements you choose. Collection follows your study consent and sharing settings. Google Takeout uploads are not supported yet.</p></header>
      {message ? <InlineNotification className="action-message" kind="success" role="status" hideCloseButton title="Contribution update" subtitle={message} /> : null}
      {error ? <InlineNotification className="action-error" kind="error" role="alert" hideCloseButton title="Contribution action could not be completed" subtitle={error} /> : null}
      {pollError ? <InlineNotification className="action-error" kind="error" role="alert" hideCloseButton title="Receipt updates could not be refreshed" subtitle={pollError} /> : null}
      {providers.status === 'loading' || sources.status === 'loading' ? <LoadingState label="Checking source availability" /> : null}{providers.status === 'error' ? <ErrorState message={providers.error.message} /> : null}{sources.status === 'error' ? <ErrorState message={sources.error.message} /> : null}
      <div className="contribute-grid">
        {showDemo ? <section className="panel action-panel" aria-labelledby="upload-title"><span className="panel-label">Synthetic archive</span><h2 id="upload-title">Upload an archive</h2><p>Use the supported local fixture. Archive fields never choose your participant identity.</p><Button kind="tertiary" size="sm" type="button" className="download-button" disabled={downloadPending} onClick={() => void downloadSample()}>{downloadPending ? 'Preparing sample…' : 'Download the sample ZIP'}</Button><form onSubmit={upload}><FileUploaderButton id="archive-file" labelText="ZIP archive" accept={['.zip', 'application/zip', 'application/x-zip-compressed']} onChange={chooseFile} disableLabelChanges />{file ? <p className="selected-archive" role="status">Selected archive: <span>{file.name}</span></p> : null}<Button type="submit" disabled={!file || uploadPending}>{uploadPending ? 'Submitting archive…' : 'Upload archive'}</Button></form>{archiveReceipt ? <Receipt receipt={archiveReceipt} duplicate={submitted?.duplicate} /> : null}</section> : null}
        {showDemo ? <section className="panel action-panel" aria-labelledby="source-title"><span className="panel-label">Automatic collection</span><h2 id="source-title">Mock source</h2>{providers.status === 'ready' && sources.status === 'ready' ? <><p>{providers.data.synthetic_notice}</p>{mockSource?.status === 'active' ? <SourceControl source={mockSource} pending={actionPending} onAction={mutateSource} /> : mockSource ? <div className="source-control"><StatusPill status={mockSource.status} /><p>{mockSource.disconnected_at ? `Disconnected ${formatUtcInstant(mockSource.disconnected_at)}.` : 'This source is not currently collecting data.'}</p>{mockSource.last_error_code ? <p className="form-error">Latest source state: {mockSource.last_error_code}</p> : null}<Button type="button" disabled={!providers.data.mock_available || actionPending !== null} onClick={() => void mutateSource('connect', mockSource)}>{connectionPending ? 'Reconnecting mock source…' : 'Reconnect mock source'}</Button></div> : <Button type="button" disabled={!providers.data.mock_available || actionPending !== null} onClick={() => void mutateSource('connect')}>{connectionPending ? 'Connecting mock source…' : 'Connect mock source'}</Button>}<p className="source-note">The deterministic mock source replays historical fixtures. A sync requested now changes the real source/job state but does not mean measurements are dated today.</p>{sourceReceipt ? <Receipt receipt={sourceReceipt} /> : null}</> : null}</section> : null}
        {providers.status === 'ready' && !providers.data.demo_mode && sources.status === 'ready' ? <GoogleSourcePanel available={providers.data.live_google_available} source={googleSource} pending={actionPending} onAction={mutateSource} /> : null}

      </div>
      <section className="panel receipt-history" aria-labelledby="history-title"><span className="panel-label">Contribution history</span><h2 id="history-title">Archive and sync activity</h2>{contributions.status === 'loading' ? <LoadingState label="Loading contribution history" /> : null}{contributions.status === 'error' ? <ErrorState message={contributions.error.message} /> : null}{contributions.status === 'ready' && !contributions.data.length ? <EmptyState title="No contribution receipts">Connect a source or submit a supported archive to see your contribution history.</EmptyState> : null}{contributions.status === 'ready' && contributions.data.length ? <div className="receipt-list">{contributions.data.map((receipt) => <Receipt key={receipt.id} receipt={receipt} />)}</div> : null}</section>
    </section>
  )
}

function SourceControl({ source, pending, onAction }: { source: SourceStatus; pending: string | null; onAction: (action: 'sync' | 'disconnect', source: SourceStatus) => Promise<void> }) {
  return <div className="source-control"><StatusPill status={source.status} /><p>Last sync: {source.last_synced_at ? formatUtcInstant(source.last_synced_at) : 'not completed yet'}.</p>{source.last_error_code ? <p className="form-error">Latest source error: {source.last_error_code}</p> : null}<div><Button type="button" kind="secondary" disabled={pending !== null} onClick={() => void onAction('sync', source)}>{pending === `sync:${source.id}` ? 'Queueing sync…' : 'Sync historical fixture now'}</Button><Button type="button" kind="tertiary" size="sm" disabled={pending !== null} onClick={() => void onAction('disconnect', source)}>{pending === `disconnect:${source.id}` ? 'Disconnecting…' : 'Disconnect source'}</Button></div></div>
}

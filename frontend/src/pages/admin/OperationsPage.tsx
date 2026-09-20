import { Button, InlineNotification } from '@carbon/react'
import { useState } from 'react'

import { ApiError } from '../../api/client'
import { useApi } from '../../api/context'
import type { ExportReceipt, JobReceipt } from '../../api/types'
import { EmptyState, ErrorState, LoadingState, StatusPill } from '../../components/State'
import { useAsyncResource } from '../../lib/async'
import { formatUtcInstant } from '../../lib/time'

function ReceiptFacts({ receipt }: { receipt: JobReceipt | ExportReceipt }) {
  return <><p>Attempts: {receipt.attempt_count} of {receipt.max_attempts}. Created {formatUtcInstant(receipt.created_at)}{receipt.completed_at ? `; completed ${formatUtcInstant(receipt.completed_at)}` : ''}.</p>{receipt.failure_code ? <p className="form-error">{receipt.failure_code}: {receipt.failure_detail ?? 'No further detail was returned.'}</p> : null}</>
}

export function AdminOperationsPage() {
  const api = useApi()
  const [refresh, setRefresh] = useState(0)
  const [pending, setPending] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const jobs = useAsyncResource(`admin-jobs:${refresh}`, (signal) => api.admin.jobs({ signal }))
  const exports = useAsyncResource(`admin-exports:${refresh}`, (signal) => api.admin.exports({ signal }))
  const audits = useAsyncResource(`admin-audits:${refresh}`, (signal) => api.admin.audits(100, { signal }))

  const retryJob = async (receipt: JobReceipt) => {
    if (receipt.status !== 'failed') return
    setPending(`job:${receipt.id}`)
    setError(null)
    try {
      await api.admin.retryJob(receipt.id)
      setMessage('The failed ingestion receipt was queued for a supported retry.')
      setRefresh((value) => value + 1)
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : 'The ingestion retry could not be requested.')
    } finally {
      setPending(null)
    }
  }

  const retryExport = async (receipt: ExportReceipt) => {
    if (receipt.status !== 'failed') return
    setPending(`export:${receipt.id}`)
    setError(null)
    try {
      await api.admin.retryExport(receipt.id)
      setMessage('The failed export receipt was queued for a supported retry.')
      setRefresh((value) => value + 1)
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : 'The export retry could not be requested.')
    } finally {
      setPending(null)
    }
  }

  return (
    <section className="page" aria-labelledby="admin-operations-title">
      <header className="page-header"><h1 id="admin-operations-title">Operations</h1><p>Monitor durable ingestion and export receipts plus the account audit trail. Statuses and attempts are actual worker values, never invented percentages.</p></header>
      {message ? <InlineNotification className="action-message" kind="success" role="status" hideCloseButton title="Operations update" subtitle={message} /> : null}
      {error ? <InlineNotification className="action-error" kind="error" role="alert" hideCloseButton title="Operations action could not be completed" subtitle={error} /> : null}
      <div className="operations-grid">
        <section className="panel admin-list-panel" aria-labelledby="jobs-title"><span className="panel-label">Ingestion receipts</span><h2 id="jobs-title">Archive and source jobs</h2>{jobs.status === 'loading' ? <LoadingState label="Loading ingestion receipts" /> : null}{jobs.status === 'error' ? <ErrorState message={jobs.error.message} /> : null}{jobs.status === 'ready' && !jobs.data.length ? <EmptyState title="No ingestion receipts">No archive or source jobs are currently visible.</EmptyState> : null}{jobs.status === 'ready' && jobs.data.length ? <div className="operations-list">{jobs.data.map((receipt) => <article key={receipt.id}><header><StatusPill status={receipt.status} /><span>{receipt.kind.replace(/_/g, ' ')}</span></header><ReceiptFacts receipt={receipt} />{receipt.status === 'failed' ? <Button kind="secondary" type="button" disabled={pending === `job:${receipt.id}`} onClick={() => void retryJob(receipt)}>{pending === `job:${receipt.id}` ? 'Queueing retry…' : 'Retry failed job'}</Button> : null}</article>)}</div> : null}</section>
        <section className="panel admin-list-panel" aria-labelledby="exports-title"><span className="panel-label">Export receipts</span><h2 id="exports-title">Research exports</h2>{exports.status === 'loading' ? <LoadingState label="Loading export receipts" /> : null}{exports.status === 'error' ? <ErrorState message={exports.error.message} /> : null}{exports.status === 'ready' && !exports.data.length ? <EmptyState title="No export receipts">No authorized exports are currently visible.</EmptyState> : null}{exports.status === 'ready' && exports.data.length ? <div className="operations-list">{exports.data.map((receipt) => <article key={receipt.id}><header><StatusPill status={receipt.status} /><span>{receipt.resolution} · {receipt.participant_count} participants</span></header><ReceiptFacts receipt={receipt} />{receipt.warnings.length ? <p>Warnings: {receipt.warnings.join('; ')}</p> : null}{receipt.status === 'failed' ? <Button kind="secondary" type="button" disabled={pending === `export:${receipt.id}`} onClick={() => void retryExport(receipt)}>{pending === `export:${receipt.id}` ? 'Queueing retry…' : 'Retry failed export'}</Button> : null}</article>)}</div> : null}</section>
      </div>
      <section className="panel audit-panel" aria-labelledby="audit-title"><span className="panel-label">Safe audit trail</span><h2 id="audit-title">Recent events</h2>{audits.status === 'loading' ? <LoadingState label="Loading audit events" /> : null}{audits.status === 'error' ? <ErrorState message={audits.error.message} /> : null}{audits.status === 'ready' && !audits.data.length ? <EmptyState title="No audit events">No administration events are available in this window.</EmptyState> : null}{audits.status === 'ready' && audits.data.length ? <div className="detail-table-region" role="region" aria-label="Audit events table" tabIndex={0}><table className="detail-table"><thead><tr><th scope="col">When (UTC)</th><th scope="col">Event</th><th scope="col">Target</th><th scope="col">Study</th></tr></thead><tbody>{audits.data.map((event) => <tr key={event.id}><td>{formatUtcInstant(event.created_at)}</td><td>{event.event_type}</td><td>{event.target_type}</td><td>{event.study_id ?? '—'}</td></tr>)}</tbody></table></div> : null}</section>
    </section>
  )
}

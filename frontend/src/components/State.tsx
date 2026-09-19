import type { ReactNode } from 'react'

export function LoadingState({ label = 'Loading data' }: { label?: string }) {
  return (
    <div className="data-state" role="status" aria-live="polite">
      <span className="loading-mark" aria-hidden="true" />
      {label}
    </div>
  )
}

export function EmptyState({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="data-state data-state-empty" aria-label={title}>
      <strong>{title}</strong>
      <p>{children}</p>
    </section>
  )
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <section className="data-state data-state-error" role="alert">
      <strong>That data could not be shown</strong>
      <p>{message}</p>
      {onRetry ? <button type="button" className="button button-secondary" onClick={onRetry}>Try again</button> : null}
    </section>
  )
}

export function StatusPill({ status }: { status: string }) {
  const label = status.replace(/_/g, ' ')
  return <span className={`status-pill status-${status}`}>{label}</span>
}

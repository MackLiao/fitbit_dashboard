import { Button, InlineLoading, InlineNotification, Tag } from '@carbon/react'
import type { ReactNode } from 'react'

export function LoadingState({ label = 'Loading data' }: { label?: string }) {
  return (
    <div className="data-state" aria-live="polite">
      <InlineLoading status="active" description={label} />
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
    <section className="data-state data-state-error">
      <InlineNotification
        kind="error"
        role="alert"
        hideCloseButton
        title="That data could not be shown"
        subtitle={message}
      />
      {onRetry ? <Button type="button" kind="tertiary" size="sm" onClick={onRetry}>Try again</Button> : null}
    </section>
  )
}

export function StatusPill({ status }: { status: string }) {
  const label = status.replace(/_/g, ' ')
  const type = status === 'succeeded' || status === 'accepted' || status === 'active'
    ? 'green'
    : status === 'failed' || status === 'revoked'
      ? 'red'
      : status === 'pending' || status === 'queued'
        ? 'warm-gray'
        : 'cool-gray'
  return <Tag className={`status-pill status-${status}`} type={type} size="sm">{label}</Tag>
}

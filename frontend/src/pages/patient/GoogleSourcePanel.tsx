import { Button, InlineNotification } from '@carbon/react'
import { useState } from 'react'

import { useApi } from '../../api/context'
import type { SourceStatus } from '../../api/types'
import { StatusPill } from '../../components/State'
import { formatUtcInstant } from '../../lib/time'

const labels = { steps: 'Steps', heart_rate: 'Heart rate', sleep: 'Sleep' }
const callbackMessages: Record<string, string> = {
  connected: 'Your Fitbit account is connected. Available readings will appear as collection progresses.',
  expired: 'This connection link expired or was already used. Start a new connection below.',
  denied: 'Google access was not granted. You can try again when you are ready.',
  failed: 'The connection could not be completed. Review your study consent and try again with the Google account you use for Fitbit.',
  different_account: 'This participant is already linked to a different Fitbit account. Reconnect with that account, or contact the study team.',
  account_unavailable: 'This Fitbit account cannot be linked to this participant. Contact the study team.',
}

export function GoogleSourcePanel({ available, source, pending, onAction }: {
  available: boolean
  source: SourceStatus | null
  pending: string | null
  onAction: (action: 'sync' | 'disconnect', source: SourceStatus) => Promise<void>
}) {
  const api = useApi()
  const [connecting, setConnecting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [confirmDisconnect, setConfirmDisconnect] = useState(false)
  const [callback] = useState(() => new URLSearchParams(window.location.search).get('google'))
  const busy = connecting || pending !== null
  const connect = async () => {
    setConnecting(true)
    setError(null)
    try {
      const { authorization_url: url } = await api.patient.authorizeGoogle()
      if (new URL(url).origin !== 'https://accounts.google.com') throw new Error('The Google connection link is invalid.')
      window.location.assign(url)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Google connection could not be started.')
      setConnecting(false)
    }
  }
  return <section className="panel action-panel google-source-panel" aria-labelledby="google-source-title">
    <span className="panel-label">Your Fitbit account</span>
    <h2 id="google-source-title">Connect with Google</h2>
    <p>Use the Google account you use for Fitbit. Your dashboard login stays the same. Google lets you choose which measurements to share.</p>
    <p>First, review and agree to your study’s document on the <a href="/patient/participation">Participation page</a>.</p>
    {callback && callbackMessages[callback] ? <InlineNotification kind={callback === 'connected' ? 'success' : 'warning'} hideCloseButton title="Google connection" subtitle={callbackMessages[callback]} /> : null}
    {error ? <InlineNotification kind="error" hideCloseButton title="Connection could not be started" subtitle={error} /> : null}
    {source ? <div className="source-control">
      <StatusPill status={source.status} />
      <p>Last completed sync: {source.last_synced_at ? formatUtcInstant(source.last_synced_at) : 'Waiting for the first sync'}.</p>
      {source.status === 'active' ? <>
        <dl className="google-permissions">{Object.entries(labels).map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{source.granted_metrics?.includes(key as keyof typeof labels) ? 'Allowed' : 'Not granted'}</dd></div>)}</dl>
        <p>{source.last_error_code === 'collection_not_authorized' ? 'History collection is paused.' : source.backfill_complete ? 'Initial history collection is complete. Available readings and historical corrections continue to sync.' : `Collecting available history${source.history_next_date ? ` — next historical date: ${source.history_next_date} (UTC)` : ''}. You can leave this page while it runs.`}</p>
        <p>Some dates may have no readings. Only measurements you allow in Google are collected.</p>
      </> : null}
      {source.last_error_code && source.last_error_code !== 'source_disconnected' ? <p role="status">{source.last_error_code === 'collection_not_authorized' ? 'Collection is paused. Check your study consent and sharing settings.' : source.last_error_code === 'google_reconnect_required' ? 'Google access has expired or changed. Reconnect to continue.' : 'The last sync could not finish. Previously collected readings are still available.'}</p> : null}
    </div> : null}
    {!available ? <p>Google connection has not been enabled on this installation.</p> : <div className="source-actions">
      <Button type="button" disabled={busy} onClick={() => void connect()}>{connecting ? 'Opening Google…' : source?.status === 'active' ? 'Review Google permissions' : source ? 'Reconnect Fitbit' : 'Connect Fitbit'}</Button>
      {source?.status === 'active' ? <Button type="button" kind="secondary" disabled={busy} onClick={() => void onAction('sync', source)}>{pending?.startsWith('sync:') ? 'Requesting sync…' : 'Sync now'}</Button> : null}
    </div>}
    {source && source.status !== 'disconnected' ? <div className="disconnect-action">
      {confirmDisconnect ? <div role="alert"><p>Disconnect Fitbit? This stops future collection and removes the saved Google authorization. Previously collected records remain under your study’s retention policy.</p><Button type="button" kind="danger" disabled={busy} onClick={() => void onAction('disconnect', source).then(() => setConfirmDisconnect(false))}>Confirm disconnect</Button><Button type="button" kind="tertiary" disabled={busy} onClick={() => setConfirmDisconnect(false)}>Keep connected</Button></div> : <Button type="button" kind="danger--tertiary" disabled={busy} onClick={() => setConfirmDisconnect(true)}>Disconnect Fitbit</Button>}
    </div> : null}
    <p className="source-note">You can pause study sharing or disconnect at any time. Your Google password is never shared with this dashboard.</p>
  </section>
}

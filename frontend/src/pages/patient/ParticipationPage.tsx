import { Button, Checkbox, InlineNotification } from '@carbon/react'
import { useState } from 'react'

import { ApiError } from '../../api/client'
import { useApi } from '../../api/context'
import type { PatientParticipation } from '../../api/types'
import { EmptyState, ErrorState, LoadingState, StatusPill } from '../../components/State'
import { useAsyncResource } from '../../lib/async'

export function PatientParticipationPage() {
  const api = useApi()
  const [refresh, setRefresh] = useState(0)
  const [pending, setPending] = useState<string | null>(null)
  const [confirmWithdrawal, setConfirmWithdrawal] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const participation = useAsyncResource(`patient-participation:${refresh}`, (signal) => api.patient.participation({ signal }))

  const perform = async (action: 'consent' | 'sharing' | 'withdraw', item: PatientParticipation, enabled?: boolean) => {
    setPending(`${action}:${item.enrollment_id}`)
    setError(null)
    setMessage(null)
    try {
      if (action === 'consent') await api.patient.grantConsent(item.enrollment_id, item.offered_consent_version ?? undefined)
      if (action === 'sharing' && enabled !== undefined) await api.patient.setSharing(item.enrollment_id, enabled)
      if (action === 'withdraw') await api.patient.withdraw(item.enrollment_id)
      setMessage(action === 'consent' ? 'Your consent was recorded.' : action === 'sharing' ? `Research sharing was ${enabled ? 'enabled' : 'paused'} for this study.` : 'Participation was withdrawn for this study.')
      setConfirmWithdrawal(null)
      setRefresh((value) => value + 1)
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : 'The participation change could not be completed.')
    } finally {
      setPending(null)
    }
  }

  return (
    <section className="page" aria-labelledby="participation-title">
      <header className="page-header"><h1 id="participation-title">Participation</h1><p>Each study has its own consent and research-sharing state. Your stored personal data remains accessible to you after withdrawal.</p></header>
      {message ? <InlineNotification className="action-message" kind="success" role="status" hideCloseButton title="Participation update" subtitle={message} /> : null}
      {error ? <InlineNotification className="action-error" kind="error" role="alert" hideCloseButton title="Participation could not be updated" subtitle={error} /> : null}
      {participation.status === 'loading' ? <LoadingState label="Loading study participation" /> : null}
      {participation.status === 'error' ? <ErrorState message={participation.error.message} /> : null}
      {participation.status === 'ready' && !participation.data.length ? <EmptyState title="No study participation">This patient account is not enrolled in a study.</EmptyState> : null}
      {participation.status === 'ready' ? <div className="participation-list">{participation.data.map((item) => <ParticipationCard key={item.enrollment_id} item={item} pending={pending} confirming={confirmWithdrawal === item.enrollment_id} onConfirm={() => setConfirmWithdrawal(item.enrollment_id)} onCancel={() => setConfirmWithdrawal(null)} onAction={perform} />)}</div> : null}
    </section>
  )
}

function ParticipationCard({
  item,
  pending,
  confirming,
  onConfirm,
  onCancel,
  onAction,
}: {
  item: PatientParticipation
  pending: string | null
  confirming: boolean
  onConfirm: () => void
  onCancel: () => void
  onAction: (action: 'consent' | 'sharing' | 'withdraw', item: PatientParticipation, enabled?: boolean) => Promise<void>
}) {
  const isPending = (action: string) => pending === `${action}:${item.enrollment_id}`
  const [acknowledged, setAcknowledged] = useState(false)
  const needsConsent = item.consent_status !== 'granted' || item.consent_document_version !== item.offered_consent_version
  const withdrawn = item.status === 'withdrawn'
  return (
    <article className="panel participation-card">
      <header><div><span className="panel-label">{item.study_code}</span><h2>{item.study_name}</h2></div><StatusPill status={item.status} /></header>
      <dl className="participation-facts"><div><dt>{item.offered_consent_version ? 'Study consent' : 'Demonstration consent'}</dt><dd>{item.consent_status ?? 'not recorded'}</dd></div><div><dt>Research sharing</dt><dd>{item.sharing_enabled ? 'enabled' : 'paused'}</dd></div></dl>
      {withdrawn ? <p className="withdrawn-note">This participation is withdrawn and cannot be reconsented. Researchers in this study no longer receive access. Existing records remain subject to retention behavior, and you retain access to your own stored data.</p> : <>
        {item.real_consent_available && item.offered_consent_text ? <div className="consent-action">
          <h3>Study document · {item.offered_consent_version}</h3>
          <div className="study-consent-text">{item.offered_consent_text}</div>
          {needsConsent ? <>
            <p>{item.consent_notice} Your agreement is needed before this study can access your data. Collection may continue if you participate in another eligible study.</p>
            <Checkbox id={`consent-read-${item.enrollment_id}`} labelText="I have read this study document and agree to participate under these terms." checked={acknowledged} onChange={(_, { checked }) => setAcknowledged(checked)} />
            <Button type="button" disabled={!acknowledged || pending !== null} onClick={() => void onAction('consent', item)}>{isPending('consent') ? 'Recording agreement…' : 'Agree to study participation'}</Button>
          </> : <p>Your agreement to this version is recorded.</p>}
        </div> : null}
        {!item.consent_status && item.demo_consent_available ? <div className="consent-action"><p>{item.consent_notice}</p><Button type="button" disabled={isPending('consent')} onClick={() => void onAction('consent', item)}>{isPending('consent') ? 'Recording consent…' : 'Grant demonstration consent'}</Button></div> : null}
        {item.status === 'active' && item.consent_status === 'granted' && (!item.offered_consent_version || !needsConsent) ? <Button type="button" kind="secondary" disabled={isPending('sharing')} onClick={() => void onAction('sharing', item, !item.sharing_enabled)}>{isPending('sharing') ? 'Updating sharing…' : item.sharing_enabled ? 'Pause research sharing' : 'Enable research sharing'}</Button> : null}
        {!confirming ? <Button type="button" kind="danger--tertiary" size="sm" disabled={pending !== null} onClick={onConfirm}>Withdraw from this study</Button> : <div className="withdraw-confirm" role="alert"><strong>Withdraw from {item.study_name}?</strong><p>Researchers for this selected study will lose access immediately. Future collection stops if no other eligible, consented, actively sharing study remains. Disconnecting a source stops that source regardless. Existing records remain under the documented retention behavior, and you keep access to your own stored data.</p><Button type="button" kind="danger" disabled={isPending('withdraw')} onClick={() => void onAction('withdraw', item)}>{isPending('withdraw') ? 'Withdrawing…' : 'Confirm withdrawal'}</Button><Button type="button" kind="tertiary" size="sm" disabled={isPending('withdraw')} onClick={onCancel}>Cancel</Button></div>}
      </>}
    </article>
  )
}

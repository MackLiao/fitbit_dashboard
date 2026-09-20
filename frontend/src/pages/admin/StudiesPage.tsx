import { Button, InlineNotification, TextInput } from '@carbon/react'
import { useState } from 'react'
import type { FormEvent } from 'react'

import { ApiError } from '../../api/client'
import { useApi } from '../../api/context'
import { EmptyState, ErrorState, LoadingState, StatusPill } from '../../components/State'
import { useAsyncResource } from '../../lib/async'
import { formatUtcInstant } from '../../lib/time'

export function AdminStudiesPage() {
  const api = useApi()
  const [refresh, setRefresh] = useState(0)
  const [code, setCode] = useState('')
  const [name, setName] = useState('')
  const [pending, setPending] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const studies = useAsyncResource(`admin-studies:${refresh}`, (signal) => api.admin.studies({ signal }))

  const create = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!code.trim() || !name.trim()) return
    setPending('create')
    setMessage(null)
    setError(null)
    try {
      const study = await api.admin.createStudy(code.trim(), name.trim())
      setMessage(`Study ${study.code} was created.`)
      setCode('')
      setName('')
      setRefresh((value) => value + 1)
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : 'The study could not be created.')
    } finally {
      setPending(null)
    }
  }

  const setActive = async (studyId: string, isActive: boolean) => {
    setPending(`study:${studyId}`)
    setMessage(null)
    setError(null)
    try {
      await api.admin.updateStudy(studyId, { is_active: isActive })
      setMessage(`Study ${isActive ? 'activated' : 'paused'}.`)
      setRefresh((value) => value + 1)
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : 'The study state could not be updated.')
    } finally {
      setPending(null)
    }
  }

  return (
    <section className="page" aria-labelledby="admin-studies-title">
      <header className="page-header"><h1 id="admin-studies-title">Studies</h1><p>Create studies and control whether they are active. This page does not expose any participant health records.</p></header>
      {message ? <InlineNotification className="action-message" kind="success" role="status" hideCloseButton title="Study update" subtitle={message} /> : null}
      {error ? <InlineNotification className="action-error" kind="error" role="alert" hideCloseButton title="Study could not be updated" subtitle={error} /> : null}
      <div className="admin-grid">
        <form className="panel admin-form" onSubmit={create}><span className="panel-label">New study</span><h2>Create a study</h2><TextInput id="study-code" labelText="Study code" value={code} onChange={(event) => setCode(event.target.value)} required autoComplete="off" /><TextInput id="study-name" labelText="Study name" value={name} onChange={(event) => setName(event.target.value)} required autoComplete="off" /><Button type="submit" disabled={pending === 'create'}>{pending === 'create' ? 'Creating study…' : 'Create study'}</Button></form>
        <section className="panel admin-list-panel" aria-labelledby="study-list-title"><span className="panel-label">Study status</span><h2 id="study-list-title">Current studies</h2>{studies.status === 'loading' ? <LoadingState label="Loading studies" /> : null}{studies.status === 'error' ? <ErrorState message={studies.error.message} /> : null}{studies.status === 'ready' && !studies.data.length ? <EmptyState title="No studies">Create a study before configuring access.</EmptyState> : null}{studies.status === 'ready' && studies.data.length ? <div className="admin-record-list">{studies.data.map((study) => <article key={study.id}><div><strong>{study.code}</strong><span>{study.name}</span><small>Created {formatUtcInstant(study.created_at)}</small></div><div><StatusPill status={study.is_active ? 'active' : 'paused'} /><Button kind="secondary" type="button" disabled={pending === `study:${study.id}`} onClick={() => void setActive(study.id, !study.is_active)}>{pending === `study:${study.id}` ? 'Saving…' : study.is_active ? 'Pause study' : 'Activate study'}</Button></div></article>)}</div> : null}</section>
      </div>
    </section>
  )
}

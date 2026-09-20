import { Button, InlineNotification, Select, SelectItem, TextInput } from '@carbon/react'
import { useMemo, useState } from 'react'
import type { FormEvent } from 'react'

import { ApiError } from '../../api/client'
import { useApi } from '../../api/context'
import type { CreatedInvitation, MembershipRole } from '../../api/types'
import { EmptyState, ErrorState, LoadingState, StatusPill } from '../../components/State'
import { useAsyncResource } from '../../lib/async'
import { formatUtcInstant } from '../../lib/time'

type StaffRole = 'admin' | 'researcher'

function roleLabel(role: MembershipRole): string {
  return role === 'patient' ? 'Patient invite' : role[0]?.toUpperCase() + role.slice(1)
}

export function AdminPeoplePage() {
  const api = useApi()
  const [refresh, setRefresh] = useState(0)
  const [email, setEmail] = useState('')
  const [inviteRole, setInviteRole] = useState<MembershipRole>('patient')
  const [inviteStudyId, setInviteStudyId] = useState('')
  const [expiresInHours, setExpiresInHours] = useState('72')
  const [membershipUserId, setMembershipUserId] = useState('')
  const [membershipRole, setMembershipRole] = useState<StaffRole>('researcher')
  const [membershipStudyId, setMembershipStudyId] = useState('')
  const [createdInvitation, setCreatedInvitation] = useState<CreatedInvitation | null>(null)
  const [pending, setPending] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const users = useAsyncResource(`admin-users:${refresh}`, (signal) => api.admin.users({ signal }))
  const studies = useAsyncResource(`admin-access-studies:${refresh}`, (signal) => api.admin.studies({ signal }))
  const invitations = useAsyncResource(`admin-invitations:${refresh}`, (signal) => api.admin.invitations({ signal }))
  const memberships = useAsyncResource(`admin-memberships:${refresh}`, (signal) => api.admin.memberships({ signal }))
  const usersById = useMemo(() => new Map(users.status === 'ready' ? users.data.map((user) => [user.id, user]) : []), [users])
  const studiesById = useMemo(() => new Map(studies.status === 'ready' ? studies.data.map((study) => [study.id, study]) : []), [studies])

  const createInvitation = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const studyId = inviteRole === 'admin' ? null : inviteStudyId || null
    if (!email.trim() || (inviteRole !== 'admin' && !studyId)) return
    setPending('invite')
    setError(null)
    setMessage(null)
    setCreatedInvitation(null)
    try {
      const created = await api.admin.createInvitation(email.trim(), inviteRole, studyId, Number(expiresInHours))
      setCreatedInvitation(created)
      setMessage('The one-time invitation link is ready to copy. It is not included in invitation history.')
      setEmail('')
      setRefresh((value) => value + 1)
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : 'The invitation could not be created.')
    } finally {
      setPending(null)
    }
  }

  const copyInvitation = async () => {
    if (!createdInvitation) return
    try {
      await navigator.clipboard.writeText(createdInvitation.acceptance_url)
      setMessage('The one-time invitation link was copied.')
    } catch {
      setError('The one-time link could not be copied. Select it locally and copy it without placing it in notes or logs.')
    }
  }

  const revoke = async (invitationId: string) => {
    setPending(`revoke:${invitationId}`)
    setError(null)
    try {
      await api.admin.revokeInvitation(invitationId)
      setMessage('The invitation was revoked.')
      setRefresh((value) => value + 1)
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : 'The invitation could not be revoked.')
    } finally {
      setPending(null)
    }
  }

  const setUserActive = async (userId: string, isActive: boolean) => {
    setPending(`user:${userId}`)
    setError(null)
    try {
      await api.admin.setUserActive(userId, isActive)
      setMessage(`User ${isActive ? 'activated' : 'deactivated'}.`)
      setRefresh((value) => value + 1)
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : 'The user state could not be updated.')
    } finally {
      setPending(null)
    }
  }

  const createMembership = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!membershipUserId || (membershipRole === 'researcher' && !membershipStudyId)) return
    setPending('membership')
    setError(null)
    try {
      await api.admin.createMembership(membershipUserId, membershipRole, membershipRole === 'admin' ? null : membershipStudyId || null)
      setMessage('The staff membership was created.')
      setRefresh((value) => value + 1)
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : 'The staff membership could not be created.')
    } finally {
      setPending(null)
    }
  }

  const setMembershipActive = async (membershipId: string, isActive: boolean) => {
    setPending(`membership:${membershipId}`)
    setError(null)
    try {
      await api.admin.updateMembership(membershipId, { is_active: isActive })
      setMessage(`Membership ${isActive ? 'activated' : 'deactivated'}.`)
      setRefresh((value) => value + 1)
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : 'The membership could not be updated.')
    } finally {
      setPending(null)
    }
  }

  return (
    <section className="page" aria-labelledby="admin-people-title">
      <header className="page-header"><h1 id="admin-people-title">People &amp; access</h1><p>Patient enrollment is created only through patient invitations. Staff memberships are limited to administrative and research roles.</p></header>
      {message ? <InlineNotification className="action-message" kind="success" role="status" hideCloseButton title="Access update" subtitle={message} /> : null}
      {error ? <InlineNotification className="action-error" kind="error" role="alert" hideCloseButton title="Access action could not be completed" subtitle={error} /> : null}
      <div className="admin-grid access-grid">
        <form className="panel admin-form" onSubmit={createInvitation}><span className="panel-label">One-time invitation</span><h2>Invite a person</h2><TextInput id="invite-email" labelText="Email" type="email" value={email} onChange={(event) => setEmail(event.target.value)} autoComplete="off" required /><Select id="invite-role" labelText="Invite role" value={inviteRole} onChange={(event) => { const role = event.target.value as MembershipRole; setInviteRole(role); if (role === 'admin') setInviteStudyId('') }}><SelectItem value="patient" text="Patient invitation and enrollment" /><SelectItem value="researcher" text="Researcher" /><SelectItem value="admin" text="Administrator" /></Select><Select id="invite-study-scope" labelText={<>Study scope{inviteRole === 'admin' ? <span className="optional-label"> administrators have global scope</span> : null}</>} value={inviteStudyId} onChange={(event) => setInviteStudyId(event.target.value)} required={inviteRole !== 'admin'} disabled={inviteRole === 'admin'}><SelectItem value="" text={inviteRole === 'admin' ? 'Global administrator scope' : 'Select a study'} />{studies.status === 'ready' ? studies.data.map((study) => <SelectItem value={study.id} key={study.id} text={`${study.code} · ${study.name}`} />) : null}</Select><TextInput id="invite-expiry" labelText="Expires in hours" type="number" min="1" value={expiresInHours} onChange={(event) => setExpiresInHours(event.target.value)} required /><Button type="submit" disabled={pending === 'invite'}>{pending === 'invite' ? 'Creating invitation…' : 'Create invitation link'}</Button>{createdInvitation ? <div className="invite-link-result"><strong>Copy once</strong><p>Expires {formatUtcInstant(createdInvitation.expires_at)}. Do not place this secret link in screenshots, notes, or logs.</p><TextInput id="one-time-invitation-link" labelText="One-time invitation link" value={createdInvitation.acceptance_url} readOnly /><Button kind="secondary" type="button" onClick={() => void copyInvitation()}>Copy one-time link</Button></div> : null}</form>
        <form className="panel admin-form" onSubmit={createMembership}><span className="panel-label">Staff membership</span><h2>Assign existing staff access</h2><Select id="membership-user" labelText="User" value={membershipUserId} onChange={(event) => setMembershipUserId(event.target.value)} required><SelectItem value="" text="Select a user" />{users.status === 'ready' ? users.data.map((user) => <SelectItem key={user.id} value={user.id} text={user.email} />) : null}</Select><Select id="membership-role" labelText="Role" value={membershipRole} onChange={(event) => { const role = event.target.value as StaffRole; setMembershipRole(role); if (role === 'admin') setMembershipStudyId('') }}><SelectItem value="researcher" text="Researcher" /><SelectItem value="admin" text="Administrator" /></Select><Select id="membership-study-scope" labelText={<>Study scope{membershipRole === 'admin' ? <span className="optional-label"> administrators have global scope</span> : null}</>} value={membershipStudyId} onChange={(event) => setMembershipStudyId(event.target.value)} required={membershipRole === 'researcher'} disabled={membershipRole === 'admin'}><SelectItem value="" text={membershipRole === 'admin' ? 'Global administrator scope' : 'Select a study'} />{studies.status === 'ready' ? studies.data.map((study) => <SelectItem value={study.id} key={study.id} text={study.code} />) : null}</Select><p className="admin-note">Patient access is never created here; use a patient invitation so enrollment follows the documented path.</p><Button type="submit" disabled={pending === 'membership'}>{pending === 'membership' ? 'Assigning access…' : 'Assign staff membership'}</Button></form>
      </div>
      <section className="panel admin-list-panel" aria-labelledby="users-title"><span className="panel-label">Accounts</span><h2 id="users-title">Users</h2>{users.status === 'loading' ? <LoadingState label="Loading users" /> : null}{users.status === 'error' ? <ErrorState message={users.error.message} /> : null}{users.status === 'ready' && !users.data.length ? <EmptyState title="No user accounts">New accounts appear after invitation acceptance.</EmptyState> : null}{users.status === 'ready' && users.data.length ? <div className="admin-record-list">{users.data.map((user) => <article key={user.id}><div><strong>{user.email}</strong><small>Created {formatUtcInstant(user.created_at)}</small></div><div><StatusPill status={user.is_active ? 'active' : 'inactive'} /><Button kind="secondary" type="button" disabled={pending === `user:${user.id}`} onClick={() => void setUserActive(user.id, !user.is_active)}>{pending === `user:${user.id}` ? 'Saving…' : user.is_active ? 'Deactivate user' : 'Activate user'}</Button></div></article>)}</div> : null}</section>
      <section className="panel admin-list-panel" aria-labelledby="memberships-title"><span className="panel-label">Staff access</span><h2 id="memberships-title">Memberships</h2>{memberships.status === 'loading' ? <LoadingState label="Loading memberships" /> : null}{memberships.status === 'error' ? <ErrorState message={memberships.error.message} /> : null}{memberships.status === 'ready' && !memberships.data.length ? <EmptyState title="No staff memberships">Assign staff access to a user when it is needed.</EmptyState> : null}{memberships.status === 'ready' && memberships.data.length ? <div className="admin-record-list">{memberships.data.map((membership) => <article key={membership.id}><div><strong>{usersById.get(membership.user_id)?.email ?? 'Unknown current user'}</strong><span>{roleLabel(membership.role)} · {membership.study_id ? studiesById.get(membership.study_id)?.code ?? 'unknown study' : 'global scope'}</span><small>Created {formatUtcInstant(membership.created_at)}</small></div><div><StatusPill status={membership.is_active ? 'active' : 'inactive'} /><Button kind="secondary" type="button" disabled={pending === `membership:${membership.id}`} onClick={() => void setMembershipActive(membership.id, !membership.is_active)}>{pending === `membership:${membership.id}` ? 'Saving…' : membership.is_active ? 'Deactivate membership' : 'Activate membership'}</Button></div></article>)}</div> : null}</section>
      <section className="panel admin-list-panel" aria-labelledby="invitations-title"><span className="panel-label">Invitation history</span><h2 id="invitations-title">One-time invitation status</h2><p className="admin-note">History deliberately omits invitation tokens and acceptance links.</p>{invitations.status === 'loading' ? <LoadingState label="Loading invitations" /> : null}{invitations.status === 'error' ? <ErrorState message={invitations.error.message} /> : null}{invitations.status === 'ready' && !invitations.data.length ? <EmptyState title="No invitations">Create an invitation only when access should be granted.</EmptyState> : null}{invitations.status === 'ready' && invitations.data.length ? <div className="admin-record-list">{invitations.data.map((invitation) => { const state = invitation.revoked_at ? 'revoked' : invitation.accepted_at ? 'accepted' : 'pending'; return <article key={invitation.id}><div><strong>{invitation.email}</strong><span>{roleLabel(invitation.role)} · {invitation.study_id ? studiesById.get(invitation.study_id)?.code ?? 'unknown study' : 'global scope'}</span><small>Expires {formatUtcInstant(invitation.expires_at)}</small></div><div><StatusPill status={state} />{state === 'pending' ? <Button kind="danger--tertiary" size="sm" type="button" disabled={pending === `revoke:${invitation.id}`} onClick={() => void revoke(invitation.id)}>{pending === `revoke:${invitation.id}` ? 'Revoking…' : 'Revoke invitation'}</Button> : null}</div></article> })}</div> : null}</section>
    </section>
  )
}

import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { ApiProvider } from '../../api/context'
import type { FieldworkApi } from '../../api/fieldwork'
import type { SourceStatus } from '../../api/types'
import { GoogleSourcePanel } from './GoogleSourcePanel'
import { PatientParticipationPage } from './ParticipationPage'

const source: SourceStatus = {
  id: 'google-source', provider: 'google_health', is_mock: false, status: 'active',
  next_sync_at: null, last_synced_at: null, last_error_code: null, disconnected_at: null,
  granted_metrics: ['steps'], backfill_complete: false, history_next_date: '2026-10-01',
}

describe('Google participation controls', () => {
  it('shows partial access and confirms disconnect before requesting it', async () => {
    const onAction = vi.fn().mockResolvedValue(undefined)
    const user = userEvent.setup()
    render(<ApiProvider value={{} as FieldworkApi}><GoogleSourcePanel available source={source} pending={null} onAction={onAction} /></ApiProvider>)
    expect(screen.getByText('Allowed')).toBeVisible()
    expect(screen.getAllByText('Not granted')).toHaveLength(2)
    expect(screen.getByText(/next historical date: 2026-10-01/)).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Disconnect Fitbit' }))
    expect(onAction).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Confirm disconnect' }))
    expect(onAction).toHaveBeenCalledWith('disconnect', source)
  })

  it('keeps a failed connection actionable without navigating', async () => {
    const user = userEvent.setup()
    const api = { patient: { authorizeGoogle: vi.fn().mockRejectedValue(new Error('Review study consent first.')) } } as unknown as FieldworkApi
    render(<ApiProvider value={api}><GoogleSourcePanel available source={null} pending={null} onAction={vi.fn()} /></ApiProvider>)
    await user.click(screen.getByRole('button', { name: 'Connect Fitbit' }))
    expect(await screen.findByText('Review study consent first.')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Connect Fitbit' })).toBeEnabled()
  })

  it('requires acknowledgement and submits the exact displayed study version', async () => {
    const user = userEvent.setup()
    const api = { patient: {
      participation: vi.fn().mockResolvedValue([{
        enrollment_id: 'e1', study_code: 'LAB', study_name: 'Study', status: 'pending_consent',
        is_eligible: true, sharing_enabled: true, consent_status: null, consent_document_version: null,
        demo_consent_available: false, real_consent_available: true,
        offered_consent_version: 'approved-2', offered_consent_text: 'Document supplied by the lab.',
        consent_notice: 'Review the document.',
      }]), grantConsent: vi.fn().mockResolvedValue({}),
    } } as unknown as FieldworkApi
    render(<ApiProvider value={api}><PatientParticipationPage /></ApiProvider>)
    const agree = await screen.findByRole('button', { name: 'Agree to study participation' })
    expect(agree).toBeDisabled()
    expect(screen.getByText('Document supplied by the lab.')).toBeVisible()
    await user.click(screen.getByRole('checkbox'))
    await user.click(agree)
    expect(api.patient.grantConsent).toHaveBeenCalledWith('e1', 'approved-2')
  })
})

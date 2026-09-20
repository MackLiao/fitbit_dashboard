import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { ApiProvider } from '../../api/context'
import type { FieldworkApi } from '../../api/fieldwork'

import { PatientContributePage } from './ContributePage'

const queuedReceipt = {
  id: 'job-1',
  kind: 'import_archive' as const,
  status: 'queued' as const,
  attempt_count: 1,
  max_attempts: 3,
  created_at: '2026-03-08T12:00:00Z',
  completed_at: null,
  failure_code: null,
  failure_detail: null,
  result_counts: {},
}

describe('PatientContributePage', () => {
  it('shows durable upload receipt progression from queued to succeeded', async () => {
    const api = {
      patient: {
        providerStatus: vi.fn().mockResolvedValue({ demo_mode: true, mock_available: true, live_google_available: false, synthetic_notice: 'Synthetic only.' }),
        contributions: vi.fn().mockResolvedValue([]),
        sources: vi.fn().mockResolvedValue([]),
        upload: vi.fn().mockResolvedValue({ ...queuedReceipt, duplicate: false }),
        contribution: vi.fn().mockResolvedValue({ ...queuedReceipt, status: 'succeeded', completed_at: '2026-03-08T12:01:00Z' }),
      },
    } as unknown as FieldworkApi
    const user = userEvent.setup()
    render(<ApiProvider value={api}><PatientContributePage /></ApiProvider>)

    await user.upload(screen.getByLabelText('ZIP archive'), new File(['fixture'], 'fieldwork.zip', { type: 'application/zip' }))
    expect(screen.getByText('fieldwork.zip')).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Upload archive' }))

    await waitFor(() => expect(api.patient.upload).toHaveBeenCalledOnce())
    await waitFor(() => expect(api.patient.contribution).toHaveBeenCalledWith('job-1', expect.anything()))
    expect(await screen.findByText('succeeded')).toBeVisible()
    expect(screen.getByText('The archive import completed and stored records are ready to review.')).toBeVisible()
    expect(screen.getByText(/Finished Mar 8, 12:01 UTC/)).toBeVisible()
    await waitFor(() => expect(api.patient.contributions).toHaveBeenCalledTimes(3))
  })

  it('shows a disconnected mock source and reconnects it through the API', async () => {
    const disconnectedSource = {
      id: 'source-1',
      provider: 'mock' as const,
      is_mock: true,
      status: 'disconnected' as const,
      next_sync_at: null,
      last_synced_at: null,
      last_error_code: 'source_disconnected',
      disconnected_at: '2026-03-08T12:00:00Z',
    }
    const api = {
      patient: {
        providerStatus: vi.fn().mockResolvedValue({ demo_mode: true, mock_available: true, live_google_available: false, synthetic_notice: 'Synthetic only.' }),
        contributions: vi.fn().mockResolvedValue([]),
        sources: vi.fn().mockResolvedValue([disconnectedSource]),
        connectMock: vi.fn().mockResolvedValue({ source: { ...disconnectedSource, status: 'active' }, job: queuedReceipt }),
      },
    } as unknown as FieldworkApi
    const user = userEvent.setup()
    render(<ApiProvider value={api}><PatientContributePage /></ApiProvider>)

    expect(await screen.findByText('disconnected')).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Reconnect mock source' }))

    await waitFor(() => expect(api.patient.connectMock).toHaveBeenCalledOnce())
  })

  it('keeps a sync receipt with the mock source rather than the archive upload control', async () => {
    const syncReceipt = { ...queuedReceipt, id: 'sync-1', kind: 'sync_source' as const }
    const api = {
      patient: {
        providerStatus: vi.fn().mockResolvedValue({ demo_mode: true, mock_available: true, live_google_available: false, synthetic_notice: 'Synthetic only.' }),
        contributions: vi.fn().mockResolvedValue([]),
        sources: vi.fn().mockResolvedValue([{ id: 'source-1', provider: 'mock', is_mock: true, status: 'active', next_sync_at: null, last_synced_at: null, last_error_code: null, disconnected_at: null }]),
        sync: vi.fn().mockResolvedValue(syncReceipt),
        contribution: vi.fn().mockResolvedValue({ ...syncReceipt, status: 'succeeded', completed_at: '2026-03-08T12:01:00Z' }),
      },
    } as unknown as FieldworkApi
    const user = userEvent.setup()
    render(<ApiProvider value={api}><PatientContributePage /></ApiProvider>)

    await user.click(await screen.findByRole('button', { name: 'Sync historical fixture now' }))
    await waitFor(() => expect(api.patient.sync).toHaveBeenCalledWith('source-1'))
    await waitFor(() => {
      const sourcePanel = screen.getByRole('heading', { name: 'Mock source' }).closest('section')
      const uploadPanel = screen.getByRole('heading', { name: 'Upload an archive' }).closest('section')
      expect(sourcePanel).not.toBeNull()
      expect(uploadPanel).not.toBeNull()
      expect(within(sourcePanel!).getByText(/The mock historical sync completed and stored records are ready to review/)).toBeVisible()
      expect(within(uploadPanel!).queryByText(/The mock historical sync completed and stored records are ready to review/)).not.toBeInTheDocument()
    })
  })

  it('shows a source-resource failure instead of offering an unverified connect action', async () => {
    const api = {
      patient: {
        providerStatus: vi.fn().mockResolvedValue({ demo_mode: true, mock_available: true, live_google_available: false, synthetic_notice: 'Synthetic only.' }),
        contributions: vi.fn().mockResolvedValue([]),
        sources: vi.fn().mockRejectedValue(new Error('source listing failed')),
      },
    } as unknown as FieldworkApi
    render(<ApiProvider value={api}><PatientContributePage /></ApiProvider>)

    expect(await screen.findByText('The request could not be completed.')).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Connect mock source' })).not.toBeInTheDocument()
  })
})

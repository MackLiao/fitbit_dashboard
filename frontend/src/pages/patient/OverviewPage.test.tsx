import { act, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { ApiProvider } from '../../api/context'
import type { FieldworkApi } from '../../api/fieldwork'

import { PatientOverviewPage } from './OverviewPage'

describe('PatientOverviewPage', () => {
  it('keeps contribution and collection status unknown when their reads fail', async () => {
    const api = {
      patient: {
        availableRange: vi.fn().mockResolvedValue({ daily_first_date: null, daily_last_date: null, raw_first_date: null, raw_last_date: null }),
        contributions: vi.fn().mockRejectedValue(new Error('temporary contribution failure')),
        sources: vi.fn().mockRejectedValue(new Error('temporary source failure')),
        participation: vi.fn().mockResolvedValue([]),
      },
    } as unknown as FieldworkApi

    render(<ApiProvider value={api}><PatientOverviewPage onNavigate={() => {}} /></ApiProvider>)
    await act(async () => {})

    expect(screen.queryByText('No archive receipt has been created yet.')).not.toBeInTheDocument()
    expect(screen.queryByText('No collection source is connected.')).not.toBeInTheDocument()
    const applicationAlerts = screen.getAllByText('That data could not be shown')
      .map((title) => title.closest('[role="alert"]'))
    expect(applicationAlerts).toHaveLength(2)
    applicationAlerts.forEach((alert) => {
      expect(alert).not.toBeNull()
      expect(alert).toHaveTextContent('The request could not be completed.')
    })
    expect(screen.getAllByRole('button', { name: 'Try again' })).toHaveLength(2)
  })
})

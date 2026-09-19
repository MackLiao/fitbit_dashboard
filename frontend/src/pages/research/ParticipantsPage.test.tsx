import { useState } from 'react'
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../api/client'
import { ApiProvider } from '../../api/context'
import type { FieldworkApi } from '../../api/fieldwork'

import { ResearchParticipantsPage } from './ParticipantsPage'
import { ResearchScopeProvider } from './ResearchScope'
import type { ResearchCompareSelection } from './ResearchScope'

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: unknown) => void
  const promise = new Promise<T>((done, fail) => { resolve = done; reject = fail })
  return { promise, resolve, reject }
}

describe('ResearchParticipantsPage scope clearing', () => {
  it('does not retain raw detail when a replacement authorized range is pending or denied', async () => {
    const replacement = deferred<{ local_dates: string[] }>()
    const api = {
      research: {
        participants: vi.fn().mockResolvedValue([{ id: 'participant-1', participant_code: 'P-001' }]),
        cohortAvailableRange: vi.fn().mockResolvedValue({ participant_count: 1, daily_first_date: '2023-03-09', daily_last_date: '2026-03-08', raw_first_date: null, raw_last_date: null, time_basis: 'participant local calendar date', availability_meaning: 'stored records' }),
        participantAvailableRange: vi.fn().mockResolvedValue({ daily_first_date: '2023-03-09', daily_last_date: '2026-03-08' }),
        participantDaily: vi.fn().mockResolvedValue({ rows: [], units: {}, aggregation: {}, observation_availability: '', missing_convention: '' }),
        participantCoverage: vi.fn().mockResolvedValue([]),
        participantDetailDates: vi.fn().mockResolvedValueOnce({ local_dates: ['2026-03-08'] }).mockReturnValueOnce(replacement.promise),
        participantSteps: vi.fn().mockResolvedValue({ rows: [{ start_time_utc: '2026-03-08T08:00:00Z', end_time_utc: '2026-03-08T08:01:00Z', start_offset_seconds: 0, end_offset_seconds: 0, count: 321 }], original_observation_count: 1, aggregation: 'none', units: { steps: 'steps' } }),
      },
    } as unknown as FieldworkApi
    function Page() {
      const [range, setRange] = useState({ startDate: '2026-03-01', endDate: '2026-03-08' })
      const [compareSelection, setCompareSelection] = useState<ResearchCompareSelection | null>(null)
      return <ResearchScopeProvider studyId="study-1" range={range} onRangeChange={setRange} compareSelection={compareSelection} onCompareSelectionChange={setCompareSelection}><button type="button" onClick={() => setRange({ startDate: '2026-02-01', endDate: '2026-02-28' })}>Change range</button><ResearchParticipantsPage initialParticipantId="participant-1" /></ResearchScopeProvider>
    }
    render(<ApiProvider value={api}><Page /></ApiProvider>)

    await screen.findByRole('cell', { name: '321' })
    await userEvent.setup().click(screen.getByRole('button', { name: 'Change range' }))
    expect(await screen.findByText('Checking detail-date availability')).toBeVisible()
    expect(screen.queryByRole('cell', { name: '321' })).not.toBeInTheDocument()

    await act(async () => { replacement.reject(new ApiError(403, 'Permission denied for current scope')) })
    expect(await screen.findByText('Permission denied for current scope')).toBeVisible()
    expect(screen.queryByRole('cell', { name: '321' })).not.toBeInTheDocument()
  })
})

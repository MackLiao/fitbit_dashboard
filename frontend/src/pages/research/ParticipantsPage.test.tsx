import { useState } from 'react'
import { act, render, screen, waitFor } from '@testing-library/react'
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

  it('clears daily health data after a sibling detail 403 and ignores a later sibling result until a new scope is authorized', async () => {
    const raw = deferred<unknown>()
    const coverage = deferred<unknown>()
    const api = {
      research: {
        participants: vi.fn().mockResolvedValue([{ id: 'participant-1', participant_code: 'P-001' }]),
        cohortAvailableRange: vi.fn().mockResolvedValue({ participant_count: 1, daily_first_date: '2023-03-09', daily_last_date: '2026-03-08', raw_first_date: null, raw_last_date: null, time_basis: 'participant local calendar date', availability_meaning: 'stored records' }),
        participantAvailableRange: vi.fn().mockResolvedValue({ daily_first_date: '2023-03-09', daily_last_date: '2026-03-08' }),
        participantDaily: vi.fn()
          .mockResolvedValueOnce({ rows: [{ local_date: '2026-03-08', metric: 'steps', value_integer: 9432, value_decimal: null, raw_observation_count: 1 }], units: {}, aggregation: {} })
          .mockResolvedValueOnce({ rows: [{ local_date: '2026-02-02', metric: 'steps', value_integer: 111, value_decimal: null, raw_observation_count: 1 }], units: {}, aggregation: {} }),
        participantCoverage: vi.fn().mockReturnValueOnce(coverage.promise).mockResolvedValueOnce([]),
        participantDetailDates: vi.fn().mockResolvedValue({ local_dates: ['2026-03-08'] }),
        participantSteps: vi.fn().mockReturnValueOnce(raw.promise).mockResolvedValue({ rows: [], original_observation_count: 0, aggregation: 'none', units: {} }),
      },
    } as unknown as FieldworkApi
    function Page() {
      const [range, setRange] = useState({ startDate: '2026-03-01', endDate: '2026-03-08' })
      const [compareSelection, setCompareSelection] = useState<ResearchCompareSelection | null>(null)
      return <ResearchScopeProvider studyId="study-1" range={range} onRangeChange={setRange} compareSelection={compareSelection} onCompareSelectionChange={setCompareSelection}>
        <button type="button" onClick={() => setRange({ startDate: '2026-02-01', endDate: '2026-02-02' })}>Load replacement dates</button>
        <ResearchParticipantsPage initialParticipantId="participant-1" />
      </ResearchScopeProvider>
    }
    render(<ApiProvider value={api}><Page /></ApiProvider>)

    await screen.findByRole('cell', { name: '9,432 steps' })
    await waitFor(() => expect(api.research.participantSteps).toHaveBeenCalledOnce())
    await waitFor(() => expect(api.research.participantCoverage).toHaveBeenCalledOnce())

    await act(async () => { raw.reject(new ApiError(403, 'Participant access was revoked.')) })
    expect(await screen.findByText('Participant access was revoked.')).toBeVisible()
    expect(screen.queryByRole('cell', { name: '9,432 steps' })).not.toBeInTheDocument()

    await act(async () => { coverage.resolve([{ metric: 'steps', available_days: 99, raw_detail_days: 99 }]) })
    expect(screen.queryByText('99 daily dates; 99 detail dates')).not.toBeInTheDocument()

    await userEvent.setup().click(screen.getByRole('button', { name: 'Load replacement dates' }))
    expect(await screen.findByRole('cell', { name: '111 steps' })).toBeVisible()
  })
})

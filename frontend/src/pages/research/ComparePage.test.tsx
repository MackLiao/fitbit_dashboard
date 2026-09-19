import { act, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../api/client'
import { ApiProvider } from '../../api/context'
import type { FieldworkApi } from '../../api/fieldwork'

import { ResearchComparePage } from './ComparePage'
import { ResearchScopeProvider } from './ResearchScope'
import type { ResearchCompareSelection } from './ResearchScope'

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: unknown) => void
  const promise = new Promise<T>((done, fail) => { resolve = done; reject = fail })
  return { promise, resolve, reject }
}

describe('ResearchComparePage authorization scope', () => {
  it('withholds an already-rendered comparison when its aligned daily sibling denies access', async () => {
    const daily = deferred<unknown>()
    const api = {
      research: {
        participants: vi.fn().mockResolvedValue([{ id: 'participant-1', participant_code: 'P-001' }]),
        cohortAvailableRange: vi.fn().mockResolvedValue({ participant_count: 1, daily_first_date: '2023-03-09', daily_last_date: '2026-03-08', raw_first_date: null, raw_last_date: null, time_basis: 'participant local calendar date', availability_meaning: 'stored records' }),
        comparison: vi.fn().mockResolvedValue([{ participant_id: 'participant-1', participant_code: 'P-001', metric: 'steps', available_days: 8, value_days: 8, value_integer: 9432, value_decimal: null, session_count: null, aggregation: 'daily sum', units: 'steps', provenance: ['synthetic fixture'], synthetic_status: 'synthetic', time_basis: 'participant-local date', observation_availability: 'daily summary', missing_convention: 'missing means no stored daily value' }]),
        participantDaily: vi.fn().mockReturnValue(daily.promise),
      },
    } as unknown as FieldworkApi
    function Page() {
      const [range, setRange] = useState({ startDate: '2026-03-01', endDate: '2026-03-08' })
      const [compareSelection, setCompareSelection] = useState<ResearchCompareSelection | null>(null)
      return <ResearchScopeProvider studyId="study-1" range={range} onRangeChange={setRange} compareSelection={compareSelection} onCompareSelectionChange={setCompareSelection}><ResearchComparePage /></ResearchScopeProvider>
    }
    render(<ApiProvider value={api}><Page /></ApiProvider>)

    await screen.findByText('9,432 steps')
    await waitFor(() => expect(api.research.participantDaily).toHaveBeenCalledOnce())

    await act(async () => { daily.reject(new ApiError(403, 'Cohort access was revoked.')) })
    expect(await screen.findByText('Cohort access was revoked.')).toBeVisible()
    expect(screen.queryByText('9,432 steps')).not.toBeInTheDocument()
  })
})

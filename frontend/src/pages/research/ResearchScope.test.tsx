import { useState } from 'react'
import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { ApiProvider } from '../../api/context'
import type { FieldworkApi } from '../../api/fieldwork'

import { ResearchDateScope, ResearchScopeProvider, useResearchScope } from './ResearchScope'
import type { ResearchCompareSelection } from './ResearchScope'

function ScopeProbe() {
  const { range } = useResearchScope()
  return <><ResearchDateScope /><output>{range ? `${range.startDate}:${range.endDate}` : 'no active range'}</output></>
}

function CompareProbe() {
  const { compareSelection, setCompareSelection } = useResearchScope()
  return <><button type="button" onClick={() => setCompareSelection({ metric: 'heart_rate', selectedIds: ['participant-1', 'participant-3'] })}>Choose comparison</button><output>{compareSelection ? `${compareSelection.metric}:${compareSelection.selectedIds.join(',')}` : 'default comparison'}</output></>
}

describe('ResearchScopeProvider', () => {
  it('initializes an authorized recent range for a direct research page and exposes controls there', async () => {
    const api = {
      research: {
        participants: vi.fn().mockResolvedValue([{ id: 'participant-1', participant_code: 'P-001' }]),
        cohortAvailableRange: vi.fn().mockResolvedValue({ participant_count: 1, daily_first_date: '2023-03-09', daily_last_date: '2026-03-08', raw_first_date: '2026-03-02', raw_last_date: '2026-03-08', time_basis: 'participant local calendar date', availability_meaning: 'current stored records' }),
      },
    } as unknown as FieldworkApi
    function Page() {
      const [range, setRange] = useState<{ startDate: string; endDate: string } | null>(null)
      const [compareSelection, setCompareSelection] = useState<ResearchCompareSelection | null>(null)
      return <ResearchScopeProvider studyId="study-1" range={range} onRangeChange={setRange} compareSelection={compareSelection} onCompareSelectionChange={setCompareSelection}><ScopeProbe /></ResearchScopeProvider>
    }
    render(<ApiProvider value={api}><Page /></ApiProvider>)

    expect(await screen.findByText('2026-02-09:2026-03-08')).toBeVisible()
    expect(screen.getByLabelText('From')).toHaveValue('2026-02-09')
    expect(screen.getByLabelText('To')).toHaveValue('2026-03-08')
    expect(api.research.cohortAvailableRange).toHaveBeenCalledWith('study-1', ['participant-1'], expect.anything())
  })

  it('keeps a study-scoped comparison metric and cohort while a research page remounts', async () => {
    const user = userEvent.setup()
    const api = { research: { participants: vi.fn().mockResolvedValue([]) } } as unknown as FieldworkApi
    function Page() {
      const [shown, setShown] = useState(true)
      const [compareSelection, setCompareSelection] = useState<ResearchCompareSelection | null>(null)
      return <><button type="button" onClick={() => setShown((current) => !current)}>Change research page</button>{shown ? <ResearchScopeProvider studyId="study-1" range={{ startDate: '2026-03-01', endDate: '2026-03-08' }} onRangeChange={() => undefined} compareSelection={compareSelection} onCompareSelectionChange={setCompareSelection}><CompareProbe /></ResearchScopeProvider> : null}</>
    }
    render(<ApiProvider value={api}><Page /></ApiProvider>)

    await user.click(screen.getByRole('button', { name: 'Choose comparison' }))
    expect(screen.getByText('heart_rate:participant-1,participant-3')).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Change research page' }))
    await user.click(screen.getByRole('button', { name: 'Change research page' }))
    expect(screen.getByText('heart_rate:participant-1,participant-3')).toBeVisible()
  })

  it('resets an incomplete draft and reactivates its committed scope across Participants, Compare, and Exports', async () => {
    const api = {
      research: {
        participants: vi.fn().mockResolvedValue([{ id: 'participant-1', participant_code: 'P-001' }]),
        cohortAvailableRange: vi.fn().mockResolvedValue({ participant_count: 1, daily_first_date: '2023-03-09', daily_last_date: '2026-03-08', raw_first_date: null, raw_last_date: null, time_basis: 'participant local calendar date', availability_meaning: 'stored records' }),
      },
    } as unknown as FieldworkApi
    const pages = ['Participants', 'Compare', 'Exports'] as const

    function PageView({ page }: { page: typeof pages[number] }) {
      const { range } = useResearchScope()
      return <><ResearchDateScope /><output>{page}: {range ? 'active' : 'inactive'}</output></>
    }

    function Harness() {
      const [range, setRange] = useState({ startDate: '2026-03-01', endDate: '2026-03-08' })
      const [page, setPage] = useState<typeof pages[number]>('Participants')
      const [compareSelection, setCompareSelection] = useState<ResearchCompareSelection | null>(null)
      return <ResearchScopeProvider studyId="study-1" range={range} onRangeChange={setRange} compareSelection={compareSelection} onCompareSelectionChange={setCompareSelection}>
        {pages.map((item) => <button type="button" key={item} onClick={() => setPage(item)}>{item}</button>)}
        <PageView key={page} page={page} />
      </ResearchScopeProvider>
    }

    render(<ApiProvider value={api}><Harness /></ApiProvider>)
    await screen.findByLabelText('From')
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '' } })
    expect(screen.getByLabelText('From')).toHaveValue('')
    expect(screen.getByText('Participants: inactive')).toBeVisible()

    for (const page of ['Compare', 'Exports'] as const) {
      fireEvent.click(screen.getByRole('button', { name: page }))
      expect(screen.getByLabelText('From')).toHaveValue('2026-03-01')
      expect(screen.getByLabelText('To')).toHaveValue('2026-03-08')
      expect(screen.getByText(`${page}: active`)).toBeVisible()
    }
  })
})

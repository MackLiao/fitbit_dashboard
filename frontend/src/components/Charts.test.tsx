import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { DailyLineChart } from './Charts'

describe('DailyLineChart', () => {
  it('makes a single recorded daily value readable with axis context and a daily value table', async () => {
    const user = userEvent.setup()
    render(<DailyLineChart metric="steps" startDate="2026-03-08" endDate="2026-03-08" rows={[{
      local_date: '2026-03-08', metric: 'steps', value_integer: 8421, value_decimal: null, observed_count: 1, raw_observation_count: 1, provenance: 'fixture', conflict_count: 0, summary_revision_id: 'summary-1',
    }]} />)

    expect(screen.getAllByText('0').length).toBeGreaterThan(0)
    expect(screen.getAllByText('8,421').length).toBeGreaterThan(0)
    expect(screen.getAllByText('8,421 steps').length).toBeGreaterThan(0)
    await user.click(screen.getByText('Read daily values'))
    expect(screen.getByRole('cell', { name: 'Mar 8, 2026' })).toBeVisible()
    expect(screen.getByRole('cell', { name: '8,421 steps' })).toBeVisible()
  })
})

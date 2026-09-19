import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { CoverageMatrix } from './CoverageMatrix'

describe('CoverageMatrix', () => {
  it('shows weekly partial denominators and exposes an operable cell inspector', async () => {
    const user = userEvent.setup()
    render(<CoverageMatrix metric="steps" startDate="2023-03-09" endDate="2023-04-21" onParticipant={vi.fn()} rows={[{
      participant_id: 'participant-1',
      participant_code: 'P-001',
      availability_meaning: 'stored records',
      rows: [{ local_date: '2023-03-09', metric: 'steps', daily_available: true, raw_detail_available: false, raw_detail_session_count: null, provenance: 'demo' }],
    }]} />)

    expect(screen.getByText('1/3')).toBeVisible()
    await user.click(screen.getByRole('button', { name: /P-001, Mar 9, 2023/i }))
    expect(screen.getByText('P-001 · Steps')).toBeVisible()
    expect(screen.getByText('1 daily record; 0 raw-detail dates; 3 calendar dates in this partial week.')).toBeVisible()
  })
})

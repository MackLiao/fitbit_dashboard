import { act, fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { ApiError } from '../../api/client'
import { ApiProvider } from '../../api/context'
import type { FieldworkApi } from '../../api/fieldwork'

import { PatientDataPage } from './DataPage'

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: unknown) => void
  const promise = new Promise<T>((done, fail) => { resolve = done; reject = fail })
  return { promise, resolve, reject }
}

describe('PatientDataPage scope clearing', () => {
  it.each(['pending', 'denied'] as const)('clears old raw detail when replacement availability is %s', async (state) => {
    const replacement = deferred<{ local_dates: string[] }>()
    const api = {
      patient: {
        availableRange: vi.fn().mockResolvedValue({ daily_first_date: '2023-03-09', daily_last_date: '2026-03-08' }),
        daily: vi.fn().mockResolvedValue({ rows: [], units: {}, aggregation: {}, observation_availability: '', missing_convention: '' }),
        detailDates: vi.fn().mockResolvedValueOnce({ local_dates: ['2026-03-08'] }).mockReturnValueOnce(replacement.promise),
        steps: vi.fn().mockResolvedValue({ rows: [{ start_time_utc: '2026-03-08T08:00:00Z', end_time_utc: '2026-03-08T08:01:00Z', start_offset_seconds: 0, end_offset_seconds: 0, count: 12345 }], original_observation_count: 1, aggregation: 'none' }),
      },
    } as unknown as FieldworkApi
    render(<ApiProvider value={api}><PatientDataPage /></ApiProvider>)

    await screen.findByRole('cell', { name: '12345' })
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-02-28' } })
    expect(await screen.findByText('Checking stored detail dates')).toBeVisible()
    expect(screen.queryByRole('cell', { name: '12345' })).not.toBeInTheDocument()

    if (state === 'denied') {
      await act(async () => { replacement.reject(new ApiError(403, 'Permission denied for current scope')) })
      expect(await screen.findByText('Permission denied for current scope')).toBeVisible()
      expect(screen.queryByRole('cell', { name: '12345' })).not.toBeInTheDocument()
    }
  })
})

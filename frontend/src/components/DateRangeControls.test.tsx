import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { InclusiveDateRangeControls } from './DateRangeControls'
import type { InclusiveDateRange } from './DateRangeControls'

describe('InclusiveDateRangeControls', () => {
  it('keeps an incomplete draft out of the active query scope until it is valid again', async () => {
    const user = userEvent.setup()
    const changes: Array<{ startDate: string; endDate: string }> = []
    const validities: boolean[] = []
    render(
      <InclusiveDateRangeControls
        range={{ startDate: '2026-03-01', endDate: '2026-03-08' }}
        bounds={{ first: '2026-03-01', last: '2026-03-08' }}
        onValidRange={(range) => changes.push(range)}
        onValidityChange={(valid) => validities.push(valid)}
      />,
    )

    await user.clear(screen.getByLabelText('From'))
    expect(screen.getByText('Choose both inclusive calendar dates.')).toBeVisible()
    expect(validities.at(-1)).toBe(false)
    expect(changes).toEqual([])

    await user.type(screen.getByLabelText('From'), '2026-03-02')
    expect(validities.at(-1)).toBe(true)
    expect(changes.at(-1)).toEqual({ startDate: '2026-03-02', endDate: '2026-03-08' })
  })

  it('reports reversed and overly long ranges without emitting a queryable range', async () => {
    const user = userEvent.setup()
    const changes: Array<{ startDate: string; endDate: string }> = []
    render(
      <InclusiveDateRangeControls
        range={{ startDate: '2026-03-01', endDate: '2026-03-08' }}
        bounds={{ first: '2023-03-09', last: '2026-03-08' }}
        maxDays={366}
        onValidRange={(range) => changes.push(range)}
        onValidityChange={() => undefined}
      />,
    )

    await user.clear(screen.getByLabelText('To'))
    await user.type(screen.getByLabelText('To'), '2026-02-28')
    expect(screen.getByText('The end date must be on or after the start date.')).toBeVisible()
    expect(changes).toEqual([])

    await user.clear(screen.getByLabelText('From'))
    await user.type(screen.getByLabelText('From'), '2023-03-09')
    await user.clear(screen.getByLabelText('To'))
    await user.type(screen.getByLabelText('To'), '2026-03-08')
    expect(screen.getByText('Choose no more than 366 inclusive calendar days.')).toBeVisible()
    expect(changes).toEqual([])
  })

  it('associates both invalid fields with one unique range error and restores the valid callback after correction', async () => {
    const user = userEvent.setup()
    const changes: InclusiveDateRange[] = []
    render(
      <>
        <InclusiveDateRangeControls
          range={{ startDate: '2026-03-01', endDate: '2026-03-08' }}
          bounds={{ first: '2026-03-01', last: '2026-03-08' }}
          onValidRange={(range) => changes.push(range)}
          onValidityChange={() => undefined}
          label="First range"
        />
        <InclusiveDateRangeControls
          range={{ startDate: '2026-03-01', endDate: '2026-03-08' }}
          bounds={{ first: '2026-03-01', last: '2026-03-08' }}
          onValidRange={() => undefined}
          onValidityChange={() => undefined}
          label="Second range"
        />
      </>,
    )

    const [firstFrom, secondFrom] = screen.getAllByLabelText('From')
    const [firstTo] = screen.getAllByLabelText('To')
    expect(firstFrom).not.toHaveAttribute('id', secondFrom.getAttribute('id'))

    await user.clear(firstFrom)
    const error = screen.getByText('Choose both inclusive calendar dates.')
    expect(firstFrom).toHaveAttribute('aria-invalid', 'true')
    expect(firstTo).toHaveAttribute('aria-invalid', 'true')
    expect(firstFrom).toHaveAttribute('aria-describedby', error.id)
    expect(firstTo).toHaveAttribute('aria-describedby', error.id)
    expect(changes).toEqual([])

    await user.type(firstFrom, '2026-03-02')
    expect(firstFrom).not.toHaveAttribute('aria-invalid', 'true')
    expect(changes).toEqual([{ startDate: '2026-03-02', endDate: '2026-03-08' }])
  })
})

import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { DailyLineChart, DailyValuesTable, IntradayLineChart, SleepTimeline } from './Charts'

describe('DailyLineChart', () => {
  it('makes a single recorded daily value readable with axis context and a full-width daily value table', () => {
    render(<DailyLineChart metric="steps" startDate="2026-03-08" endDate="2026-03-08" rows={[{
      local_date: '2026-03-08', metric: 'steps', value_integer: 8421, value_decimal: null, observed_count: 1, raw_observation_count: 1, provenance: 'fixture', conflict_count: 0, summary_revision_id: 'summary-1',
    }]} />)

    expect(screen.getAllByText('0').length).toBeGreaterThan(0)
    expect(screen.getAllByText('8,421').length).toBeGreaterThan(0)
    expect(screen.getAllByText('8,421 steps').length).toBeGreaterThan(0)
    render(<DailyValuesTable startDate="2026-03-08" endDate="2026-03-08" rows={[{
      local_date: '2026-03-08', metric: 'steps', value_integer: 8421, value_decimal: null, observed_count: 1, raw_observation_count: 1, provenance: 'fixture', conflict_count: 0, summary_revision_id: 'summary-1',
    }]} />)
    expect(screen.getByRole('cell', { name: 'Mar 8, 2026' })).toBeVisible()
    expect(screen.getByRole('cell', { name: '8,421 steps' })).toBeVisible()
  })

  it('reports observed extrema separately from padded chart axis bounds', () => {
    const { container } = render(<DailyLineChart metric="heart_rate" startDate="2026-03-08" endDate="2026-03-08" rows={[{
      local_date: '2026-03-08', metric: 'heart_rate', value_integer: null, value_decimal: '70', observed_count: 1, raw_observation_count: 1, provenance: 'fixture', conflict_count: 0, summary_revision_id: 'summary-1',
    }]} />)

    expect(container.querySelector('.chart-axis-context')).toHaveTextContent('70 observed low value')
    expect(container.querySelector('.chart-axis-context')).toHaveTextContent('70 observed high value')
    expect(container.querySelector('.chart-axis-context')).not.toHaveTextContent('69 low value')
  })

  it('positions intraday samples by UTC elapsed time and labels the UTC axes', () => {
    const { container } = render(<IntradayLineChart title="Observed samples" unit="beats per minute" originalObservationCount={3} aggregation="Raw samples" points={[
      { instant: '2026-03-08T00:00:00Z', value: 60 },
      { instant: '2026-03-08T00:01:00Z', value: 61 },
      { instant: '2026-03-08T12:00:00Z', value: 62 },
    ]} />)

    expect(screen.getByText('UTC time')).toBeVisible()
    const points = [...container.querySelectorAll('.chart-detail-point')]
    expect(points).toHaveLength(3)
    const x = points.map((point) => Number(point.getAttribute('cx')))
    expect(x[1]! - x[0]!).toBeLessThan(x[2]! - x[1]!)
  })

  it('uses a readable compact viewBox for intraday labels on a phone viewport', () => {
    const media = { matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn() }
    vi.stubGlobal('matchMedia', vi.fn(() => media))
    try {
      const { container } = render(<IntradayLineChart title="Observed samples" unit="beats per minute" originalObservationCount={2} aggregation="Raw samples" points={[
        { instant: '2026-03-08T00:00:00Z', value: 60 },
        { instant: '2026-03-08T01:00:00Z', value: 61 },
      ]} />)

      expect(container.querySelector('.detail-chart-narrow .line-chart')).toHaveAttribute('viewBox', '0 0 360 212')
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('uses compact intraday geometry when a desktop detail container is too narrow for the wide chart', async () => {
    const observers: ResizeObserverCallback[] = []
    class TestResizeObserver {
      constructor(callback: ResizeObserverCallback) { observers.push(callback) }
      observe() {}
      unobserve() {}
      disconnect() {}
    }
    vi.stubGlobal('ResizeObserver', TestResizeObserver)
    try {
      const { container } = render(<IntradayLineChart title="Observed samples" unit="beats per minute" originalObservationCount={2} aggregation="Raw samples" points={[
        { instant: '2026-03-08T00:00:00Z', value: 60 },
        { instant: '2026-03-08T01:00:00Z', value: 61 },
      ]} />)

      await waitFor(() => expect(observers).toHaveLength(1))
      act(() => {
        observers[0]!([{ contentRect: { width: 448 } } as ResizeObserverEntry] as ResizeObserverEntry[], {} as ResizeObserver)
      })

      expect(container.querySelector('.detail-chart-narrow .line-chart')).toHaveAttribute('viewBox', '0 0 360 212')
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('uses sleep-stage elapsed durations and exposes stage instants and offsets to keyboard users', async () => {
    const user = userEvent.setup()
    render(<SleepTimeline sessions={[{
      session_revision_id: 'session-1', contributing_revision_ids: [], end_local_date: '2026-03-08',
      start_time_utc: '2026-03-08T00:00:00Z', end_time_utc: '2026-03-08T03:00:00Z', start_offset_seconds: -28800, end_offset_seconds: -28800,
      sleep_type: 'main', processed: true, stages_status: 'available', asleep_minutes: '180', provenance: 'fixture', synthetic: true, synthetic_status: 'synthetic',
      stages: [
        { position: 0, stage_type: 'deep', start_time_utc: '2026-03-08T00:00:00Z', end_time_utc: '2026-03-08T00:10:00Z', start_offset_seconds: -28800, end_offset_seconds: -28800 },
        { position: 1, stage_type: 'light', start_time_utc: '2026-03-08T01:00:00Z', end_time_utc: '2026-03-08T03:00:00Z', start_offset_seconds: -28800, end_offset_seconds: -28800 },
      ],
    }]} />)

    const deep = screen.getByRole('button', { name: /Deep.*UTC−08:00/i })
    const light = screen.getByRole('button', { name: /Light.*UTC−08:00/i })
    expect(Number(light.getAttribute('data-duration-percent'))).toBeGreaterThan(Number(deep.getAttribute('data-duration-percent')))
    await user.click(deep)
    expect(screen.getByText(/Selected deep stage:/i)).toBeVisible()
  })
})

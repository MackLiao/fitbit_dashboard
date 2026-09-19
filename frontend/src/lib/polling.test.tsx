import { act, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { ApiError } from '../api/client'

import { useReceiptPolling } from './polling'

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: unknown) => void
  const promise = new Promise<T>((done, fail) => { resolve = done; reject = fail })
  return { promise, resolve, reject }
}

describe('useReceiptPolling', () => {
  it('waits for the interval after a queued result and never overlaps a slow read', async () => {
    vi.useFakeTimers()
    const first = deferred<{ id: string; status: string }>()
    const second = deferred<{ id: string; status: string }>()
    const read = vi.fn().mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
    function Probe() {
      const current = useReceiptPolling({ id: 'receipt', status: 'queued' }, read, 2_000)
      return <output>{current?.status}</output>
    }
    render(<Probe />)

    expect(read).toHaveBeenCalledTimes(1)
    await act(async () => { first.resolve({ id: 'receipt', status: 'queued' }) })
    expect(read).toHaveBeenCalledTimes(1)
    await act(async () => { await vi.advanceTimersByTimeAsync(1_999) })
    expect(read).toHaveBeenCalledTimes(1)
    await act(async () => { await vi.advanceTimersByTimeAsync(1) })
    expect(read).toHaveBeenCalledTimes(2)
    await act(async () => { await vi.advanceTimersByTimeAsync(10_000) })
    expect(read).toHaveBeenCalledTimes(2)
    await act(async () => { second.resolve({ id: 'receipt', status: 'succeeded' }) })
    expect(screen.getByText('succeeded')).toBeVisible()
    vi.useRealTimers()
  })

  it('reports a rejected receipt read instead of leaving the page silently pending', async () => {
    vi.useFakeTimers()
    const onError = vi.fn()
    const read = vi.fn().mockRejectedValue(new ApiError(403, 'Permission denied for this receipt.'))
    function Probe() {
      const current = useReceiptPolling({ id: 'receipt', status: 'queued' }, read, 2_000, onError)
      return <output>{current?.status}</output>
    }
    render(<Probe />)
    await act(async () => {})
    expect(onError).toHaveBeenCalledWith(expect.objectContaining({ status: 403, message: 'Permission denied for this receipt.' }))
    vi.useRealTimers()
  })
})

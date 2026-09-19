import { useEffect, useRef, useState } from 'react'

import { ApiError } from '../api/client'

type DurableReceipt = { id: string; status: string }

const pendingStates = new Set(['queued', 'running'])

export function useReceiptPolling<T extends DurableReceipt>(
  receipt: T | null,
  read: (id: string, signal: AbortSignal) => Promise<T>,
  intervalMs = 2000,
  onError?: (error: ApiError) => void,
): T | null {
  const [current, setCurrent] = useState<T | null>(receipt)
  const readRef = useRef(read)
  const onErrorRef = useRef(onError)
  readRef.current = read
  onErrorRef.current = onError

  useEffect(() => {
    setCurrent(receipt)
  }, [receipt?.id, receipt?.status])

  useEffect(() => {
    if (!receipt || !pendingStates.has(receipt.status)) return
    const controller = new AbortController()
    let active = true
    let inFlight = false
    let timer: number | null = null
    const reportError = (reason: unknown) => {
      const error = reason instanceof ApiError ? reason : new ApiError(0, 'The receipt status could not be refreshed.')
      onErrorRef.current?.(error)
    }
    const poll = async () => {
      if (inFlight || !active || controller.signal.aborted) return
      inFlight = true
      try {
        const next = await readRef.current(receipt.id, controller.signal)
        if (!active || controller.signal.aborted) return
        setCurrent(next)
        if (pendingStates.has(next.status)) timer = window.setTimeout(() => void poll(), intervalMs)
      } catch (reason) {
        if (active && !controller.signal.aborted) reportError(reason)
      } finally {
        inFlight = false
      }
    }
    void poll()
    return () => {
      active = false
      controller.abort()
      if (timer !== null) window.clearTimeout(timer)
    }
  }, [intervalMs, receipt?.id, receipt?.status])

  return current
}

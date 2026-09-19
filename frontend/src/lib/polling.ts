import { useEffect, useState } from 'react'

type DurableReceipt = { id: string; status: string }

const pendingStates = new Set(['queued', 'running'])

export function useReceiptPolling<T extends DurableReceipt>(
  receipt: T | null,
  read: (id: string, signal: AbortSignal) => Promise<T>,
  intervalMs = 2000,
): T | null {
  const [current, setCurrent] = useState<T | null>(receipt)

  useEffect(() => {
    setCurrent(receipt)
  }, [receipt])

  useEffect(() => {
    if (!current || !pendingStates.has(current.status)) return
    const controller = new AbortController()
    let active = true
    const poll = async () => {
      try {
        const next = await read(current.id, controller.signal)
        if (active && !controller.signal.aborted) setCurrent(next)
      } catch {
        // The page-level resource will show a later explicit error after a user refresh.
      }
    }
    void poll()
    const interval = window.setInterval(() => void poll(), intervalMs)
    return () => {
      active = false
      controller.abort()
      window.clearInterval(interval)
    }
  }, [current, intervalMs, read])

  return current
}

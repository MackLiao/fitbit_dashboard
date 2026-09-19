import { useEffect, useRef, useState } from 'react'

import { ApiError } from '../api/client'

export type AsyncResource<T> =
  | { key: string | null; status: 'idle' | 'loading'; data: null; error: null }
  | { key: string; status: 'ready'; data: T; error: null }
  | { key: string; status: 'error'; data: null; error: ApiError }

export function useAsyncResource<T>(
  key: string | null,
  load: (signal: AbortSignal) => Promise<T>,
): AsyncResource<T> {
  const loadRef = useRef(load)
  loadRef.current = load
  const [resource, setResource] = useState<AsyncResource<T>>({ key, status: key ? 'loading' : 'idle', data: null, error: null })

  useEffect(() => {
    if (!key) {
      setResource({ key: null, status: 'idle', data: null, error: null })
      return
    }

    const controller = new AbortController()
    let current = true
    setResource({ key, status: 'loading', data: null, error: null })

    void loadRef.current(controller.signal)
      .then((data) => {
        if (current && !controller.signal.aborted) setResource({ key, status: 'ready', data, error: null })
      })
      .catch((error: unknown) => {
        if (!current || controller.signal.aborted || (error instanceof DOMException && error.name === 'AbortError')) return
        const apiError = error instanceof ApiError ? error : new ApiError(0, 'The request could not be completed.')
        setResource({ key, status: 'error', data: null, error: apiError })
      })

    return () => {
      current = false
      controller.abort()
    }
  }, [key])

  return resource
}

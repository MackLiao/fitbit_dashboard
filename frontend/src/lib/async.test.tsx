import { act, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { useAsyncResource } from './async'

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((done) => { resolve = done })
  return { promise, resolve }
}

function Probe({ scope, load }: { scope: string; load: (scope: string, signal: AbortSignal) => Promise<string> }) {
  const resource = useAsyncResource(scope, (signal) => load(scope, signal))
  return <output data-key={resource.key ?? ''}>{resource.status === 'ready' ? resource.data : resource.status}</output>
}

describe('useAsyncResource', () => {
  it('clears the old scope immediately and ignores an older response that resolves after the new one', async () => {
    const oldRequest = deferred<string>()
    const newRequest = deferred<string>()
    const load = vi.fn((scope: string) => scope === 'old-person' ? oldRequest.promise : newRequest.promise)
    const view = render(<Probe scope="old-person" load={load} />)

    expect(screen.getByText('loading')).toBeVisible()
    view.rerender(<Probe scope="new-person" load={load} />)
    expect(screen.getByText('loading')).toBeVisible()
    expect(screen.getByText('loading')).toHaveAttribute('data-key', 'new-person')

    await act(async () => { newRequest.resolve('new result') })
    expect(screen.getByText('new result')).toBeVisible()

    await act(async () => { oldRequest.resolve('old result') })
    expect(screen.queryByText('old result')).not.toBeInTheDocument()
    expect(screen.getByText('new result')).toBeVisible()
  })
})
